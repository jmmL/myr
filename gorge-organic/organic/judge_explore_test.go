package organic

import (
	"fmt"
	"math"
	"os"
	"sort"
	"sync"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestPlayoutJudge (exp 078): a play-out judge that is the seat's own network changes nothing; another network's
// value head changes the Q sums but not how many play-outs or model steps are spent (the seat's model still plays).
func TestPlayoutJudge(t *testing.T) {
	a3, a4 := "../../organic/runs/069-speed/a3.orgw", "../../organic/runs/074-a4/A/final.orgw"
	for _, p := range []string{a3, a4} {
		if _, err := os.Stat(p); err != nil {
			t.Skip("exports not found: ", p)
		}
	}
	gemmPlain = true
	defer func() { gemmPlain = false }()
	play := func(judge string) (Stats, map[int][]string) {
		var mu sync.Mutex
		picks := map[int][]string{}
		st, _, _ := runPlayoutEnv(t, false, func(c *Config) {
			c.GoNet = []string{a3}
			if judge != "" {
				c.PlayoutJudge = []string{judge}
			}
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
		clearWall(&st)
		return st, picks
	}
	base, bp := play("")
	same, sp := play(a3)
	if base != same || fmt.Sprint(bp) != fmt.Sprint(sp) {
		t.Fatalf("own network as judge changed the search:\n%+v\n%+v", base, same)
	}
	other, op := play(a4)
	if fmt.Sprint(op) == fmt.Sprint(bp) {
		t.Fatalf("a4 as judge left every Q sum unchanged")
	}
	t.Logf("a3 judge: %d decisions, %d play-outs; a4 judge: %d decisions, %d play-outs", base.PoDecisions,
		base.PoPlayouts, other.PoDecisions, other.PoPlayouts)
}

// TestExploreMull (exp 080): with keep at ~100% odds, ExploreMull 0 never mulligans; ExploreMull 1 draws keep or
// mulligan uniformly (about half), and the record row keeps the policy's own log-probability.
func TestExploreMull(t *testing.T) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	run := func(x float64) (keeps, mulls int, minLP float32) {
		var deals []Deal
		for k := 0; k < 32; k++ {
			deals = append(deals, Deal{A: k % 4, B: (k + 1) % 4, Seed: uint64(900 + k), Learner: k % 2})
		}
		const G = 8
		cfg := Config{Decks: sampleDecks(t, 4), Batch: G, Opp: OppSelf, Deals: deals, Mulligans: 2, Search: true,
			Record: true, ExploreMull: x, MaxDecisions: 300}
		e, b := newTestEnv(t, cfg)
		O := e.Config().Options
		sb := &SearchBuffers{Model: make([]int32, G), Logits: make([]float32, G*O), Value: make([]float32, G)}
		if err := e.BindSearch(sb); err != nil {
			t.Fatal(err)
		}
		if err := e.BindRecord(make([]int32, G), make([]float32, G*O), make([]float32, G)); err != nil {
			t.Fatal(err)
		}
		if err := e.BindRecordAct(make([]int32, G), make([]float32, G), make([]float32, G)); err != nil {
			t.Fatal(err)
		}
		if err := e.SearchReset(); err != nil {
			t.Fatal(err)
		}
		for step := 0; step < 2000000; step++ {
			for i := range b.Active {
				if sb.Record[i] > 0 {
					a := int(sb.Act[i])
					switch dirac.ActionKind(b.OptI[(i*O+a)*OptNI]) {
					case dirac.AkKeep:
						keeps++
					case dirac.AkMulligan:
						mulls++
						minLP = min(minLP, sb.LogP[i])
					}
				}
				if b.Active[i] == 1 {
					for k := 0; k < int(b.NOpt[i]); k++ {
						sb.Logits[i*O+k] = 0
						if dirac.ActionKind(b.OptI[(i*O+k)*OptNI]) == dirac.AkKeep {
							sb.Logits[i*O+k] = 25
						}
					}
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
		return
	}
	k0, m0, _ := run(0)
	k1, m1, lp := run(1)
	t.Logf("explore 0: %d keeps, %d mulligans; explore 1: %d keeps, %d mulligans (min logp %.1f)", k0, m0, k1, m1, lp)
	if m0 != 0 || k0 < 25 {
		t.Fatalf("explore 0: %d keeps, %d mulligans", k0, m0)
	}
	if m1 < 20 || k1 < 20 || lp > -20 {
		t.Fatalf("explore 1: %d keeps, %d mulligans, min logp %v", k1, m1, lp)
	}
}

// TestOppPlayoutHorizon (exp 079): model 1's own horizon set to model 0's values plays the same games as no setting;
// a shorter one for model 1 stops more of its imagined games by the turn limit sooner (fewer model steps).
func TestOppPlayoutHorizon(t *testing.T) {
	base, _, _ := runPlayoutCfg(t, false, func(c *Config) { c.OppPlayout = 3 })
	same, _, _ := runPlayoutCfg(t, false, func(c *Config) { c.OppPlayout = 3; c.OppPlayoutTurns, c.OppPlayoutDepth = 2, 12 })
	if math.Abs(base.PoQSpread-same.PoQSpread) > 1e-9 {
		t.Fatalf("Q spread %v vs %v", base.PoQSpread, same.PoQSpread)
	}
	clearWall(&base)
	clearWall(&same)
	if base != same {
		t.Fatalf("model 1 horizon equal to model 0's changed the games:\n%+v\n%+v", base, same)
	}
	short, _, _ := runPlayoutCfg(t, false, func(c *Config) { c.OppPlayout = 3; c.OppPlayoutTurns, c.OppPlayoutDepth = 1, 12 })
	t.Logf("model 1 at 2 turns: %d steps over %d play-outs; at 1 turn: %d over %d", base.PoEvals, base.PoPlayouts,
		short.PoEvals, short.PoPlayouts)
	if float64(short.PoEvals)/float64(short.PoPlayouts) >= float64(base.PoEvals)/float64(base.PoPlayouts) {
		t.Fatalf("a 1-turn horizon for model 1 did not shorten the play-outs")
	}
}

// TestPlayoutShadow (exp 086): second opinions leave the games exactly as they were; a second opinion with the main
// settings and the same worlds agrees on every move with no regret; the others search (play-outs spent) and their
// positions pass the hidden-information check (runPlayoutEnv's leaf hook sees the shadow play-outs too).
func TestPlayoutShadow(t *testing.T) {
	a3, a4 := "../../organic/runs/069-speed/a3.orgw", "../../organic/runs/074-a4/A/final.orgw"
	for _, p := range []string{a3, a4} {
		if _, err := os.Stat(p); err != nil {
			t.Skip("exports not found: ", p)
		}
	}
	gemmPlain = true
	defer func() { gemmPlain = false }()
	play := func(sh []ShadowCfg) (Stats, string, int64) {
		var mu sync.Mutex
		var lines []string
		st, w, checked := runPlayoutEnv(t, false, func(c *Config) {
			c.GoNet = []string{a4}
			c.Shadow = sh
		}, func(e *Env) {
			e.pickHook = func(deal int, a dirac.Action, q []float64) {
				mu.Lock()
				defer mu.Unlock()
				line := fmt.Sprint(deal, a)
				for _, x := range q {
					line += fmt.Sprintf(" %x", math.Float64bits(x))
				}
				lines = append(lines, line)
			}
		})
		sort.Strings(lines)
		return st, fmt.Sprint(lines, w), checked
	}
	base, bp, bc := play(nil)
	shadows := []ShadowCfg{{}, {Salt: 7}, {Turns: 4, Depth: 24}, {Judge: a3}, {Player: a3}}
	st, sp, sc := play(shadows)
	if sp != bp {
		t.Fatal("second opinions changed the games")
	}
	cmp := func(s Stats) []any {
		return []any{s.Games, s.Decisions, s.Natural, s.PoDecisions, s.PoPlayouts, s.PoEvals, s.PoByKind,
			s.PoOverByKind, s.PoChosenN, s.Fallbacks}
	}
	// PoQSpread is a sum of fractions whose order depends on which slot got which deal, so its last bits can differ. The
	// Q values it sums are compared exactly above (sp and bp).
	if math.Abs(st.PoQSpread-base.PoQSpread) > 1e-9*math.Abs(base.PoQSpread) {
		t.Fatalf("second opinions changed the Q spread: %v vs %v", base.PoQSpread, st.PoQSpread)
	}
	if fmt.Sprint(cmp(st)) != fmt.Sprint(cmp(base)) {
		t.Fatalf("second opinions changed the main search's counters:\n%v\n%v", cmp(base), cmp(st))
	}
	if sc <= bc {
		t.Fatalf("hidden-information check saw %d positions with second opinions, %d without", sc, bc)
	}
	sum := func(a [4]int64) int64 { return a[0] + a[1] + a[2] + a[3] }
	for k := range shadows {
		if sum(st.ShDec[k]) != st.PoDecisions || st.ShPlayouts[k] == 0 || st.ShFail[k] != 0 {
			t.Fatalf("second opinion %d: %d decisions of %d, %d play-outs, %d failed", k, sum(st.ShDec[k]),
				st.PoDecisions, st.ShPlayouts[k], st.ShFail[k])
		}
		t.Logf("second opinion %+v: differs on %d of %d moves %v, mean regret %.4f over %d, %d play-outs", shadows[k],
			sum(st.ShDiff[k]), sum(st.ShDec[k]), st.ShDiff[k], st.ShRegret[k]/float64(max(st.ShRegretN[k], 1)),
			st.ShRegretN[k], st.ShPlayouts[k])
	}
	if sum(st.ShDiff[0]) != 0 || st.ShRegret[0] != 0 || st.ShRegretN[0] != st.PoDecisions || st.ShPlayouts[0] != st.PoPlayouts {
		t.Fatalf("the main settings as a second opinion disagreed: %v, regret %v over %d, play-outs %d vs %d",
			st.ShDiff[0], st.ShRegret[0], st.ShRegretN[0], st.ShPlayouts[0], st.PoPlayouts)
	}
	if sum(st.ShDiff[1])+sum(st.ShDiff[2])+sum(st.ShDiff[3])+sum(st.ShDiff[4]) == 0 {
		t.Fatal("no second opinion ever disagreed")
	}
}
