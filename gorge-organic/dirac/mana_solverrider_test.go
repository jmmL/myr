package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// castThe is the cast of o the menu lists.
func castThe(s *State, o Obj) (Action, bool) {
	var d Decision
	s.StepInto(&d)
	for _, a := range d.Options[:d.N] {
		if a.Kind() == AkCast && Obj(a.Source()) == o {
			return a, true
		}
	}
	return soloFirst(s, &d, func(a Action) bool { return a.Kind() == AkCast && Obj(a.Source()) == o }, 3)
}

// TestSolverPaysUnderRiders: a cast from exile that is offered is made, whichever creatures convoke for it. Colourless mana pays a
// coloured pip where mana may be spent as though it were of any color (CR 609.4b), and a creature is not tapped for a spell with
// {X} that nothing can then pay for.
func TestSolverPaysUnderRiders(t *testing.T) {
	defer func(was bool) { DebugSolver = was }(DebugSolver)
	DebugSolver = true
	const thrasher, turtle, wastes, command = "Party Thrasher", "Aegis Turtle", "Snow-Covered Wastes", "Kozilek's Command"
	for _, tc := range []struct {
		card  string
		rider uint8
		board []string
		want  bool
	}{
		{"Overrun", kop.MayPlayIgnoreColor, []string{wastes, wastes, wastes, wastes, wastes}, true},
		{"Overrun", kop.MayPlayIgnoreColor, []string{thrasher, wastes, wastes, wastes, wastes}, true},
		{"Overrun", kop.MayPlayAnyType, []string{thrasher, turtle, "Savannah Lions", wastes, wastes}, false}, // two of the three can convoke
		{"Overrun", kop.MayPlayAnyType, []string{thrasher, "Llanowar Elves", "Savannah Lions", wastes, wastes}, true},
		{command, kop.MayPlayAnyType, []string{thrasher, turtle, "Llanowar Elves", "Mountain"}, true},
		{command, 0, []string{thrasher, offerSpawn, wastes}, true},
		// Party Thrasher gives the spell convoke, so it can't go to the Tower when another creature is tapped for the spell
		{"Grim Tutor", kop.MayPlayAnyType, []string{thrasher, "Phyrexian Tower", "Savannah Lions", "Goldvein Pick"}, true},
		{"Grim Tutor", kop.MayPlayAnyType, []string{thrasher, "Phyrexian Tower", wastes}, true}, // without convoke it can
		{"Grim Tutor", kop.MayPlayAnyType, []string{thrasher, "Phyrexian Tower"}, false},
	} {
		s, o, _ := exiledScen(t, tc.card, 0, tc.rider, tc.board)
		readySources(s)
		s.BotMenu()
		a, ok := castThe(s, o)
		if ok != tc.want {
			t.Errorf("%s, rider %d, %v: offered %v, want %v", tc.card, tc.rider, tc.board, ok, tc.want)
		}
		back := 0
		for i := range uint64(200) {
			if r := coverRNG(i + 1); ok && !stDone(s, a, r.n) {
				back++
			}
		}
		if back != 0 {
			t.Errorf("%s, rider %d, %v: taken back in %d of 200 tries", tc.card, tc.rider, tc.board, back)
		}
	}
}

// TestAnyColorRiderSpendsItsTaps: a cast whose mana may be spent as though it were of any color leaves nothing floating of what it
// tapped (CR 601.2g-h), and pays a {C} pip with colourless mana alone (CR 609.4b names colours).
func TestAnyColorRiderSpendsItsTaps(t *testing.T) {
	defer func(was bool) { DebugSolver = was }(DebugSolver)
	DebugSolver = true
	const wastes, mountain = "Snow-Covered Wastes", "Mountain"
	for _, tc := range []struct {
		card        string
		board       []string
		white, none uint8 // floating before the cast
		left        [kop.NumManaKinds]uint8
	}{
		{"Overrun", []string{mountain, mountain, mountain, mountain, mountain}, 0, 0, [kop.NumManaKinds]uint8{}},
		{"Overrun", []string{wastes, wastes, wastes, wastes, wastes}, 0, 0, [kop.NumManaKinds]uint8{}},
		{"Echoes of Eternity", []string{wastes, wastes, wastes, mountain, mountain, mountain}, 0, 0, [kop.NumManaKinds]uint8{}},
		{"Suppression Ray", []string{mountain, mountain, mountain, wastes, wastes}, 0, 0, [kop.NumManaKinds]uint8{}},
		{"Kozilek's Command", nil, 2, 2, [kop.NumManaKinds]uint8{kop.W: 2}}, // {X}{C}{C}, X = 0
	} {
		s, o, _ := exiledScen(t, tc.card, 0, kop.MayPlayIgnoreColor, tc.board)
		readySources(s)
		s.pl[0].pool[kop.W], s.pl[0].pool[kop.C] = tc.white, tc.none
		s.BotMenu()
		a, ok := castThe(s, o)
		if !ok {
			t.Errorf("%s, %v: not offered", tc.card, tc.board)
			continue
		}
		for i := range uint64(20) {
			r := coverRNG(i + 1)
			w := stEnd(s, a, r.n)
			if w.undos != s.undos || w.sp <= s.sp {
				t.Errorf("%s, %v: taken back", tc.card, tc.board)
				break
			}
			if x := w.stack[w.sp-1].x; x == 0 && w.pl[0].pool != tc.left {
				t.Errorf("%s, %v: %v left floating, want %v", tc.card, tc.board, w.pl[0].pool, tc.left)
				break
			}
		}
	}
}

