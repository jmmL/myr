package organic

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// runPlayout plays deals with model 0 choosing by play-outs and model 1 raw, answering every row with logits and a
// value hashed from the row's encoded input (so answers do not depend on row order or timing). It returns the stats,
// each deal's winner and the number of encoded positions checked for hidden information.
func runPlayout(t *testing.T, clair bool) (Stats, map[int32]int32, int64) {
	return runPlayoutCfg(t, clair, nil)
}

func runPlayoutCfg(t *testing.T, clair bool, mod func(*Config)) (Stats, map[int32]int32, int64) {
	return runPlayoutEnv(t, clair, mod, nil)
}

// runPlayoutEnv is runPlayoutCfg with a hook on the Env before the games start.
func runPlayoutEnv(t *testing.T, clair bool, mod func(*Config), hook func(*Env)) (Stats, map[int32]int32, int64) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	var deals []Deal
	for k := 0; k < 4; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 2) % 4, Seed: uint64(600 + k/2), Learner: k % 2})
	}
	const G, R = 4, 6
	cfg := Config{Decks: sampleDecks(t, 4), Batch: G * (1 + R), Opp: OppSelf, Deals: deals, Mulligans: 2,
		Search: true, Playout: 2, PlayoutRows: R, PlayoutTurns: 2, PlayoutDepth: 12, PlayoutTau: 0.1,
		PlayoutClairvoyant: clair, OppModelSims: 0, Greedy: true, // greedy raw seat: games do not depend on
		// which slot (and slot random stream) a deal lands in, so the repeat check isolates the play-outs
		OppBelief: 400, OppBeliefPool: pool}
	if mod != nil {
		mod(&cfg)
	}
	e, b := newTestEnv(t, cfg)
	O := e.Config().Options
	B := G * (1 + R)
	sb := &SearchBuffers{Model: make([]int32, B), Logits: make([]float32, B*O), Value: make([]float32, B)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	var checked atomic.Int64
	if !clair {
		e.leafHook = func(i int, s *dirac.State, d *dirac.Decision) {
			checked.Add(1)
			checkHiddenAt(t, e, b, i, s, d)
		}
	}
	if hook != nil {
		hook(e)
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	winners := map[int32]int32{}
	for step := 0; step < 5000000; step++ {
		for i := range b.Active {
			if b.EndGame[i] >= 0 {
				if i >= G {
					t.Fatalf("game end reported on play-out row %d", i)
				}
				winners[b.EndDeal[i]] = b.EndWinner[i]
			}
			if b.Active[i] == 1 {
				h := e.rowHash(i)
				for k := 0; k < O; k++ {
					h = splitmix(h)
					sb.Logits[i*O+k] = float32(h%1000)/250 - 2
				}
				h = splitmix(h)
				sb.Value[i] = float32(h%1000)/1000 - 0.5
			}
		}
		done := true
		for _, sl := range e.slots {
			if !sl.done {
				done = false
			}
		}
		if done {
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	if len(winners) != len(deals) {
		t.Fatalf("%d of %d deals ended", len(winners), len(deals))
	}
	return e.Stats(), winners, checked.Load()
}

// TestPlayout: play-out search plays whole games; every position it encodes (real and imagined, both seats) shows
// only what the deciding player may see; land plays are searched; the same inputs give the same games.
func TestPlayout(t *testing.T) {
	st, win, checked := runPlayout(t, false)
	t.Logf("%+v; %d positions checked for hidden information", st, checked)
	if st.PoDecisions == 0 || tooManyMisses(st) || st.PoByKind[poLand] == 0 || st.PoStopTurn == 0 || st.PoStopEnd+st.PoStopDepth == 0 {
		t.Fatalf("play-out search looks wrong: %+v", st)
	}
	if want := 2 * st.PoCands; st.PoPlayouts != want {
		t.Fatalf("play-outs %d, want 2 per candidate (%d)", st.PoPlayouts, want)
	}
	if checked < st.PoEvals {
		t.Fatalf("only %d positions checked, %d play-out model decisions", checked, st.PoEvals)
	}
	st2, win2, _ := runPlayout(t, false)
	if st2.PoPlayouts != st.PoPlayouts || st2.PoEvals != st.PoEvals || st2.PoOverByKind != st.PoOverByKind {
		t.Fatalf("not deterministic: %+v vs %+v", st, st2)
	}
	for d, w := range win {
		if win2[d] != w {
			t.Fatalf("deal %d winner %d then %d", d, w, win2[d])
		}
	}
}

// tooManyMisses: more than 1% of play-outs could not make their candidate move. A few can miss legitimately: at a
// "look at the top cards, take one" choice (ChGenDig) the imagined world re-deals the player's library, so the card the
// real menu offers may not be among the dug cards there. The leak fix (exp 146) changed the encoded rows the tests'
// stand-in model hashes, so their games now reach such a choice (2 misses in TestPlayout, 3 in TestPlayoutBothSeats).
func tooManyMisses(st Stats) bool { return st.PoMiss*100 > st.PoPlayouts }

// TestPlayoutClairvoyant: the diagnostic arm (real opponent hand in play-outs) runs and differs from the closed list.
func TestPlayoutClairvoyant(t *testing.T) {
	st, _, _ := runPlayout(t, true)
	if st.PoDecisions == 0 || tooManyMisses(st) { // a re-shuffled library can drop a rare pick
		t.Fatalf("clairvoyant play-outs look wrong: %+v", st)
	}
}

// TestPlayoutNoHeuristic: nothing hand-written can decide or score for the play-out seat. The play-out code names no
// hand-written player or leaf, and its dealer's bot and evaluator are the model.
func TestPlayoutNoHeuristic(t *testing.T) {
	src, err := os.ReadFile("playout.go")
	if err != nil {
		t.Fatal(err)
	}
	code := string(src)
	if i := strings.Index(code, "\nimport"); i >= 0 {
		code = code[i:] // the header comment may name what it avoids
	}
	for _, bad := range []string{"hbot", "Heuristic", "HeuristicLeaf", ".Bot.Pick", "sl.bot", "sl.net"} {
		if strings.Contains(code, bad) {
			t.Fatalf("playout.go references %q", bad)
		}
	}
	e, err := New(Config{Decks: sampleDecks(t, 2), Batch: 3, Search: true, Playout: 1, PlayoutRows: 2,
		PlayoutClairvoyant: true})
	if err != nil {
		t.Fatal(err)
	}
	sl := e.slots[0]
	z := e.newModelSeat(sl, 0, 0, 100)
	if z.po == nil || z.sr != nil {
		t.Fatal("model 0 should play by play-outs only (no tree searcher)")
	}
	if _, ok := z.po.dealer.Bot.(*pyEval); !ok {
		t.Fatalf("dealer bot is %T, want the model", z.po.dealer.Bot)
	}
	if _, ok := z.po.dealer.Eval.(*pyEval); !ok {
		t.Fatalf("dealer evaluator is %T, want the model", z.po.dealer.Eval)
	}
}

// TestPlayoutVsRootPar: exp 060 stage 2's match, play-out search (model 0) against root-parallel tree search (model 1,
// OppRootPar) sharing the slot's extra rows; every encoded row passes the hidden-information check.
func TestPlayoutVsRootPar(t *testing.T) {
	st, win, checked := runPlayoutCfg(t, false, func(c *Config) {
		c.OppModelSims, c.OppRootPar, c.Greedy = 24, 4, false
	})
	t.Logf("%+v; %d positions checked", st, checked)
	if len(win) == 0 || st.PoDecisions == 0 || st.Searched == 0 || st.Sims < st.Searched*20 || tooManyMisses(st) {
		t.Fatalf("play-out vs root-parallel match looks wrong: %+v", st)
	}
}

// TestPlayoutBothSeats (exp 065): model 1's seat also searches by play-outs at its own count (OppPlayout); every
// position either seat's play-outs encode passes the hidden-information check, and the counts add up per seat.
func TestPlayoutBothSeats(t *testing.T) {
	st0, _, _ := runPlayout(t, false)
	st, win, checked := runPlayoutCfg(t, false, func(c *Config) { c.OppPlayout = 3 })
	t.Logf("%+v; %d positions checked", st, checked)
	if len(win) == 0 || tooManyMisses(st) || st.PoDecisions <= st0.PoDecisions || checked < st.PoEvals {
		t.Fatalf("two-seat play-out match looks wrong: %+v (one seat: %d decisions)", st, st0.PoDecisions)
	}
	// every candidate gets 2 (model 0) or 3 (model 1) play-outs, and model 1 searched some
	if st.PoPlayouts <= 2*st.PoCands || st.PoPlayouts >= 3*st.PoCands {
		t.Fatalf("play-outs %d for %d candidates: want between 2x and 3x", st.PoPlayouts, st.PoCands)
	}
	if _, err := New(Config{Decks: sampleDecks(t, 2), Batch: 3, Search: true, OppPlayout: 2, PlayoutRows: 2,
		OppBelief: 400, OppBeliefPool: "../../draft-zero/data/gorge/pool.tsv"}); err == nil {
		t.Fatal("opp_playout without playout accepted")
	}
}

// TestPlayoutWorkers (exp 071): stepping the play-outs on 4 goroutines (each with its own rows, fork pool and dealer)
// plays the same games as on one: the same picks with the same Q sums at every decision and the same counters, with
// rows answered by the caller and, given an export of a3 (ORGW, or organic/runs/069-speed/a3.orgw), in Go on the
// workers (with the plain-Go gemm: Accelerate's last bits change under concurrent calls, so a3's answers there are
// reproducible only to ~1e-6). Every position the play-outs encode passes the hidden-information check.
func TestPlayoutWorkers(t *testing.T) {
	type run struct {
		st    Stats
		win   map[int32]int32
		picks map[int][]string
	}
	play := func(workers int, gonet string) run {
		var mu sync.Mutex
		var env *Env
		picks := map[int][]string{}
		st, win, checked := runPlayoutEnv(t, false, func(c *Config) {
			c.PlayoutWorkers = workers
			if gonet != "" {
				c.GoNet = []string{gonet}
			}
		}, func(e *Env) {
			env = e
			e.pickHook = func(deal int, a dirac.Action, q []float64) {
				mu.Lock()
				defer mu.Unlock()
				line := fmt.Sprint(a)
				for _, x := range q {
					line += fmt.Sprintf(" %x", math.Float64bits(x))
				}
				picks[deal] = append(picks[deal], line)
			}
		})
		if n := len(env.slots[0].mseat[0].po.workers); n != workers {
			t.Fatalf("%d play-out workers, want %d", n, workers)
		}
		if checked < st.PoEvals || st.PoDecisions == 0 || tooManyMisses(st) {
			t.Fatalf("workers %d: %d positions checked for %d play-out model decisions: %+v", workers, checked, st.PoEvals, st)
		}
		clearWall(&st) // wall-clock
		return run{st, win, picks}
	}
	nets := []string{""}
	orgw := os.Getenv("ORGW")
	if orgw == "" {
		orgw = "../../organic/runs/069-speed/a3.orgw"
	}
	if _, err := os.Stat(orgw); err == nil {
		nets = append(nets, orgw)
	} else {
		t.Log("no a3 export: Go answers not checked")
	}
	gemmPlain = true // bit-reproducible under concurrency (Accelerate is not: gonet_gemm_plain.go)
	defer func() { gemmPlain = false }()
	for _, net := range nets {
		one, four := play(1, net), play(4, net)
		t.Logf("go net %q: %d decisions, %d play-outs, %d model steps, %d Go evals", net, one.st.PoDecisions,
			one.st.PoPlayouts, one.st.PoEvals, one.st.GoEvals)
		if one.st != four.st {
			t.Fatalf("go net %q: stats differ\n1: %+v\n4: %+v", net, one.st, four.st)
		}
		if net != "" && one.st.GoEvals < one.st.PoEvals {
			t.Fatalf("Go answered %d of %d play-out model decisions", one.st.GoEvals, one.st.PoEvals)
		}
		for d, w := range one.win {
			if four.win[d] != w {
				t.Fatalf("go net %q: deal %d winner %d then %d", net, d, w, four.win[d])
			}
		}
		n := 0
		for d, p := range one.picks {
			q := four.picks[d]
			if len(q) != len(p) {
				t.Fatalf("go net %q: deal %d: %d picks then %d", net, d, len(p), len(q))
			}
			for k := range p {
				if p[k] != q[k] {
					t.Fatalf("go net %q: deal %d pick %d: %s then %s", net, d, k, p[k], q[k])
				}
			}
			n += len(p)
		}
		if n == 0 || len(four.picks) != len(one.picks) {
			t.Fatalf("go net %q: %d picks over %d deals, then %d deals", net, n, len(one.picks), len(four.picks))
		}
	}
}

// TestRecordAct (a4, exp 074): a play-out seat with PlayoutFrac searches a share of its decisions and records every
// multi-option decision with the move taken; model 1's seat (raw, the frozen opponent's) records nothing.
func TestRecordAct(t *testing.T) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	var deals []Deal
	for k := 0; k < 4; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 2) % 4, Seed: uint64(700 + k), Learner: k % 2})
	}
	const G, R = 4, 6
	cfg := Config{Decks: sampleDecks(t, 4), Batch: G * (1 + R), Opp: OppSelf, Deals: deals, Mulligans: 2,
		Search: true, Playout: 2, PlayoutRows: R, PlayoutTurns: 2, PlayoutDepth: 12, PlayoutTau: 0.1,
		PlayoutFrac: 0.5, PlayoutTargetTau: 0.2, Record: true, OppBelief: 400, OppBeliefPool: pool}
	e, b := newTestEnv(t, cfg)
	O := e.Config().Options
	B := G * (1 + R)
	sb := &SearchBuffers{Model: make([]int32, B), Logits: make([]float32, B*O), Value: make([]float32, B)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	if err := e.BindRecord(make([]int32, B), make([]float32, B*O), make([]float32, B)); err != nil {
		t.Fatal(err)
	}
	if err := e.BindRecordAct(make([]int32, B), make([]float32, B), make([]float32, B)); err != nil {
		t.Fatal(err)
	}
	// exp 085: per-option log-probabilities and play-out scores, checked against Target and RootQ below
	if err := e.BindRecordQ(make([]float32, B*O), make([]float32, B*O), make([]int32, B*O)); err != nil {
		t.Fatal(err)
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	var searched, raw, ends int
	for step := 0; step < 5000000; step++ {
		for i := range b.Active {
			if b.EndGame[i] >= 0 {
				ends++
			}
			if r := sb.Record[i]; r > 0 {
				if i >= G {
					t.Fatalf("record row %d is a play-out row", i)
				}
				if d := b.Deal[i]; d < 0 || int(b.Seat[i]) != deals[d].Learner {
					t.Fatalf("record row for seat %d of deal %d (learner %d)", b.Seat[i], d, deals[d].Learner)
				}
				n := int(b.NOpt[i])
				a := int(sb.Act[i])
				if n < 2 || a < 0 || a >= n {
					t.Fatalf("record row: act %d of %d options", a, n)
				}
				tg := sb.Target[i*O : i*O+n]
				checkRecordQ(t, sb, i, O, n, a, r, cfg.PlayoutTargetTau)
				switch r {
				case 1:
					searched++
					var sum float32
					for _, x := range tg {
						if x >= 0 {
							sum += x
						} else if x != -1 {
							t.Fatalf("target entry %v", x)
						}
					}
					if sum < 0.999 || sum > 1.001 || tg[a] < 0 || sb.LogP[i] != 0 || sb.RootQ[i] < 0 || sb.RootQ[i] > 1 {
						t.Fatalf("searched row: target sum %v, target at move %v, logp %v, rootq %v", sum, tg[a], sb.LogP[i], sb.RootQ[i])
					}
				case 2:
					raw++
					if sb.LogP[i] > 0 {
						t.Fatalf("raw row logp %v", sb.LogP[i])
					}
					for _, x := range tg {
						if x != 0 {
							t.Fatalf("raw row with a target")
						}
					}
				}
			}
			if b.Active[i] == 1 {
				h := e.rowHash(i)
				for k := 0; k < O; k++ {
					h = splitmix(h)
					sb.Logits[i*O+k] = float32(h%1000)/250 - 2
				}
				h = splitmix(h)
				sb.Value[i] = float32(h%1000)/1000 - 0.5
			}
		}
		done := true
		for _, sl := range e.slots {
			if !sl.done {
				done = false
			}
		}
		if done {
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	if ends != len(deals) {
		t.Fatalf("%d of %d deals ended", ends, len(deals))
	}
	frac := float64(searched) / float64(searched+raw)
	t.Logf("record rows: %d searched, %d raw (share %.2f)", searched, raw, frac)
	if searched == 0 || raw == 0 || frac < 0.25 || frac > 0.75 {
		t.Fatalf("searched share %.2f of %d rows", frac, searched+raw)
	}
}

// checkRecordQ (exp 085): LogPi is a distribution over the row's options; a searched row's CandQ/CandN give back its
// Target (p·exp(Q/tau) over the candidates with play-outs) and RootQ; a raw row has no play-out scores.
func checkRecordQ(t *testing.T, sb *SearchBuffers, i, O, n, a int, r int32, tau float64) {
	t.Helper()
	lpi, cq, cn, tg := sb.LogPi[i*O:i*O+n], sb.CandQ[i*O:i*O+n], sb.CandN[i*O:i*O+n], sb.Target[i*O:i*O+n]
	var ps float64
	for _, x := range lpi {
		ps += math.Exp(float64(x))
	}
	if math.Abs(ps-1) > 1e-4 {
		t.Fatalf("row %d: exp(LogPi) sums to %v", i, ps)
	}
	if math.Abs(float64(lpi[a])-float64(sb.LogP[i])) > 1e-4 && r == 2 {
		t.Fatalf("row %d: LogPi at the move %v, LogP %v", i, lpi[a], sb.LogP[i])
	}
	if r == 2 {
		for j := range cq {
			if cq[j] != -1 || cn[j] != 0 {
				t.Fatalf("raw row %d with play-out scores", i)
			}
		}
		return
	}
	w := make([]float64, n)
	var tot, mx float64 = 0, math.Inf(-1)
	for j := range cq {
		if cn[j] > 0 {
			if cq[j] < 0 || cq[j] > 1 || tg[j] < 0 {
				t.Fatalf("row %d option %d: CandQ %v N %d target %v", i, j, cq[j], cn[j], tg[j])
			}
			w[j] = float64(lpi[j]) + float64(cq[j])/tau
			mx = max(mx, w[j])
		} else if cq[j] != -1 || tg[j] >= 0 {
			t.Fatalf("row %d option %d without play-outs: CandQ %v target %v", i, j, cq[j], tg[j])
		}
	}
	for j := range cq {
		if cn[j] > 0 {
			w[j] = math.Exp(w[j] - mx)
			tot += w[j]
		}
	}
	for j := range cq {
		if cn[j] > 0 && math.Abs(w[j]/tot-float64(tg[j])) > 1e-3 {
			t.Fatalf("row %d option %d: target %v, rebuilt %v", i, j, tg[j], w[j]/tot)
		}
	}
	if cn[a] == 0 || math.Abs(float64(cq[a]-sb.RootQ[i])) > 1e-6 {
		t.Fatalf("row %d: move without play-outs (N %d) or CandQ %v != RootQ %v", i, cn[a], cq[a], sb.RootQ[i])
	}
}

// TestPlayoutHalving (exp 066): sequential halving spends about the same play-outs as equal allocation, never more,
// keeps the hidden-information check, and picks the same moves whatever the worker count.
func TestPlayoutHalving(t *testing.T) {
	play := func(sh bool, workers int) (Stats, map[int][]string) {
		var mu sync.Mutex
		picks := map[int][]string{}
		st, _, checked := runPlayoutEnv(t, false, func(c *Config) {
			c.Playout = 6
			c.PlayoutHalving = sh
			c.PlayoutWorkers = workers
		}, func(e *Env) {
			e.pickHook = func(deal int, a dirac.Action, q []float64) {
				mu.Lock()
				defer mu.Unlock()
				line := fmt.Sprint(a)
				for _, x := range q {
					line += fmt.Sprintf(" %x", math.Float64bits(x))
				}
				picks[deal] = append(picks[deal], line)
			}
		})
		if checked < st.PoEvals || st.PoDecisions == 0 || tooManyMisses(st) {
			t.Fatalf("halving %v: %d positions checked for %d play-out model decisions", sh, checked, st.PoEvals)
		}
		return st, picks
	}
	eq, _ := play(false, 1)
	sh, p1 := play(true, 1)
	_, p3 := play(true, 3)
	if sh.PoSHDecisions == 0 {
		t.Fatal("no decision was searched by halving")
	}
	if eq.PoSHDecisions != 0 {
		t.Fatal("equal allocation counted halving decisions")
	}
	if sh.PoCands*6 < sh.PoPlayouts {
		t.Fatalf("halving spent %d play-outs, budget %d", sh.PoPlayouts, sh.PoCands*6)
	}
	t.Logf("equal: %d decisions, %d play-outs, %.1f on the move played; halving: %d decisions (%d halved), %d play-outs, %.1f on the move played",
		eq.PoDecisions, eq.PoPlayouts, float64(eq.PoChosenN)/float64(eq.PoDecisions),
		sh.PoDecisions, sh.PoSHDecisions, sh.PoPlayouts, float64(sh.PoChosenN)/float64(sh.PoDecisions))
	if fmt.Sprint(p1) != fmt.Sprint(p3) {
		t.Fatal("halving picks depend on the worker count")
	}
}

// TestPlayoutTemp (exp 123): PlayoutTemp 1 plays exactly the games of the default (unset); a lower temperature changes
// which imagined moves are sampled (and so the play-outs), for model 0's seat and, with OppPlayoutTemp, model 1's.
func TestPlayoutTemp(t *testing.T) {
	same := func(a, b Stats, wa, wb map[int32]int32) bool {
		if a.PoPlayouts != b.PoPlayouts || a.PoEvals != b.PoEvals || a.PoOverByKind != b.PoOverByKind ||
			a.PoStopEnd != b.PoStopEnd || a.PoStopDepth != b.PoStopDepth {
			return false
		}
		// Which slot gets which deal varies, and with it the order of this sum, so two equal searches can differ in the
		// last bits.
		if math.Abs(a.PoQSpread-b.PoQSpread) > 1e-9*math.Abs(a.PoQSpread) {
			return false
		}
		for d, w := range wa {
			if wb[d] != w {
				return false
			}
		}
		return true
	}
	st0, win0, _ := runPlayout(t, false)
	st1, win1, _ := runPlayoutCfg(t, false, func(c *Config) { c.PlayoutTemp = 1 })
	if !same(st0, st1, win0, win1) {
		t.Fatalf("PlayoutTemp 1 differs from unset: %+v vs %+v", st0, st1)
	}
	stT, winT, checked := runPlayoutCfg(t, false, func(c *Config) { c.PlayoutTemp = 0.25 })
	t.Logf("T 0.25: %+v; %d positions checked", stT, checked)
	if tooManyMisses(stT) || checked < stT.PoEvals {
		t.Fatalf("PlayoutTemp 0.25 looks wrong: %+v", stT)
	}
	if same(st0, stT, win0, winT) {
		t.Fatal("PlayoutTemp 0.25 changed nothing")
	}
	// model 1's seat: OppPlayoutTemp alone changes the two-seat match; PlayoutTemp alone also does; 1 changes nothing
	b0, wb0, _ := runPlayoutCfg(t, false, func(c *Config) { c.OppPlayout = 3 })
	b1, wb1, _ := runPlayoutCfg(t, false, func(c *Config) { c.OppPlayout = 3; c.OppPlayoutTemp = 1; c.PlayoutTemp = 1 })
	if !same(b0, b1, wb0, wb1) {
		t.Fatal("OppPlayoutTemp 1 differs from unset")
	}
	bT, wbT, _ := runPlayoutCfg(t, false, func(c *Config) { c.OppPlayout = 3; c.OppPlayoutTemp = 0.25 })
	if same(b0, bT, wb0, wbT) {
		t.Fatal("OppPlayoutTemp 0.25 changed nothing")
	}
}

// TestPlayoutDumpAndZeroDepth (exp 125 / 126): the dump reproduces every decision's Q sums and changes no game;
// PlayoutDepth < 0 scores each candidate by the value head at the first position after the move (no policy calls).
func TestPlayoutDumpAndZeroDepth(t *testing.T) {
	path := filepath.Join(t.TempDir(), "dump.jsonl")
	var qs [][]float64
	st0, win0, _ := runPlayout(t, false)
	st1, win1, _ := runPlayoutEnv(t, false, func(c *Config) { c.PlayoutDump = path }, func(e *Env) {
		e.pickHook = func(deal int, a dirac.Action, q []float64) { qs = append(qs, append([]float64(nil), q...)) }
	})
	if st0.PoPlayouts != st1.PoPlayouts || st0.PoEvals != st1.PoEvals || st0.PoOverByKind != st1.PoOverByKind {
		t.Fatalf("dump changed the search: %+v vs %+v", st0, st1)
	}
	for d, w := range win0 {
		if win1[d] != w {
			t.Fatal("dump changed a game")
		}
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
	if int64(len(lines)) != st1.PoDecisions || len(lines) != len(qs) {
		t.Fatalf("%d dump lines, %d decisions, %d hooks", len(lines), st1.PoDecisions, len(qs))
	}
	// decisions of different slots interleave in both, so match each hook's Q sums to an unused dump line within the
	// dump's rounding (4 decimals per play-out)
	var dq [][]float64
	for _, l := range lines {
		var r struct {
			C, K int
			V    []float64
		}
		if err := json.Unmarshal([]byte(l), &r); err != nil {
			t.Fatal(err)
		}
		if len(r.V) != r.C*r.K {
			t.Fatalf("line has %d scores for C %d K %d", len(r.V), r.C, r.K)
		}
		q := make([]float64, r.C)
		for jb, v := range r.V {
			if v >= 0 {
				q[jb%r.C] += v
			}
		}
		dq = append(dq, q)
	}
	used := make([]bool, len(dq))
	for _, q := range qs {
		found := false
		for i, d := range dq {
			if used[i] || len(d) != len(q) {
				continue
			}
			ok := true
			for c := range q {
				if math.Abs(q[c]-d[c]) > 1e-3 {
					ok = false
					break
				}
			}
			if ok {
				used[i], found = true, true
				break
			}
		}
		if !found {
			t.Fatalf("no dump line matches Q sums %v", q)
		}
	}
	stV, _, _ := runPlayoutCfg(t, false, func(c *Config) { c.PlayoutDepth = -1 })
	t.Logf("depth -1: %+v", stV)
	if stV.PoEvals != 0 || stV.PoPlayouts == 0 || stV.PoMiss*100 > stV.PoPlayouts {
		t.Fatalf("depth -1 should make no policy calls inside play-outs: %+v", stV)
	}
}

// TestPlayoutEarlyStop (exp 126 stage 2): with one round of all worlds the rule cannot stop early and plays the same
// games as no rule; a loose one stops early on some decisions and plays fewer play-outs. (A strict z still stops when
// every shared world shows the same score gap: zero spread, as in the offline replay organic/earlystop_126.py.)
func TestPlayoutEarlyStop(t *testing.T) {
	base := func(c *Config) { c.Playout, c.PlayoutStopStep = 8, 2 }
	st0, win0, _ := runPlayoutCfg(t, false, base)
	stN, winN, _ := runPlayoutCfg(t, false, func(c *Config) { base(c); c.PlayoutStopZ, c.PlayoutStopStep = 2, 8 })
	if stN.PoStopDecisions == 0 || stN.PoStopWorlds != stN.PoStopFull {
		t.Fatalf("one round should run every world: %+v", stN)
	}
	if st0.PoPlayouts != stN.PoPlayouts || st0.PoOverByKind != stN.PoOverByKind {
		t.Fatalf("one round changed the search: %+v vs %+v", st0, stN)
	}
	for d, w := range win0 {
		if winN[d] != w {
			t.Fatal("one round changed a game")
		}
	}
	stZ, _, _ := runPlayoutCfg(t, false, func(c *Config) { base(c); c.PlayoutStopZ = 0.5 })
	t.Logf("z 0.5: %d decisions stopped, worlds %d of %d, play-outs %d (full rule: %d)", stZ.PoStopDecisions,
		stZ.PoStopWorlds, stZ.PoStopFull, stZ.PoPlayouts, st0.PoPlayouts)
	if stZ.PoStopWorlds >= stZ.PoStopFull || stZ.PoStopWorlds < 2*stZ.PoStopDecisions {
		t.Fatalf("z 0.5 should stop early on some decisions, never before one round: %+v", stZ)
	}
	// the about-equal stop only adds ways to stop: never a larger share of worlds than the same z without it
	stE, _, _ := runPlayoutCfg(t, false, func(c *Config) { base(c); c.PlayoutStopZ, c.PlayoutStopEq = 2, 0.05 })
	stZ2, _, _ := runPlayoutCfg(t, false, func(c *Config) { base(c); c.PlayoutStopZ = 2 })
	t.Logf("z 2: worlds %d of %d; z 2 + eq 0.05: %d of %d", stZ2.PoStopWorlds, stZ2.PoStopFull, stE.PoStopWorlds, stE.PoStopFull)
	// The two runs play different games once a stop changes a move, so the shares are compared with a 1-point
	// margin (exp 193: seen-card worlds moved this from 0.680 vs 0.679 to a 0.002 inversion on 4 games).
	if stE.PoStopDecisions == 0 || 100*stE.PoStopWorlds*stZ2.PoStopFull > 101*stZ2.PoStopWorlds*stE.PoStopFull {
		t.Fatalf("eq should not use a larger share of worlds than z alone: %+v vs %+v", stE, stZ2)
	}
}

// TestPlayoutClairvoyantSeat (exp 194): PlayoutClairvoyantModels deals the real hidden cards in one seat's searches
// only. All-false is the closed list exactly; all-true is PlayoutClairvoyant exactly (play-outs and imagined look-ahead
// worlds); one seat on changes games, and differently from both seats on.
func TestPlayoutClairvoyantSeat(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(4, 21940)
	look := func(c *Config) { c.PlayoutLookTau = []float64{0.03, 0.03} }
	both := func(m ...bool) func(*Config) {
		return func(c *Config) { look(c); c.PlayoutClairvoyantModels = m }
	}
	base, _ := runLook(t, deals, 2, 4, look)
	off, _ := runLook(t, deals, 2, 4, both(false, false))
	if fmt.Sprint(base) != fmt.Sprint(off) {
		t.Fatalf("all-false per-seat switch changed the games:\n%v\n%v", base, off)
	}
	global, _ := runLook(t, deals, 2, 4, func(c *Config) { look(c); c.PlayoutClairvoyant = true })
	on, _ := runLook(t, deals, 2, 4, both(true, true))
	if fmt.Sprint(global) != fmt.Sprint(on) {
		t.Fatalf("all-true per-seat switch differs from PlayoutClairvoyant:\n%v\n%v", global, on)
	}
	one, st := runLook(t, deals, 2, 4, both(true, false))
	if fmt.Sprint(one) == fmt.Sprint(base) || fmt.Sprint(one) == fmt.Sprint(on) {
		t.Fatalf("seat-0-only clairvoyance did not act on one seat only:\nbase %v\none %v\nboth %v", base, one, on)
	}
	t.Logf("seat 0 clairvoyant: %v (closed list %v); %d play-out decisions", one, base, st.PoDecisions)
}
