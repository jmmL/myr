package organic

import (
	"fmt"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/lab"
)

// combatLeaves walks every way to finish the declaration pending at s (every option, or only the canonical ones),
// counting each finished declaration by its set of picks. budget caps the nodes walked. A canonical menu is never empty;
// the result counts the canonical menus met after a pick with Done withheld, which must be the full list.
func combatLeaves(t *testing.T, s *dirac.State, pool *dirac.ForkPool, canon bool, path []dirac.Action,
	out map[string]int, budget *int) (withheld int) {
	t.Helper()
	var d dirac.Decision
	s.StepInto(&d)
	kind, player, turn := d.Kind, d.Player, s.Turn()
	idx := make([]int, 0, d.N)
	if canon {
		idx = canonAllowed(s, &d, idx)
		if len(idx) == 0 {
			t.Fatalf("turn %d kind %d: empty canonical menu after %v; full menu %v", turn, kind, path, d.Options[:d.N])
		}
		if len(path) > 0 && !hasDone(&d) {
			withheld++
			if len(idx) != int(d.N) {
				t.Fatalf("turn %d kind %d: Done withheld after %v, but only options %v of %v offered", turn, kind, path,
					idx, d.Options[:d.N])
			}
		}
	} else {
		for k := 0; k < int(d.N); k++ {
			idx = append(idx, k)
		}
	}
	leaf := func(p []dirac.Action) {
		keys := make([]string, 0, len(p))
		for _, a := range p {
			keys = append(keys, fmt.Sprintf("%d:%d:%d", a.Kind(), a.Source(), a.Target()))
		}
		slices.Sort(keys)
		out[strings.Join(keys, ",")]++
	}
	for _, k := range idx {
		if *budget--; *budget <= 0 {
			return withheld
		}
		a := d.Options[k]
		var w dirac.State
		w.UseForkPool(pool)
		w.CopyFrom(s)
		w.Apply(a)
		if a.Kind() == dirac.AkDone {
			leaf(path)
			continue
		}
		p := append(slices.Clone(path), a)
		var d2 dirac.Decision
		w.StepInto(&d2)
		if d2.Kind == kind && d2.Player == player && w.Turn() == turn {
			withheld += combatLeaves(t, &w, pool, canon, p, out, budget)
		} else {
			leaf(p)
		}
	}
	return withheld
}

func hasDone(d *dirac.Decision) bool {
	return slices.ContainsFunc(d.Options[:d.N], func(a dirac.Action) bool { return a.Kind() == dirac.AkDone })
}

// TestCanonicalCombatReachability (exp 267): at every attackers or blockers declaration met in random games, walking
// the canonical menus reaches exactly the declarations the full menus reach (every legal attack subset or block
// assignment), each exactly once unless Done was withheld on the way (up to the engine quirk noted at the end). (A
// declaration already under way in another order, as in a fork from a source game that declared freely, is finished canonically from wherever it stands: picks below its largest are no longer offered.)
var dbg267 = false

