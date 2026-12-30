package organic

import (
	"encoding/json"
	"math/rand"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

// a7 (170 arm NJ), the network exp 200 reads.
const open200Net = "../../organic/runs/170-retrain-corrected/pick/final.orgw"

func run200(t *testing.T, deals []Deal, games int, edit func(*Config)) (map[int]openEnd, map[int]OpenRec, Stats) {
	t.Helper()
	if _, err := os.Stat(open200Net); err != nil {
		t.Skip("a7 export not found")
	}
	return runOpen(t, deals, games, func(c *Config) {
		c.GoNet = []string{open200Net, open200Net}
		if edit != nil {
			edit(c)
		}
	})
}

func writeRule(t *testing.T, r OpenRule) string {
	t.Helper()
	raw, _ := json.Marshal(r)
	p := filepath.Join(t.TempDir(), "rule.json")
	if err := os.WriteFile(p, raw, 0o644); err != nil {
		t.Fatal(err)
	}
	return p
}

// randomSetModel is a set-model with random weights (D 64 network: pooled 128).
func randomSetModel(seed int64, poss int, threshold float32) OpenRule {
	rg := rand.New(rand.NewSource(seed))
	r := OpenRule{Kind: RuleSetModel, CardIn: 64, H1: 8, H2: 8, Poss: poss, Threshold: threshold}
	ctx := r.H1 + 128 + 1
	if poss > 0 {
		ctx += PossNF
	}
	fill := func(n int, scale float32) []float32 {
		v := make([]float32, n)
		for i := range v {
			v[i] = scale * float32(rg.NormFloat64())
		}
		return v
	}
	ones := func(n int) []float32 {
		v := make([]float32, n)
		for i := range v {
			v[i] = 1
		}
		return v
	}
	r.CardMean, r.CardStd, r.CardW, r.CardB = make([]float32, 64), ones(64), fill(8*64, 0.2), fill(8, 0.1)
	r.CtxMean, r.CtxStd, r.W1, r.B1, r.W2 = make([]float32, ctx), ones(ctx), fill(8*ctx, 0.2), fill(8, 0.1), fill(8, 1)
	return r
}

// replicateDeals: n openings, each played reps times with the same HandSeed and learner deck (deck 0) and a different
// opponent deck and seed; Open forced to keep.
func replicateDeals(n, reps int, open int) []Deal {
	var deals []Deal
	for k := 0; k < n; k++ {
		for j := 0; j < reps; j++ {
			d := Deal{A: 0, B: 1 + j%3, Seed: uint64(600000 + 97*k + j), Learner: 0, Open: open, HandSeed: uint64(70000 + k)}
			if k%2 == 1 { // learner in seat 1 too
				d.A, d.B, d.Learner = d.B, 0, 1
			}
			deals = append(deals, d)
		}
	}
	return deals
}

// TestHandSeedReplicates (exp 200): deals sharing a HandSeed and learner deck give the learner the same first seven
// (same order), the same play or draw, and so the same network value, vectors and features, whatever the opponent's
// deck and the rest of the deal; the games themselves differ (fresh luck). This is also the hidden-information check
// for everything exp 200 reads at the opening: the opponent's deck and hand change and the inputs do not.
func TestHandSeedReplicates(t *testing.T) {
	const n, reps = 6, 3
	deals := replicateDeals(n, reps, OpenKeep)
	rule := writeRule(t, randomSetModel(1, PossK, 0))
	ends, logs, _ := run200(t, deals, 6, func(c *Config) { c.OpenVecs, c.OpenPossible = true, PossK })
	if len(logs) != len(deals) {
		t.Fatalf("%d logs for %d deals", len(logs), len(deals))
	}
	differ := 0
	for k := 0; k < n; k++ {
		a := logs[k*reps]
		if len(a.Hand) != 7 || len(a.Vec) != 128 || len(a.HandVec) != 7 || len(a.HandCards) != 7 {
			t.Fatalf("opening %d: hand %d vec %d hand vecs %d", k, len(a.Hand), len(a.Vec), len(a.HandVec))
		}
		hc := slices.Clone(a.HandCards)
		h := slices.Clone(a.Hand)
		slices.Sort(hc)
		slices.Sort(h)
		if !slices.Equal(hc, h) {
			t.Fatalf("opening %d: vector cards %v, hand %v", k, a.HandCards, a.Hand)
		}
		for j := 1; j < reps; j++ {
			b := logs[k*reps+j]
			// The hand's objects (and so its tokens' order) differ between deals; the network has no token positions,
			// so its numbers agree up to float summation order.
			if !slices.Equal(a.Hand, b.Hand) || a.OnPlay != b.OnPlay || !near(a.F, b.F) || !near(a.Vec, b.Vec) ||
				!near([]float32{a.Value}, []float32{b.Value}) {
				t.Fatalf("opening %d replicate %d starts apart: %v/%v play %v/%v value %v/%v", k, j, a.Hand, b.Hand,
					a.OnPlay, b.OnPlay, a.Value, b.Value)
			}
			if !near(byCard(a.HandCards, a.HandVec), byCard(b.HandCards, b.HandVec)) {
				t.Fatalf("opening %d replicate %d: hand vectors differ", k, j)
			}
			if ends[k*reps] != ends[k*reps+j] {
				differ++
			}
		}
	}
	if differ == 0 {
		t.Fatal("every replicate game ended the same: the luck is not fresh")
	}
	// The same deals with a random set-model rule (possible-hands block on): the rule's decision is a function of the
	// learner's own view, so it is the same in every replicate.
	open := replicateDeals(n, reps, OpenFree)
	_, rl, st := run200(t, open, 6, func(c *Config) { c.OpenRule = []string{rule, rule} })
	for k := 0; k < n; k++ {
		for j := 1; j < reps; j++ {
			if rl[k*reps].RuleMull != rl[k*reps+j].RuleMull || !slices.Equal(rl[k*reps].Hand, rl[k*reps+j].Hand) {
				t.Fatalf("opening %d: the rule decided differently across replicates", k)
			}
		}
	}
	t.Logf("%d openings x %d replicates; %d replicate games differ; rule judged %d, redrew %d", n, reps, differ,
		st.OpenDec, st.OpenMull)
}

// TestOpenRuleUnchanged (exp 200): a never-redraw rule (value-threshold, also with an afterstate bottoming rule)
// leaves every game exactly as without it; an always-redraw rule redraws every first hand it judges. Raw, and with
// play-out search on both seats.
func TestOpenRuleUnchanged(t *testing.T) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	var deals []Deal
	for k := 0; k < 12; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 3) % 4, Seed: uint64(27000 + k/2), Learner: k % 2})
	}
	never := writeRule(t, OpenRule{Kind: RuleValueThreshold, Play: -2, Draw: -2})
	always := writeRule(t, OpenRule{Kind: RuleValueThreshold, Play: 2, Draw: 2})
	after := writeRule(t, OpenRule{Kind: RuleAfterstate})
	setNever := writeRule(t, randomSetModel(3, 0, 1e9))
	for _, mode := range []string{"raw", "playout"} {
		edit := func(c *Config) {}
		G := 4
		if mode == "playout" {
			if _, err := os.Stat(pool); err != nil {
				t.Skip("pool not found")
			}
			const R = 6
			deals = deals[:4]
			edit = func(c *Config) {
				c.Batch, c.Playout, c.OppPlayout, c.PlayoutRows, c.PlayoutTurns, c.PlayoutDepth = G*(1+R), 2, 2, R, 2, 12
				c.PlayoutTau, c.PlayoutCap, c.OppBelief, c.OppBeliefPool, c.GoThreads = 0.0067, 16, 400, pool, 2
			}
		}
		base, _, st0 := run200(t, deals, G, edit)
		for _, rr := range [][2]string{{never, ""}, {never, after}, {setNever, after}} {
			same, _, st := run200(t, deals, G, func(c *Config) {
				edit(c)
				c.OpenRule = []string{rr[0], rr[0]}
				if rr[1] != "" {
					c.BottomRule = []string{rr[1], rr[1]}
				}
			})
			for k := range deals {
				if base[k] != same[k] {
					t.Fatalf("%s: deal %d changed under a never-redraw rule %v: %+v %+v", mode, k, rr, base[k], same[k])
				}
			}
			if st.OpenMull != 0 || st.OpenDec < int64(len(deals)) || st.PoDecisions != st0.PoDecisions {
				t.Fatalf("%s: never rule judged %d, redrew %d; play-out decisions %d vs %d", mode, st.OpenDec,
					st.OpenMull, st.PoDecisions, st0.PoDecisions)
			}
		}
		diff, logs, st := run200(t, deals, G, func(c *Config) {
			edit(c)
			c.OpenRule, c.BottomRule = []string{always, always}, []string{after, after}
		})
		changed := 0
		for k := range deals {
			if base[k] != diff[k] {
				changed++
			}
			if !logs[k].RuleMull || logs[k].Mulls < 1 || !logs[k].RuleBottom {
				t.Fatalf("%s: deal %d: the always rule did not redraw and bottom by rule: %+v", mode, k, logs[k])
			}
		}
		if st.OpenMull < int64(len(deals)) || st.BottomDec < int64(len(deals)) || changed == 0 {
			t.Fatalf("%s: always rule: %d redrawn, %d bottoms, %d games changed", mode, st.OpenMull, st.BottomDec, changed)
		}
		t.Logf("%s: never rules identical on %d deals; always rule changed %d games", mode, len(deals), changed)
	}
}

