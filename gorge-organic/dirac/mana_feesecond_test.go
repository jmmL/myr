package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestFeePlanSecondAbilities: a payment asked for while something resolves may use any mana ability (CR 605.3a). Fanatic of Rhonas
// has "{T}: Add {G}" and, with a creature of power 4 or greater, "{T}: Add {G}{G}{G}{G}"; Solar Transformer has "{T}: Add {C}" and
// "{T}, Pay {E}: Add one mana of any color". A fee only the second one pays is paid, in the configurations bots and people play.
func TestFeePlanSecondAbilities(t *testing.T) {
	for _, tc := range []struct {
		board  []string
		energy uint8
		fee    kop.ManaCost
		paid   bool
		left   uint8 // the energy after it
	}{
		{[]string{"Fanatic of Rhonas", "Serra Angel"}, 0, cost(0, kop.G, kop.G, kop.G, kop.G), true, 0},
		{[]string{"Fanatic of Rhonas", "Serra Angel", "Forest"}, 0, cost(4, kop.G), true, 0},
		{[]string{"Fanatic of Rhonas", "Llanowar Elves"}, 0, cost(4), false, 0}, // no power 4
		{[]string{"Solar Transformer", "Island"}, 2, cost(1, kop.R), true, 1},
		{[]string{"Island", "Solar Transformer"}, 2, cost(1, kop.R), true, 1},
		{[]string{"Island", "Solar Transformer"}, 2, cost(2), true, 2}, // its {C} does
		{[]string{"Island", "Solar Transformer"}, 0, cost(1, kop.R), false, 0},
		{[]string{"Solar Transformer", "Solar Transformer", "Island"}, 2, cost(1, kop.B, kop.R), true, 0},
		{[]string{"Solar Transformer", "Solar Transformer", "Island"}, 1, cost(1, kop.B, kop.R), false, 1},
	} {
		for name, cfg := range map[string]Config{"play": PlayConfig(), "every play": PlayAllConfig()} {
			sc, _ := offerScen(t, cfg, tc.board, nil, nil)
			s := sc.s
			s.g.energy[0] = tc.energy
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			offered := s.feePayable(sc.k, 0, &tc.fee, true)
			_, short := s.payWindow(sc.k, 0, &tc.fee, true)
			if offered != tc.paid || short == tc.paid || s.g.energy[0] != tc.left {
				t.Errorf("%s: %v with %d energy, fee %+v: offered %v, paid %v, %d energy left; want %v, %v, %d",
					name, tc.board, tc.energy, tc.fee, offered, !short, s.g.energy[0], tc.paid, tc.paid, tc.left)
			}
		}
	}
	// the walk of the sources in order, as the lockstep plays it, misses both
	sc, _ := offerScen(t, LockstepConfig(SurfaceFull), []string{"Fanatic of Rhonas", "Serra Angel"}, nil, nil)
	for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
		sc.s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	fee := cost(4)
	if _, short := sc.s.payWindow(sc.k, 0, &fee, true); !short {
		t.Error("the walk pays {4} from Fanatic's second ability: the case no longer needs the plan")
	}
}
