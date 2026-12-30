package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestOfferReplicateSpellThroughEnergyMana: Reiterating Bolt ({1}{R}, Replicate {E}{E}{E}) with Solar Transformer's
// "{T}, Pay {E}: Add one mana of any color" the only red source. The Bolt is cast for one {E} (CR 601.2g: mana abilities
// are activated while casting; replicate is optional, CR 702.56a), so PlayAllConfig offers it from untapped permanents
// and the cast completes. With no energy it isn't offered.
func TestOfferReplicateSpellThroughEnergyMana(t *testing.T) {
	const bolt, tr = "Reiterating Bolt", "Solar Transformer"
	for _, b := range [][]string{
		{"Forest", tr, "Nethergoyf"},
		{"Forest", "Forest", "Forest", tr, "Nethergoyf"},
	} {
		for energy := uint8(0); energy <= 3; energy++ {
			sc, id := sacScen(t, b, []string{bolt})
			s := sc.s
			s.g.energy[0] = energy
			var d Decision
			a, ok := offeredAction(s, &d, func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[bolt]
			})
			if ok != (energy > 0) {
				t.Fatalf("%v, %d energy: offered = %v", b, energy, ok)
			}
			if !ok {
				continue
			}
			o := Obj(a.Source())
			undos := s.undos
			s.Apply(a)
			for i := 0; i < 20; i++ {
				s.StepInto(&d)
				if d.Kind == DkPriority {
					break
				}
				s.Apply(d.Options[0]) // the target; no replicate payment
			}
			if s.undos != undos || s.objs[o].zone != kop.ZoneStack || s.g.energy[0] != energy-1 {
				t.Fatalf("%v, %d energy: undone %v, zone %v, %d energy left", b, energy, s.undos != undos, s.objs[o].zone, s.g.energy[0])
			}
		}
	}
}