// TestBottomBranches200 (exp 200): forced-bottom branches of one redrawn hand are identical up to the card put back
// (same redrawn seven and candidates in every branch, branch k puts back candidate k), the first branch logs the
// network's numbers for every candidate (probabilities summing to at most 1, six-card afterstates holding the seven
// minus that card), and turn values are logged without changing any game.
func TestBottomBranches200(t *testing.T) {
	var base []Deal
	for k := 0; k < 4; k++ {
		base = append(base, Deal{A: k % 4, B: (k + 1) % 4, Seed: uint64(52000 + k), Learner: k % 2, Open: OpenRedraw,
			BottomChoice: 1, HandSeed: uint64(53000 + k)})
	}
	vec := func(c *Config) { c.OpenVecs, c.OpenTurns = true, true }
	ends0, first, _ := run200(t, base, 4, vec)
	plain, _, _ := run200(t, base, 4, nil)
	var deals []Deal
	var who [][2]int
	for k, d := range base {
		if plain[k] != ends0[k] {
			t.Fatalf("deal %d: logging vectors and turn values changed the game", k)
		}
		r := first[k]
		u := len(r.BottomCands)
		if u < 2 || len(r.BottomP) != u || len(r.BottomAV) != u || len(r.BottomVec) != u || len(r.BottomHandVec) != u {
			t.Fatalf("deal %d: %d candidates, %d probs, %d values", k, u, len(r.BottomP), len(r.BottomAV))
		}
		var ps float32
		for i, c := range r.BottomCands {
			ps += r.BottomP[i]
			if len(r.BottomVec[i]) != 128 || len(r.BottomHandVec[i]) != 6 || len(r.BottomHandCards[i]) != 6 ||
				r.BottomAV[i] < -1 || r.BottomAV[i] > 1 {
				t.Fatalf("deal %d cand %d: afterstate shapes %d %d value %v", k, i, len(r.BottomVec[i]),
					len(r.BottomHandVec[i]), r.BottomAV[i])
			}
			left := slices.Clone(r.BottomHand)
			left = slices.Delete(left, slices.Index(left, c), slices.Index(left, c)+1)
			got := slices.Clone(r.BottomHandCards[i])
			slices.Sort(left)
			slices.Sort(got)
			if !slices.Equal(left, got) {
				t.Fatalf("deal %d cand %d: afterstate hand %v, want %v", k, i, got, left)
			}
		}
		if ps > 1.0001 || ps <= 0 {
			t.Fatalf("deal %d: candidate probabilities sum to %v", k, ps)
		}
		if len(r.TurnV) != 3 {
			t.Fatalf("deal %d: turn values %v", k, r.TurnV)
		}
		for i := 2; i <= u; i++ {
			dd := d
			dd.BottomChoice = i
			deals = append(deals, dd)
			who = append(who, [2]int{k, i - 1})
		}
	}
	_, rest, _ := run200(t, deals, 4, vec)
	for j, w := range who {
		r0, r := first[w[0]], rest[j]
		if !slices.Equal(r0.Hand, r.Hand) || len(r.Bottom) != 1 || r.Bottom[0] != r0.BottomCands[w[1]] {
			t.Fatalf("hand %d branch %d: first seven %v/%v, put back %v want %d", w[0], w[1], r0.Hand, r.Hand,
				r.Bottom, r0.BottomCands[w[1]])
		}
	}
	t.Logf("%d hands, %d extra branches; turn values of hand 0: %v", len(base), len(deals), first[0].TurnV)
}

