package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// largestX is the largest {X} asked for when card is cast, or its ability activated when it is the first of board; -1: not offered.
func largestX(t *testing.T, cfg Config, life int16, card string, board ...string) int {
	t.Helper()
	cfg.NoElide = true
	kind, hand := AkCast, []string{card}
	if board[0] == card {
		kind, hand = AkActivate, nil
	}
	sc, id := offerScen(t, cfg, board, hand, nil)
	s := sc.s
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	s.pl[0].life = life
	var d Decision
	s.StepInto(&d)
	most := -1
	for _, a := range d.Options[:d.N] {
		if a.Kind() != kind || s.objs[Obj(a.Source())].card != id[card] {
			continue
		}
		w := new(State)
		w.CopyFrom(s)
		w.Apply(a)
		var q Decision
		for range 20 {
			if w.StepInto(&q); q.Kind != DkChoose && q.Kind != DkTarget && q.Kind != DkModes {
				break
			}
			if q.Kind == DkChoose && q.Sub == ChX {
				for _, x := range q.Options[:q.N] {
					most = max(most, int(x.Mode()))
				}
				break
			}
			w.Apply(q.Options[0])
		}
	}
	return most
}

// TestSolverPaysTheLargestX: amounts that only a source with a choice of its own reaches.
func TestSolverPaysTheLargestX(t *testing.T) {
	if !DebugSolver {
		t.Skip("DIRAC_SOLVER=1")
	}
	five := []string{"Plains", "Island", "Swamp", "Mountain", "Forest"}
	for _, tc := range []struct {
		card  string
		life  int16
		board []string
		x     int
	}{
		{"Exsanguinate", 20, append([]string{"Phyrexian Tower", "Bloom Tender"}, five...), 6}, // the Tender taps, then goes to the Tower
		{"Stargaze", 20, append([]string{"Phyrexian Tower", "Bloom Tender"}, five...), 6},
		{"Fiend Artisan", 20, []string{"Fiend Artisan", "Snow-Covered Wastes", "Mountain", "Plains", "Swamp", "Forest", "c_0_1_eldrazi_spawn_sac", "c_a_treasure_sac"}, 5},
		{"Wildwood Scourge", 20, append([]string{"Bloom Tender", "Path of Annihilation", "c_0_1_eldrazi_spawn_sac"}, five...), 7},
		{"Nyxborn Hydra", 20, append([]string{"Bloom Tender", "Path of Annihilation", "c_0_1_eldrazi_spawn_sac"}, five...), 7},
	} {
		if got := largestX(t, PlayAllConfig(), tc.life, tc.card, tc.board...); got != tc.x {
			t.Errorf("%s at %d life beside %v: X up to %d, want %d", tc.card, tc.life, tc.board, got, tc.x)
		}
	}
}

// TestSolverPaysForFreeCasts: what a cast without its mana cost still owes, in the middle of a resolution.
func TestSolverPaysForFreeCasts(t *testing.T) {
	if !DebugSolver {
		t.Skip("DIRAC_SOLVER=1")
	}
	for _, tc := range []struct {
		card  string
		board []string
	}{
		{"Lethal Throwdown", []string{"Charitable Levy", "Phyrexian Tower", "Savannah Lions", "Six"}},
		{"Eaten Alive", []string{"Charitable Levy", "Phyrexian Tower", "Savannah Lions", "Six"}},
		{"Eviscerator's Insight", []string{"Charitable Levy", "Phyrexian Tower", "Savannah Lions", "Six"}},
		{"Sazacap's Brew", []string{"Charitable Levy", "Phyrexian Tower", "Savannah Lions"}},
		{"Feed the Cycle", []string{"Charitable Levy", "Phyrexian Tower", "Bloom Tender"}},
		{"Feed the Cycle", []string{"Swamp", "Mudflat Village", "Savannah Lions"}},
	} {
		if asked, cast, zone := cascadeUnderLevyHand(t, PlayAllConfig(), tc.card, []string{"Meltdown"}, func(*State) {}, tc.board...); cast != 60 {
			t.Errorf("%s beside %v: cast %d of 60 times (target asked %d), last left in %v", tc.card, tc.board, cast, asked, zone)
		}
	}
}