func TestCanonicalCombatReachability(t *testing.T) {
	decks := sampleDecks(t, 4)
	if more, _ := filepath.Glob("../../draft-zero/data/gorge/decks/*.json"); len(more) >= 40 {
		decks = more[:40]
	}
	e, _ := newTestEnv(t, Config{Decks: decks, Batch: 1, Opp: OppSelf})
	pool := dirac.NewForkPool()
	rng := uint64(26701)
	next := func(n int) int { rng = splitmix(rng); return int(rng % uint64(n)) }
	var positions, multi, maxLeaves, skipped, lossy int
	kinds := map[dirac.DecisionKind]int{}
	for g := 0; g < 60 && positions < 400; g++ {
		m, err := e.getMatchup([2]int{g % len(decks), (g*7 + 3) % len(decks)})
		if err != nil {
			continue
		}
		var s dirac.State
		s.UseForkPool(pool)
		var dk [dirac.MaxSeats][]dirac.CardID
		dk[0], dk[1] = m.ids[0], m.ids[1]
		s.InitN(m.tbl, dk, 2, uint64(26700+g), e.dcfg)
		var d dirac.Decision
		for step := 0; step < 3000; step++ {
			s.StepInto(&d)
			if d.Kind == dirac.DkNone || s.Over() {
				break
			}
			if _, _, under := s.LastDeclaredPick(); canonCombatKind(&d) && d.N >= 2 && !under {
				picks := 0
				for _, a := range d.Options[:d.N] {
					if a.Kind() == dirac.AkAttack || a.Kind() == dirac.AkBlock {
						picks++
					}
				}
				if picks >= 2 && picks <= 6 && dbg267 {
					for _, a := range d.Options[:d.N] {
						var w dirac.State
						w.UseForkPool(pool)
						w.CopyFrom(&s)
						w.Apply(a)
						var d2 dirac.Decision
						w.StepInto(&d2)
						src, tgt, ok := w.LastDeclaredPick()
						t.Logf("g%d t%d after %d:%d: kind %d player %d->%d turn %d opts %v last %d %d %v", g, s.Turn(), a.Kind(), a.Source(), d2.Kind, d.Player, d2.Player, w.Turn(), d2.Options[:d2.N], src, tgt, ok)
					}
				}
				if picks >= 2 && picks <= 6 {
					full, can := map[string]int{}, map[string]int{}
					b1, b2 := 400000, 400000
					combatLeaves(t, &s, pool, false, nil, full, &b1)
					withheld := combatLeaves(t, &s, pool, true, nil, can, &b2)
					if b1 <= 0 || b2 <= 0 {
						skipped++
					} else {
						positions++
						kinds[d.Kind]++
						if len(full) > 2 {
							multi++
						}
						maxLeaves = max(maxLeaves, len(full))
						lost := 0
						for k := range full {
							switch n := can[k]; {
							case n == 0:
								lost++
							case n > 1 && withheld == 0:
								t.Fatalf("game %d turn %d kind %d: declaration %q reached %d times canonically", g,
									s.Turn(), d.Kind, k, can[k])
							}
						}
						for k := range can {
							if full[k] == 0 {
								t.Fatalf("canonical menus reach %q, which full menus do not", k)
							}
						}
						if lost > 0 {
							lossy++
							var names []string
							for _, a := range d.Options[:d.N] {
								if a.Kind() == dirac.AkAttack || a.Kind() == dirac.AkBlock {
									names = append(names, m.tbl.CardName(kop.CardID(s.ObjCard(dirac.Obj(a.Source())))))
								}
							}
							t.Logf("game %d turn %d kind %d: %d of %d declarations unreachable in one order; options %v %v",
								g, s.Turn(), d.Kind, lost, len(full), d.Options[:d.N], names)
						}
					}
				}
			}
			// random play that builds boards and fights: mostly not passing, attacking and blocking often
			k := next(int(d.N))
			if d.Kind == dirac.DkPriority && d.N > 1 && next(10) < 8 {
				k = next(int(d.N) - 1)
			}
			s.Apply(d.Options[k])
		}
	}
	if positions < 40 || multi < 10 {
		t.Fatalf("too few combat positions checked: %d (%d with more than two declarations)", positions, multi)
	}
	// 21 Dec: 2 of 402 declarations lose one outcome, both Bigfin Bouncer + Flamewake Phoenix ("attacks each combat
	// if able"): the engine closes the declaration after the Bouncer is declared without offering the Phoenix, so
	// {Bouncer, Phoenix} is reachable only Phoenix first (and {Bouncer} alone, which breaks the Phoenix's requirement,
	// is reachable at all): an engine quirk with order-dependent offers, not the filter. Tolerated up to 1%.
	if lossy*100 > positions {
		t.Fatalf("%d of %d declarations lose outcomes in one order", lossy, positions)
	}
	t.Logf("%d declarations checked (%v by kind), %d with > 2 outcomes, most %d outcomes; %d over budget", positions,
		kinds, multi, maxLeaves, skipped)
}

