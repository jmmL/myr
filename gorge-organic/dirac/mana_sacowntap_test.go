package dirac

import "testing"

// TestSacrificedCreatureTapsForWhatTheCostOwes: before Phyrexian Tower takes a creature, that creature taps for any mana the whole
// cost needs, its kicker included, not only for the first guess (CR 605.3a, 601.2f-h).
func TestSacrificedCreatureTapsForWhatTheCostOwes(t *testing.T) {
	c1 := PlayAllConfig()
	c1.KeepHand = 3
	menus := []Config{PlayConfig(), PlayAllConfig(), c1}
	for _, c := range []struct {
		name, card string
		mode       uint8
		board      []string
		want       bool
		other      bool // another creature can be sacrificed instead: the first guess is enough
	}{
		// kicked Voidpouncer costs {3}{R}{C}: the Dryad makes {R}, the Tower {B}{B}
		{"Dryad makes the {R}", "Voidpouncer", 1, []string{"Snow-Covered Wastes", "Phyrexian Tower", "Plains", "Nightshade Dryad"}, true, false},
		{"a dies trigger beside it", "Voidpouncer", 1, []string{"Snow-Covered Wastes", "Phyrexian Tower", "Plains", "Nightshade Dryad", "Vengeful Bloodwitch"}, true, true},
		{"no source of {C} left", "Voidpouncer", 1, []string{"Swamp", "Phyrexian Tower", "Plains", "Nightshade Dryad"}, false, false},
		{"one mana short", "Voidpouncer", 1, []string{"Snow-Covered Wastes", "Phyrexian Tower", "Nightshade Dryad"}, false, false},
	} {
		for i, cfg := range menus {
			for _, mutated := range []bool{false, true} {
				if notSolver(cfg, mutated) {
					continue
				}
				DebugOneSacTap, DebugNoSacSelf = mutated, mutated // (paying the rest first finds the Dryad's mana too)
				sc, _, o := aeScen(t, cfg, c.board, "hand", c.card)
				act := MakeAction(AkCast, TCode(o), 0, c.mode)
				var d Decision
				sc.s.StepInto(&d)
				got := coverOpts(&d)[act]
				DebugOneSacTap, DebugNoSacSelf = false, false
				if want := c.want && (!mutated || c.other); got != want {
					t.Errorf("%s (menu %d, one guess %v): offered %v, want %v", c.name, i, mutated, got, want)
				}
				if !got || mutated {
					continue
				}
				var row coverRow
				r := coverRNG(7)
				coverFinish(sc.s, new(State), 0, act, &r, &row, "")
				if row.reversed+row.stalled != 0 {
					t.Errorf("%s (menu %d): never completed %s%s", c.name, i, row.exRv, row.exSt)
				}
			}
		}
	}
}
