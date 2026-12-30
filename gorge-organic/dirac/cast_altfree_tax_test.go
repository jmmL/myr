package dirac

import "testing"

// Flare of Cultivation cast by sacrificing a green creature still owes Charitable
// Levy's {1} (CR 118.9d, 601.2f), which untapped lands may pay (CR 601.2g), and
// so may the creature before it is sacrificed.
func TestFlareUnderLevy(t *testing.T) {
	const flare = "Flare of Cultivation"
	for _, tc := range []struct {
		board []string
		want  bool
	}{
		{[]string{"Charitable Levy", "Forest", "Annoyed Altisaur"}, true},
		{[]string{"Charitable Levy", "Nightshade Dryad"}, true},
		{[]string{"Charitable Levy", "Annoyed Altisaur"}, false},
		{[]string{"Annoyed Altisaur"}, true},
	} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, _, o := aeScen(t, cfg, tc.board, "hand", flare)
			var d Decision
			sc.s.StepInto(&d)
			got := false
			for _, a := range d.Options[:d.N] {
				if a.Kind() == AkCast && a.Source() == TCode(o) {
					got = true
					if _, _, bad := xAnswers(sc.s, a, 1); bad != "" {
						t.Errorf("%v (offerAll %v): %s", tc.board, cfg.OfferAll, bad)
					}
				}
			}
			if got != tc.want {
				t.Errorf("%v (offerAll %v): offered %v, want %v", tc.board, cfg.OfferAll, got, tc.want)
			}
		}
	}
}
