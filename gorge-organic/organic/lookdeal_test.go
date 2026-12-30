package organic

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/search"
)

// varied plays games of eight slots with random moves and calls f at every real decision with two or more options
// until it returns false.
func varied(t *testing.T, cfg Config, f func(e *Env, step, i int, sl *slot) bool) {
	cfg.Decks, cfg.Batch, cfg.Workers, cfg.Opp, cfg.Mulligans = sampleDecks(t, 4), 8, 1, OppSelf, 2
	e, b := newTestEnv(t, cfg)
	choices := make([]int32, 8)
	for step := 0; step < 100000; step++ {
		for i, sl := range e.slots {
			choices[i] = 0
			if b.Active[i] == 0 || b.NOpt[i] == 0 {
				continue
			}
			choices[i] = int32(splitmix(uint64(step*8+i)) % uint64(b.NOpt[i]))
			if !f(e, step, i, sl) {
				return
			}
		}
		if err := e.Step(choices); err != nil {
			t.Fatal(err)
		}
	}
}

// TestLookDealsEachWorldOnce: the look-ahead deals a world once and starts every option from it. At varied positions
// each option's world, the move matched in it and the scores of the whole decision are those of the old way, which
// copied the game, dealt the same world and posed the decision again for every option. Checked for one call per
// position, batched calls, the extended look, and worlds that keep the cards the seat has seen.
func TestLookDealsEachWorldOnce(t *testing.T) {
	defer withImpl(t, GoNetCLoop)() // one kernel for every batch size
	look202Skip(t)
	net, err := LoadGoNet(look202Net)
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct {
		name string
		edit func(*Config)
	}{
		{"plain", func(c *Config) {}},
		{"batched", func(c *Config) { c.LookBatch = true }},
		{"extended", func(c *Config) {}},
		{"seen cards kept", func(c *Config) { c.LookDealSame, c.UnbiasedDeal, c.SeenWorlds = []bool{true}, true, true }},
	} {
		t.Run(c.name, func(t *testing.T) {
			cfg := Config{Seed: 20224, OppBelief: 400, OppBeliefPool: look202Pool}
			c.edit(&cfg)
			var ls, old *lookScratch
			var oldWorld dirac.State
			var pa, pb dirac.Projection
			const K = 2
			positions, options, missed := 0, 0, int64(0)
			kinds := map[dirac.DecisionKind]int{}
			varied(t, cfg, func(e *Env, step, i int, sl *slot) bool {
				if lookSkip(&sl.d) || step%7 != i%7 {
					return true
				}
				if ls == nil {
					ls, old = e.newLookScratch(0), e.newLookScratch(0)
					oldWorld.UseForkPool(dirac.NewForkPool())
				}
				e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{})
				acts := make([]dirac.Action, e.b.NOpt[i])
				for j := range acts {
					acts[j] = sl.d.Options[sl.optMap[j]]
				}
				seat, seed := sl.d.Player, uint64(step*131+i)

				ls.setExt(c.name == "extended", sl.d.Kind)
				old.setExt(c.name == "extended", sl.d.Kind)

				// the new way's scores and counters
				var st, ost Stats
				got := slices.Clone(e.lookValues(ls, sl, i, &sl.s, &sl.d, acts, net, K, seed, &st))

				// the old way, with one network call per position
				v, cnt := make([]float64, len(acts)), make([]int, len(acts))
				old.sub.m, old.sub.deal, old.sub.learner, old.sub.seatRep = sl.m, sl.deal, sl.learner, sl.seatRep
				old.sub.starter, old.sub.startPl, old.sub.worldRoot = sl.starter, sl.startPl, int8(seat)
				old.dealer.Belief = sl.m.belief
				ls.dealer.Belief = sl.m.belief
				for k := 0; k < K; k++ {
					wa, wb := search.RedealSeed(seed, k)
					ls.deal(&sl.s, seat, wa, wb)
					for j, a := range acts {
						w := &old.world
						w.CopyFrom(&sl.s)
						old.dealer.DealWorld(w, seat, wa, wb)
						w.StepInto(&old.d)
						oa, ook := matchMove(&sl.s, w, &old.d, a)
						na, nok := ls.option(&sl.s, a)
						w.Project(&pa)
						ls.world.Project(&pb)
						if oa != na || ook != nok || pa != pb {
							t.Fatalf("step %d slot %d world %d option %d: another world or move", step, i, k, j)
						}
						if !ook {
							ost.LookMiss++
							continue
						}
						w.Apply(oa)
						var x float64
						var none bool
						if old.extOn() {
							x, _, none = e.lookNextExt(old, i, seat, net, &ost)
						} else {
							x, _ = e.lookNext(old, i, seat, net, &ost)
						}
						if none {
							continue
						}
						v[j] += x
						cnt[j]++
						options++
					}
				}
				for j := range v {
					if cnt[j] == 0 {
						continue // scored as the mean of the others, by the same code
					}
					if d := got[j] - v[j]/float64(cnt[j]); d > 1e-9 || d < -1e-9 {
						t.Fatalf("step %d slot %d kind %d option %d: %v, the old way %v", step, i, sl.d.Kind, j, got[j], v[j]/float64(cnt[j]))
					}
				}
				if st.LookMiss != ost.LookMiss {
					t.Fatalf("step %d slot %d: %d options missed, the old way %d", step, i, st.LookMiss, ost.LookMiss)
				}
				missed += st.LookMiss
				kinds[sl.d.Kind]++
				positions++
				e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{}) // the row Step reads
				return positions < 400
			})
			t.Logf("%d positions (by decision kind %v), %d options scored alike, %d not legal in their world", positions, kinds, options, missed)
			if len(kinds) < 4 {
				t.Fatal("too few kinds of decision")
			}
		})
	}
}

// TestProjectReuse302: a projection written again and again by ProjectReuse, across slots and games of different
// sizes, always equals a fresh Project (from exp 302's patch, with games that start over and stacks).
func TestProjectReuse302(t *testing.T) {
	var reused, fresh dirac.Projection
	n, shrank, stacks := 0, 0, 0
	last := dirac.Obj(0)
	varied(t, Config{Seed: 30200}, func(e *Env, step, i int, sl *slot) bool {
		sl.s.Project(&fresh)
		sl.s.ProjectReuse(&reused)
		if reused != fresh {
			t.Fatalf("step %d slot %d: ProjectReuse differs from Project", step, i)
		}
		if fresh.NObj < last {
			shrank++
		}
		if fresh.NStack > 0 {
			stacks++
		}
		last = fresh.NObj
		n++
		return n < 20000
	})
	t.Logf("%d projections alike, %d after a larger one, %d with a stack", n, shrank, stacks)
	if shrank < 100 || stacks < 100 {
		t.Fatal("too little variety")
	}
}