// TestRiderPaysOnce: after the solver's payment nothing more is tapped or sacrificed for the spell. Dismember for {1} less owes at
// most two mana, so at most one of the Tower's {B}{B} is left.
func TestRiderPaysOnce(t *testing.T) {
	defer func(was bool) { DebugSolver = was }(DebugSolver)
	DebugSolver = true
	for _, rider := range []uint8{kop.MayPlayIgnoreColor, kop.MayPlayAnyType} {
		s, o, _ := exiledScen(t, "Dismember", 0, rider, []string{"Phyrexian Tower", "Archmage of Runes", offerTreasure, offerTreasure, "Snow-Covered Wastes", "Plains"})
		readySources(s)
		s.BotMenu()
		a, ok := castThe(s, o)
		for i := range uint64(200) {
			r := coverRNG(i + 1)
			w := s
			if ok {
				w = stEnd(s, a, r.n)
			}
			left := uint8(0)
			for _, n := range w.pl[0].pool {
				left += uint8(n)
			}
			if w.undos != s.undos || w.sp <= s.sp || left > 1 {
				t.Errorf("rider %d: cast %v, %v left floating", rider, w.sp > s.sp, w.pl[0].pool)
				break
			}
		}
	}
}

// TestDiscardCostPaysOnce: a card discarded for the cost doesn't make the sources pay again for what creatures convoked.
func TestDiscardCostPaysOnce(t *testing.T) {
	defer func(was bool) { DebugSolver = was }(DebugSolver)
	DebugSolver = true
	for _, rider := range []uint8{0, kop.MayPlayAnyType} {
		s, o, _ := exiledScen(t, "Thrill of Possibility", 0, rider, []string{"Party Thrasher", "Savannah Lions", offerTreasure, offerTreasure})
		readySources(s)
		s.BotMenu()
		a, ok := castThe(s, o)
		for i := range uint64(200) {
			r := coverRNG(i + 1)
			w := s
			if ok {
				w = stEnd(s, a, r.n)
			}
			if w.undos != s.undos || w.sp <= s.sp || w.pl[0].pool != [kop.NumManaKinds]uint8{} {
				t.Errorf("rider %d: cast %v, %v left floating", rider, w.sp > s.sp, w.pl[0].pool)
				break
			}
		}
	}
}

// TestConvokeGiverStaysBesideImprovise: Archway of Innovation gives the spell improvise and Party Thrasher convoke. While Savannah
// Lions, no artifact, is tapped for the spell, the Thrasher can't go to Phyrexian Tower (CR 601.2h, 702.51a); while only an
// artifact is, it can.
func TestConvokeGiverStaysBesideImprovise(t *testing.T) {
	defer func(was bool) { DebugSolver = was }(DebugSolver)
	DebugSolver = true
	const thrasher = "Party Thrasher"
	for _, tc := range []struct {
		other string
		want  bool
	}{{"Savannah Lions", false}, {"Goldvein Pick", true}} {
		s, o, id := exiledScen(t, "Grim Tutor", 0, 0, []string{"Archway of Innovation", "Island", thrasher, "Phyrexian Tower", tc.other})
		readySources(s)
		s.BotMenu()
		if a, ok := playAt(s, id["Archway of Innovation"], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatal("the Archway's ability was not activated")
		}
		var giver Obj
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if s.cardAt(m.first()) == id[thrasher] {
				s.perms[m.first()].flags |= pfTapped
				giver = s.perms[m.first()].obj
			}
		}
		s.BotMenu()
		a, ok := castThe(s, o)
		gone := false
		for i := range uint64(100) {
			if r := coverRNG(i + 1); ok {
				w := stEnd(s, a, r.n)
				gone = gone || w.objs[giver].zone != kop.ZoneBattlefield
				if w.undos != s.undos {
					t.Errorf("%s: taken back", tc.other)
					break
				}
			}
		}
		if ok != tc.want || gone != tc.want {
			t.Errorf("%s: cast %v, the Thrasher sacrificed %v, want both %v", tc.other, ok, gone, tc.want)
		}
	}
}
