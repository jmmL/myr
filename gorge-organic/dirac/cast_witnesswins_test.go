package dirac

import "testing"

// Annoyed Altisaur needs the {C} of two summoning-sick Eldrazi Spawns beside
// mana that only Path of Annihilation gives. Their deaths trigger Marionette
// Apprentice; that this finishes an opponent at 2 life doesn't make the cast
// unpayable (CR 601.2g, 603.3b).
func TestCastPaidByWinningSacrifices(t *testing.T) {
	for _, life := range []int16{2, 3} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig(), LockstepConfig(SurfaceFull)} {
			sc, id := offerScen(t, cfg, []string{"Swamp", "Swamp", "Nightshade Dryad", "Propagator Drone", "Marionette Apprentice",
				"Twisted Riddlekeeper", "Path of Annihilation", offerSpawn, offerSpawn}, []string{"Annoyed Altisaur"}, nil)
			s := sc.s
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				if s.cardAt(m.first()) == id[offerSpawn] {
					s.perms[m.first()].flags |= pfSick
				}
			}
			s.pl[1].life = life
			if _, ok := playAt(s, id["Annoyed Altisaur"], AkCast); !ok {
				t.Errorf("opponent at %d life (offerAll %v, fees %v): the cast isn't offered", life, cfg.OfferAll, cfg.PlanFees)
			}
		}
	}
}