// near: same length and every entry within 1e-5.
func near(a, b []float32) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if d := a[i] - b[i]; d > 1e-5 || d < -1e-5 {
			return false
		}
	}
	return true
}

// byCard flattens hand vectors sorted by card (ties keep their order; equal cards have equal vectors up to floats).
func byCard(cards []int32, vecs [][]float32) []float32 {
	idx := make([]int, len(cards))
	for i := range idx {
		idx[i] = i
	}
	slices.SortStableFunc(idx, func(x, y int) int { return int(cards[x]) - int(cards[y]) })
	var out []float32
	for _, i := range idx {
		out = append(out, vecs[i]...)
	}
	return out
}

// TestRedrawSeed (exp 200 stage A): deals sharing HandSeed and RedrawSeed (and the learner's deck) reach the first
// bottoming with the same seven, candidates and network numbers, whatever the opponent's deck and the luck; another
// RedrawSeed gives another seven.
func TestRedrawSeed(t *testing.T) {
	var deals []Deal
	for k := 0; k < 4; k++ {
		for j := 0; j < 3; j++ {
			d := Deal{A: 0, B: 1 + j, Seed: uint64(81000 + 31*k + j), Learner: 0, Open: OpenRedraw, BottomChoice: 1,
				HandSeed: uint64(82000 + k), RedrawSeed: uint64(83000 + k)}
			if k%2 == 1 {
				d.A, d.B, d.Learner = d.B, 0, 1
			}
			deals = append(deals, d)
		}
	}
	ends, logs, _ := run200(t, deals, 6, func(c *Config) { c.OpenVecs = true })
	differ := 0
	for k := 0; k < 4; k++ {
		a := logs[3*k]
		if len(a.BottomHand) != 7 || len(a.BottomCands) < 2 {
			t.Fatalf("hand %d: seven %v candidates %v", k, a.BottomHand, a.BottomCands)
		}
		for j := 1; j < 3; j++ {
			b := logs[3*k+j]
			// candidates come in option (object) order, which differs between deals: compare by card
			ca, cb := slices.Clone(a.BottomCands), slices.Clone(b.BottomCands)
			slices.Sort(ca)
			slices.Sort(cb)
			one := func(v []float32) [][]float32 {
				out := make([][]float32, len(v))
				for i, x := range v {
					out[i] = []float32{x}
				}
				return out
			}
			if !slices.Equal(a.BottomHand, b.BottomHand) || !slices.Equal(ca, cb) ||
				!near(byCard(a.BottomCands, one(a.BottomAV)), byCard(b.BottomCands, one(b.BottomAV))) ||
				!near(byCard(a.BottomCands, one(a.BottomP)), byCard(b.BottomCands, one(b.BottomP))) {
				t.Fatalf("hand %d replicate %d: %v/%v cands %v/%v values %v/%v", k, j, a.BottomHand, b.BottomHand,
					a.BottomCands, b.BottomCands, a.BottomAV, b.BottomAV)
			}
			if ends[3*k] != ends[3*k+j] {
				differ++
			}
		}
		if k > 0 && slices.Equal(a.BottomHand, logs[0].BottomHand) {
			t.Fatalf("hand %d: same seven as hand 0", k)
		}
	}
	if differ == 0 {
		t.Fatal("no replicate game differs")
	}
}
