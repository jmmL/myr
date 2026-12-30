package organic

import (
	"fmt"
	"math"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestLook247OffUnchanged (exp 247): LookExt off for the looking model (or a rule that never extends) leaves a8-style
// searched games exactly as without the switches; on, the extended look runs (combat and stack completions, replies,
// greedy moves), changes the games and every deal ends.
func TestLook247OffUnchanged(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(4, 24700)
	a8 := func(c *Config) { c.PlayoutLookTau, c.PlayoutLookK = []float64{0.03, 0.03}, 1 }
	plain, _ := runLook(t, deals, 2, 4, a8)
	off, st0 := runLook(t, deals, 2, 4, func(c *Config) {
		a8(c)
		c.LookExt = []bool{false, false}
		c.LookExtReply = 3
	})
	never, st1 := runLook(t, deals, 2, 4, func(c *Config) {
		a8(c)
		c.LookExt = []bool{true, true}
		c.LookExtRule = map[string]float64{"*": 0}
	})
	if fmt.Sprint(plain) != fmt.Sprint(off) || fmt.Sprint(plain) != fmt.Sprint(never) {
		t.Fatalf("an inactive extended look changed the games:\n%v\n%v\n%v", plain, off, never)
	}
	if n := st0.Ext247Combat + st0.Ext247Stack + st0.Ext247Reply + st1.Ext247Combat + st1.Ext247Stack +
		st1.Ext247Reply; n != 0 {
		t.Fatalf("%d extended copies with the extension inactive", n)
	}
	on, st := runLook(t, deals, 2, 4, func(c *Config) {
		a8(c)
		c.LookExt = []bool{true, true}
	})
	if fmt.Sprint(plain) == fmt.Sprint(on) {
		t.Log("note: the extended look played every game's result exactly as a8 (possible on 4 deals)")
	}
	if st.Ext247Combat == 0 || st.Ext247Reply == 0 || st.Ext247Greedy == 0 {
		t.Fatalf("extended look did not run: combat %d stack %d reply %d greedy %d", st.Ext247Combat, st.Ext247Stack,
			st.Ext247Reply, st.Ext247Greedy)
	}
	t.Logf("extended: combat %d, stack %d, reply %d, greedy moves %d, capped %d; look evals %d (a8 %d); %.1f vs %.1f ms per "+
		"searched move", st.Ext247Combat, st.Ext247Stack, st.Ext247Reply, st.Ext247Greedy, st.Ext247Capped, st.LookEvals,
		st0.LookEvals, float64(st.PoNanos)/float64(max(st.PoDecisions, 1))/1e6,
		float64(st0.PoNanos)/float64(max(st0.PoDecisions, 1))/1e6)
	// raw look with the extension (247-raw's player)
	_, sr := runLook(t, deals, 4, 0, func(c *Config) {
		c.LookTau, c.LookK = []float64{0.03, 0}, 2
		c.LookExt = []bool{true, false}
	})
	if sr.Ext247Combat+sr.Ext247Stack+sr.Ext247Reply == 0 {
		t.Fatal("raw extended look did not run")
	}
}

// TestLook247HiddenSwap (exp 247): extended look values depend only on what the deciding seat can see. At real
// decisions, re-dealing the opponent's hidden cards or reshuffling the decider's own library leaves every option's
// extended value exactly as it was (greedy completions and replies run on the re-dealt worlds only).
func TestLook247HiddenSwap(t *testing.T) {
	look202Skip(t)
	const minSwaps = 30
	net, err := LoadGoNet(look202Net)
	if err != nil {
		t.Fatal(err)
	}
	decks := sampleDecks(t, 8)
	e, b := newTestEnv(t, Config{Decks: decks, Batch: 8, Seed: 24720, Workers: 1, Opp: OppSelf,
		OppBelief: 400, OppBeliefPool: look202Pool})
	choices := make([]int32, 8)
	pool := dirac.NewForkPool()
	var world dirac.State
	world.UseForkPool(pool)
	ls := e.newLookScratch(0)
	swaps := [2]int{}
	kinds := map[dirac.DecisionKind]int{}
	var st Stats
	for step := 0; step < 4000 && (swaps[0] < minSwaps || swaps[1] < minSwaps); step++ {
		for i, sl := range e.slots {
			choices[i] = 0
			if b.Active[i] == 0 || b.NOpt[i] == 0 {
				continue
			}
			choices[i] = int32(splitmix(uint64(step*8+i)) % uint64(b.NOpt[i]))
			if sl.d.Kind == dirac.DkChoose || lookSkip(&sl.d) || step%3 != 0 && sl.d.Kind == dirac.DkPriority {
				continue
			}
			e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{})
			var acts []dirac.Action
			for j := 0; j < int(b.NOpt[i]); j++ {
				acts = append(acts, sl.d.Options[sl.optMap[j]])
			}
			seed := uint64(step*131 + i)
			ls.setExt(true, sl.d.Kind)
			want := slices.Clone(e.lookValues(ls, sl, i, &sl.s, &sl.d, acts, net, 2, seed, &st))
			seat := sl.d.Player
			for kind := range swaps {
				rng := dirac.NewRand(uint64(step*8+i+1), uint64(kind+1))
				world.CopyFrom(&sl.s)
				var before, after [256]dirac.CardID
				if kind == 0 {
					n := world.HiddenCards(1-seat, before[:])
					if n < 2 {
						continue
					}
					cards := before
					world.DealHidden(1-seat, &rng, cards[:n])
					world.HiddenCards(1-seat, after[:])
				} else {
					world.HiddenCards(seat, before[:])
					world.RedealOwnLibrary(seat, &rng)
					world.HiddenCards(seat, after[:])
				}
				if before == after {
					continue
				}
				var d dirac.Decision
				world.StepInto(&d)
				if d.Player != seat || d.Kind != sl.d.Kind || d.Sub != sl.d.Sub ||
					!slices.Equal(d.Options[:d.N], sl.d.Options[:sl.d.N]) {
					continue
				}
				ls.setExt(true, d.Kind)
				got := e.lookValues(ls, sl, i, &world, &d, acts, net, 2, seed, &st)
				for j := range want {
					if math.Abs(got[j]-want[j]) > 1e-6 {
						t.Fatalf("hidden swap (%s) changed option %d's extended look value %v -> %v (step %d slot %d "+
							"kind %d)", [2]string{"opponent's hidden cards", "own library order"}[kind], j, want[j], got[j],
							step, i, sl.d.Kind)
					}
				}
				swaps[kind]++
				kinds[sl.d.Kind]++
			}
			e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{}) // restore the row Step reads
		}
		if err := e.Step(choices); err != nil {
			t.Fatal(err)
		}
	}
	ls.setExt(false, 0)
	t.Logf("opponent hidden-card swaps: %d, own library reshuffles: %d, by kind %v; combat %d stack %d reply %d greedy %d",
		swaps[0], swaps[1], kinds, st.Ext247Combat, st.Ext247Stack, st.Ext247Reply, st.Ext247Greedy)
	if swaps[0] < minSwaps || swaps[1] < minSwaps || st.Ext247Combat == 0 || st.Ext247Reply == 0 {
		t.Fatal("insufficient coverage")
	}
}

// TestLook247Config (exp 247): an unknown decision kind in look_ext_rule is refused.
func TestLook247Config(t *testing.T) {
	look202Skip(t)
	_, err := New(Config{Decks: sampleDecks(t, 2), Batch: 2, LookExtRule: map[string]float64{"combat": 0.5}})
	if err == nil {
		t.Fatal("look_ext_rule with an unknown kind was accepted")
	}
}
