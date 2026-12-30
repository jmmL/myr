package dirac

import "testing"

// TestMadnessBesideAnEnergySource: madness is offered only when its cost can be
// paid (CR 702.35a, 601.2h). Emrakul, the World Anew's six {C} can't be made from
// Islands, Mountains and one Solar Transformer, whatever energy its "{T}, Pay {E}: Add
// one mana of any color" has; six Transformers make them. (Rosheen, Roaring
// Prophet in the deck brings the reveal-for-mana source without which the open
// bound isn't asked.)
func TestMadnessBesideAnEnergySource(t *testing.T) {
	grave := []string{"Rosheen, Roaring Prophet"}
	basics := []string{"Mountain", "Mountain", "Mountain", "Island", "Island", "Island", "Island"}
	for _, tc := range []struct {
		name, card string
		board      []string
		energy     uint8
		want       bool
	}{
		{"six {C} from one Transformer", "Emrakul, the World Anew", append([]string{"Solar Transformer"}, basics...), 5, false},
		{"six Transformers", "Emrakul, the World Anew", []string{"Solar Transformer", "Solar Transformer", "Solar Transformer", "Solar Transformer", "Solar Transformer", "Solar Transformer"}, 0, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, tc.board, []string{tc.card}, grave)
			s := sc.s
			if sc.k.gen == nil || !sc.k.gen.anyCondSplit {
				t.Fatal("precondition: no deferred source in the table")
			}
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped // (the Transformer enters tapped)
			}
			s.g.energy[0] = tc.energy
			o := NoObj
			for i := range s.objs {
				if s.objs[i].card == id[tc.card] {
					o = Obj(i)
				}
			}
			s.discardObj(sc.k, o)
			var d Decision
			for s.StepInto(&d); d.Kind == DkPriority; s.StepInto(&d) {
				for _, a := range d.Options[:d.N] {
					if a.Kind() == AkPass {
						s.Apply(a)
						break
					}
				}
			}
			if got := d.N == 2; got != tc.want {
				t.Fatalf("cast offered = %v, want %v", got, tc.want)
			}
		})
	}
}