// TestSolverKicksAFreeCast: Burst Lightning off a cascade, its kicker {4} paid by Bloom Tender and three Mountains (the Levy adds {1}).
func TestSolverKicksAFreeCast(t *testing.T) {
	if !DebugSolver {
		t.Skip("DIRAC_SOLVER=1")
	}
	kicked := 0
	_, cast, _ := cascadeUnderLevyEach(t, PlayAllConfig(), "Burst Lightning", func(w *State) {
		for _, e := range w.stack[:w.sp] { // (the Levy's trigger is on top)
			if e.kind == seSpell && e.flags&sfKicked != 0 {
				kicked++
			}
		}
	}, "Bloom Tender", "Felidar Savior", "Mountain", "Mountain", "Mountain")
	if cast != 60 || kicked == 0 || kicked == cast {
		t.Errorf("cast %d of 60 times, %d of them kicked: want some with and some without", cast, kicked)
	}
}

// TestSolverKeepsTheLastLife: at 1 life Bloom Tender pays for Meltdown and the lands that hurt stay untapped.
func TestSolverKeepsTheLastLife(t *testing.T) {
	if !DebugSolver {
		t.Skip("DIRAC_SOLVER=1")
	}
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, _ := offerScen(t, cfg, []string{"Bloom Tender", "Plains", "Island", "Swamp", "Mountain", "Forest", "Cephalid Coliseum", "Barbarian Ring"}, []string{"Meltdown"}, nil)
	s := sc.s
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	s.pl[0].life = 1
	var d Decision
	s.StepInto(&d)
	most := -1
	for i := 0; i < 20; i++ {
		b := d.Options[0]
		if d.Kind == DkPriority {
			if i > 0 {
				break
			}
			for _, a := range d.Options[:d.N] {
				if a.Kind() == AkCast {
					b = a
				}
			}
		} else if d.Kind == DkChoose && d.Sub == ChX {
			b = d.Options[d.N-1]
			most = int(b.Mode())
		}
		s.Apply(b)
		s.StepInto(&d)
	}
	if most != 5 || s.pl[0].life != 1 || s.sp != 1 {
		t.Errorf("X = %d, life %d, %d on the stack: want X = 5 at 1 life, on the stack", most, s.pl[0].life, s.sp)
	}
}

// Clement gives creatures "{T}: Add {G} or {U}. Spend this mana only to cast a creature spell": such mana can't pay
// the {1} of Hidden Grotto's ability, whether it is made for it or floats already.
func TestSolverLimitedManaPaysNoFee(t *testing.T) {
	if !DebugSolver {
		t.Skip("the solver's boards")
	}
	for _, float := range []bool{false, true} {
		sc, id := offerScen(t, PlayAllConfig(), []string{"Clement, the Worrywort", "Hidden Grotto"}, []string{"Savannah Lions"}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if float {
			k, sl := s.k(), s.slotOfCard(id["Clement, the Worrywort"])
			s.perms[sl].flags |= pfTapped
			done := false
			s.grantedAbilities(k, sl, func(c CardID, ab uint8) {
				if a := &k.t.Cards[c].Abilities[ab]; a.Kind == kop.AbMana && !done {
					done = s.floatRestrOnly(k, 0, sl, a, 1, 1)
				}
			})
			if !done {
				t.Fatal("no mana floats")
			}
		}
		var d Decision
		s.StepInto(&d)
		for _, a := range d.Options[:d.N] {
			if a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id["Savannah Lions"] {
				t.Errorf("floating %v: Savannah Lions is offered", float)
			}
		}
	}
}

// Expel the Unworthy, kicked under Charitable Levy: {4}{W}{W}, paid by two Plains and all four Eldrazi Spawn, though one of them is
// the only kind of target there is (CR 601.2c before 601.2g).
func TestSolverPaysWithTheTarget(t *testing.T) {
	if !DebugSolver {
		t.Skip("the solver's boards")
	}
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, []string{"Charitable Levy", "Plains", "Plains", offerSpawn, offerSpawn, offerSpawn, offerSpawn}, []string{"Expel the Unworthy"}, nil)
	s := sc.s
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	var d Decision
	s.StepInto(&d)
	for _, a := range d.Options[:d.N] {
		if a.Kind() != AkCast || s.objs[Obj(a.Source())].card != id["Expel the Unworthy"] || a.Mode() != 1 {
			continue
		}
		s.Apply(a)
		for s.StepInto(&d); d.Kind != DkPriority; s.StepInto(&d) {
			s.Apply(d.Options[0])
		}
		if s.sp == 0 || s.undos != 0 {
			t.Fatalf("the cast is not completed: stack %d, taken back %d", s.sp, s.undos)
		}
		return
	}
	t.Fatal("the kicked cast is not offered")
}
