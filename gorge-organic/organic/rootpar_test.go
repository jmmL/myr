package organic

import (
	"os"
	"sync/atomic"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// rootParHook, when set, runs at runRootPar's n-th position, on the goroutine of the tree that reached it. extra: the
// row is one of a decision's parallel trees', which have goroutines of their own (a slot's own row does not).
var rootParHook func(n int64, extra bool)

// runRootPar plays deals with both seats searching (model 0 and model 1 at sims each), model 0 with rootPar trees
// per decision (0: the serial bridge) and model 1 with one tree, answering every row with logits and a value hashed from the row's encoded input.
// It drives the env with the caller's exit rule (organic/rollout.py: a step with no active row and no game end means
// the deals are over) and returns the stats, the deals' end codes, the number of caller steps and the number of
// positions checked for hidden information.
func runRootPar(t *testing.T, rootPar, sims int) (Stats, map[int32]int32, int, int64) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	var deals []Deal
	for k := 0; k < 8; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 3) % 4, Seed: uint64(700 + k/2), Learner: k % 2})
	}
	const G = 4
	B := G * (1 + max(rootPar, 0))
	if rootPar <= 1 {
		B = G
	}
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 4), Batch: B, Opp: OppSelf, Deals: deals, Mulligans: 2,
		Search: true, Sims: sims, OppModelSims: sims, RootPar: rootPar, Greedy: true, OppBelief: 400,
		OppBeliefPool: pool})
	O := e.Config().Options
	sb := &SearchBuffers{Model: make([]int32, B), Logits: make([]float32, B*O), Value: make([]float32, B)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	var checked atomic.Int64
	e.leafHook = func(i int, s *dirac.State, d *dirac.Decision) {
		if n := checked.Add(1); rootParHook != nil {
			rootParHook(n, i >= G)
		}
		checkHiddenAt(t, e, b, i, s, d)
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	ends := map[int32]int32{}
	steps := 0
	for ; steps < 5000000; steps++ {
		rows := false
		for i := range b.Active {
			if b.EndGame[i] >= 0 {
				if i >= G {
					t.Fatalf("game end reported on extra row %d", i)
				}
				ends[b.EndDeal[i]] = b.EndCode[i]
				rows = true
			}
			if b.Active[i] == 1 {
				rows = true
				h := e.rowHash(i)
				for k := 0; k < O; k++ {
					h = splitmix(h)
					sb.Logits[i*O+k] = float32(h%1000)/250 - 2
				}
				h = splitmix(h)
				sb.Value[i] = float32(h%1000)/1000 - 0.5
			}
		}
		if !rows {
			for k, sl := range e.slots {
				if !sl.done {
					t.Fatalf("root_par %d: a step returned no rows while slot %d is still playing", rootPar, k)
				}
			}
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	return e.Stats(), ends, steps, checked.Load()
}

// TestRootPar: root-parallel trees play whole games on both seats, each searched decision uses the whole simulation
// budget across its trees, every encoded position (real and imagined, every tree's row) shows only what the deciding
// player may see, and the caller steps needed fall well below the serial bridge's. Run with -race: the trees run on
// their own goroutines.
func TestRootPar(t *testing.T) {
	const sims = 32
	s1, e1, n1, _ := runRootPar(t, 0, sims)
	s4, e4, n4, c4 := runRootPar(t, 4, sims)
	t.Logf("serial:    %d caller steps, %+v", n1, s1)
	t.Logf("4 trees:   %d caller steps, %d positions checked, %+v", n4, c4, s4)
	for name, ends := range map[string]map[int32]int32{"serial": e1, "4 trees": e4} {
		if len(ends) != 8 {
			t.Fatalf("%s: %d of 8 deals ended", name, len(ends))
		}
		for d, c := range ends {
			if c != EndNatural {
				t.Fatalf("%s: deal %d ended with code %d", name, d, c)
			}
		}
	}
	if s4.Searched == 0 || s4.Sims < s4.Searched*sims*9/10 || s4.Fallbacks*20 > s4.Searches {
		t.Fatalf("4 trees: searches look wrong: %+v", s4)
	}
	if c4 == 0 {
		t.Fatal("no position checked for hidden information")
	}
	// per searched decision, the trees' asks share caller steps
	r1 := float64(n1) / float64(s1.Searched)
	r4 := float64(n4) / float64(s4.Searched)
	t.Logf("caller steps per searched decision: serial %.1f, 4 trees %.1f", r1, r4)
	if r4 > 0.6*r1 {
		t.Fatalf("4 trees take %.1f caller steps per searched decision, serial %.1f: no grouping", r4, r1)
	}
}