// TestCanonCombatDoneWithheld (exp 267): the engine withholds Done while a declaration is illegal as it stands (one
// blocker on a menace attacker; Flamewake Phoenix, which attacks each combat if able, still at home). When the picks
// that would complete it all lie below the largest one, the canonical menu came out empty and policyIndex panicked (3 of
// 384 games of job 267-raw). Random games of a red and a black deck with such cards meet such declarations; walking the
// canonical menus from each must find no empty menu and reach every declaration the full menus reach.
func TestCanonCombatDoneWithheld(t *testing.T) {
	red, err := lab.ParseList("must attack", "16 Mountain\n8 Flamewake Phoenix\n8 Fanatical Firebrand\n8 Courageous Goblin")
	if err != nil {
		t.Fatal(err)
	}
	black, err := lab.ParseList("menace", "16 Swamp\n12 Crypt Feaster\n6 Infestation Sage\n6 Diregraf Ghoul")
	if err != nil {
		t.Fatal(err)
	}
	set, err := cardset.ByName("fdn")
	if err != nil {
		t.Fatal(err)
	}
	tbl, a, b, err := set.Matchup(red.Cards, black.Cards)
	if err != nil {
		t.Fatal(err)
	}
	dirac.Register(tbl)
	pool := dirac.NewForkPool()
	rng := uint64(26703)
	next := func(n int) int { rng = splitmix(rng); return int(rng % uint64(n)) }
	met := map[dirac.DecisionKind]int{}
	for g := 0; g < 40 && (met[dirac.DkAttackers] < 5 || met[dirac.DkBlockers] < 5); g++ {
		var s dirac.State
		s.UseForkPool(pool)
		s.InitN(tbl, [dirac.MaxSeats][]dirac.CardID{a, b}, 2, uint64(26703+g), dirac.PlayConfig())
		var d dirac.Decision
		for step := 0; step < 3000; step++ {
			s.StepInto(&d)
			if d.Kind == dirac.DkNone || s.Over() {
				break
			}
			if _, _, under := s.LastDeclaredPick(); canonCombatKind(&d) && !under && d.N >= 3 && d.N <= 10 {
				full, can := map[string]int{}, map[string]int{}
				b1, b2 := 100000, 100000
				var w dirac.State
				w.UseForkPool(pool)
				w.CopyFrom(&s)
				w.SetNoElide(true) // a forced last pick is asked, so it counts in the finished declaration
				combatLeaves(t, &w, pool, false, nil, full, &b1)
				if withheld := combatLeaves(t, &w, pool, true, nil, can, &b2); withheld > 0 && b1 > 0 && b2 > 0 {
					met[d.Kind]++
					for k := range full {
						if can[k] == 0 {
							t.Fatalf("game %d turn %d kind %d: declaration %q is unreachable canonically", g, s.Turn(), d.Kind, k)
						}
					}
				}
			}
			k := next(int(d.N))
			if d.Kind == dirac.DkPriority && d.N > 1 && next(10) < 8 {
				k = next(int(d.N) - 1)
			}
			s.Apply(d.Options[k])
		}
	}
	if met[dirac.DkAttackers] < 5 || met[dirac.DkBlockers] < 5 {
		t.Fatalf("too few declarations with Done withheld: %v by kind", met)
	}
	t.Logf("declarations with Done withheld on the way, by kind: %v", met)
}

// TestCanonCombatOff (exp 267): canon_combat off is bit-identical (the menus are the full option lists), and a model
// with it on still plays its games to the end.
func TestCanonCombatOff(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(4, 26702)
	plain, _ := runLook(t, deals, 4, 0, nil)
	off, _ := runLook(t, deals, 4, 0, func(c *Config) { c.CanonCombat = []bool{false, false} })
	if fmt.Sprint(plain) != fmt.Sprint(off) {
		t.Fatal("canon_combat off changed the games")
	}
	on, _ := runLook(t, deals, 4, 0, func(c *Config) { c.CanonCombat = []bool{true, false} })
	if len(on) != len(deals) {
		t.Fatal("deals did not end with canon_combat on")
	}
	t.Logf("plain %v\non %v", plain, on)
}
