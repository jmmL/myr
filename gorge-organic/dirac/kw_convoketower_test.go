package dirac

import "testing"

// TestConvokeKrrikKeepsTower: beside K'rrik, Son of Yawgmoth and Party
// Thrasher a cast that 2 life pays for keeps the payment without life, by
// Phyrexian Tower's {B}{B} (CR 107.4f, 605.3a). The bots' menu has the Tower's
// sacrifice as a play of its own then, a person's menu the choice in the cast.
func TestConvokeKrrikKeepsTower(t *testing.T) {
	const tower, krrik, elves = "Phyrexian Tower", "K'rrik, Son of Yawgmoth", "Llanowar Elves"
	board := []string{"Party Thrasher", krrik, tower, "Island", elves, elves}
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		cfg.NoElide = true
		s, id, _ := thrasherExile(t, cfg, board, "Glasswing Grace", 3)
		if a, ok := playAt(s, id[tower], AkActivate); ok {
			var d Decision
			s.Apply(a)
			s.StepInto(&d)
			for d.Kind == DkChoose {
				b := d.Options[0]
				for _, o := range d.Options[:d.N] {
					if s.objs[Obj(o.Target())].card == id[elves] || s.objs[Obj(o.Source())].card == id[elves] {
						b = o
					}
				}
				s.Apply(b)
				s.StepInto(&d)
			}
		} else if cfg.OfferAll != 0 && !DebugSolver { // (the solver pays with the Tower inside the cast)
			t.Errorf("the bots' menu does not offer %s by itself", tower)
		}
		if got := leastLife(s, id["Glasswing Grace"]); got != 0 {
			t.Errorf("offerAll %d: Glasswing Grace takes at least %d life, want 0", cfg.OfferAll, got)
		}
	}
}
