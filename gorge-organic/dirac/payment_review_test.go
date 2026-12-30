package dirac

import (
	"slices"
	"testing"
)

// TestReviewBoards: on both play menus the named card's play is listed, no answer
// takes it back or leaves its player below 0 life, and one way reaches want: the
// last value of X on offer (-1: none asked), the life left and the permanents
// used. Boards the second review of the payment fixes found wrong.
func TestReviewBoards(t *testing.T) {
	const kr, six, her, path = "K'rrik, Son of Yawgmoth", "Six", "Herigast, Erupting Nullkite", "Path of Annihilation"
	forest := []string{"Forest"}
	for _, tc := range []struct {
		name        string
		board       []string
		hand, grave []string
		card        string
		is          func(a Action) bool
		life        int
		maxX        int
		ends        []int // the life totals the play may leave
		sacs        int   // the sacrifices on offer, if any
	}{
		// CR 119.4, 601.2g-h: Coliseum's damage comes before the 4 life for {B}{B}
		{name: "X beside pips paid with life", board: []string{kr, "Cephalid Coliseum"}, hand: []string{"Exsanguinate"}, card: "Exsanguinate", life: 4, maxX: 0, ends: []int{0}},
		// Forest and the Spawn make {2}, so 2 life pays {B}: Barbarian Ring stays untapped
		{name: "a painful land that isn't needed", board: []string{kr, "Barbarian Ring", "Forest", offerSpawn}, hand: []string{"Toxic Deluge"}, card: "Toxic Deluge", life: 2, maxX: 0, ends: []int{0}},
		{name: "an X the damage leaves no life for", board: []string{kr, "Serra Angel", "Swamp", "Swamp", "Barbarian Ring"}, hand: []string{"Exsanguinate"}, card: "Exsanguinate", life: 2, maxX: 1, ends: []int{0, 1, 2}},
		{name: "emerge beside a painful land", board: []string{kr, "Serra Angel", offerTreasure, "Barbarian Ring", "Worn Powerstone"}, hand: []string{"Crabomination"}, card: "Crabomination", life: 2, maxX: -1, ends: []int{0}},
		{name: "evoke with retrace pays {2}{U}", board: []string{six, offerSpawn, path, "Swamp", "Swamp", "Swamp", "Swamp", "Swamp"}, hand: forest, grave: []string{"Nulldrifter"}, card: "Nulldrifter",
			is: func(a Action) bool { return a.Target() == castEvokeTgt }, life: 20, maxX: -1, ends: []int{20}},
		{name: "evoke through a permission", board: []string{"Muldrotha, the Gravetide", offerSpawn, path, "Worn Powerstone", "Swamp", "Plains", "Forest"}, grave: []string{"Nulldrifter"}, card: "Nulldrifter",
			is: func(a Action) bool { return a.Target() == castEvokeTgt }, life: 3, maxX: -1, ends: []int{3}},
		{name: "kicked with retrace", board: []string{six, "Mountain", "Mountain", "Mountain", "Worn Powerstone"}, hand: forest, grave: []string{"Voidpouncer"}, card: "Voidpouncer",
			is: func(a Action) bool { return a.Mode()&1 != 0 }, life: 20, maxX: -1, ends: []int{20}},
		{name: "every creature emerge can take", board: []string{six, her, "Barbarian Ring", "Worn Powerstone", "Worn Powerstone", path}, hand: forest, grave: []string{"Nulldrifter"}, card: "Nulldrifter",
			is: func(a Action) bool { return a.Kind() == AkMayFlash }, life: 4, maxX: -1, ends: []int{4}, sacs: 2},
		// An Eldrazi Spawn taps for any colour beside Path, and is then sacrificed for {C}: two mana
		{name: "X from one Spawn beside Path", board: []string{her, path, offerSpawn}, hand: []string{"Nyxborn Hydra"}, card: "Nyxborn Hydra", life: 20, maxX: 2, ends: []int{20}},
		{name: "X from two Spawns beside Path", board: []string{offerSpawn, path, offerSpawn}, hand: []string{"Nyxborn Hydra"}, card: "Nyxborn Hydra", life: 20, maxX: 3, ends: []int{20}},
		{name: "X from Path and Tower", board: []string{"Phyrexian Tower", path, offerSpawn, "Forest"}, hand: []string{"Exsanguinate"}, card: "Exsanguinate", life: 20, maxX: 2, ends: []int{20}},
		{name: "X from a creature tapped, then sacrificed to Tower", board: []string{"Phyrexian Tower", "Island", "Llanowar Elves"}, hand: []string{"Exsanguinate"}, card: "Exsanguinate", life: 20, maxX: 2, ends: []int{20}},
	} {
		for menu, cfg := range map[string]Config{"narrow": PlayConfig(), "wide": PlayAllConfig()} {
			t.Run(tc.name+"/"+menu, func(t *testing.T) {
				cfg.NoElide = true
				sc, id := offerScen(t, cfg, tc.board, tc.hand, tc.grave)
				s := sc.s
				s.pl[0].life = int16(tc.life)
				for m := s.ctrlM[0]; m.any(); m = m.rest() {
					s.perms[m.first()].flags &^= pfTapped | pfSick
				}
				var d Decision
				a, ok := offeredAction(s, &d, func(a Action) bool {
					return s.objs[Obj(a.Source())].card == id[tc.card] && (tc.is == nil || tc.is(a))
				})
				if !ok {
					t.Fatal("not offered")
				}
				maxX, sacs, done := -1, 0, 0
				var walk func(w *State, a Action)
				walk = func(w *State, a Action) {
					undos := w.undos
					w.Apply(a)
					var d Decision
					w.StepInto(&d)
					switch {
					case w.undos != undos || w.g.stalled != 0:
						t.Error("the play was taken back")
					case d.Kind == DkPriority || d.Kind == DkNone || d.Player != 0:
						done++
						if !slices.Contains(tc.ends, int(w.pl[0].life)) {
							t.Errorf("%d life left, want one of %v", w.pl[0].life, tc.ends)
						}
					default:
						if d.Sub == ChX {
							maxX = int(d.Options[d.N-1].Mode())
						}
						if d.Sub == ChCostSacrifice {
							sacs = int(d.N)
						}
						for _, b := range d.Options[:d.N] {
							var c State
							c.CopyFrom(w)
							walk(&c, b)
						}
					}
				}
				var w State
				w.CopyFrom(s)
				walk(&w, a)
				if done == 0 || maxX != tc.maxX || tc.sacs != 0 && sacs != tc.sacs {
					t.Errorf("%d ways to finish, the largest X %d (want %d), %d sacrifices to choose from (want %d)", done, maxX, tc.maxX, sacs, tc.sacs)
				}
			})
		}
	}
}
