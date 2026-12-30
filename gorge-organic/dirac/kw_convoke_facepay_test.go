package dirac

import "testing"

// TestAdventureUnderImproviseFromADualLand: an Adventure whose card has improvise
// (Archway of Innovation) is on the bots' menu while its two colours are there. Throw a
// Line costs {W}{B}, and only the dual land makes the {B}, so the Plains pay the {W}.
func TestAdventureUnderImproviseFromADualLand(t *testing.T) {
	const archway, knot = "Archway of Innovation", "Ondu Knotmaster"
	for _, tc := range []struct {
		name  string
		lands []string
		want  bool
	}{
		{"dual first", []string{"Scoured Barrens", "Plains", "Plains"}, true},
		{"dual last", []string{"Plains", "Plains", "Scoured Barrens"}, true},
		{"no black", []string{"Plains", "Plains"}, false},
		{"dual alone", []string{"Scoured Barrens"}, false},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, append([]string{archway, "Island", "Savannah Lions"}, tc.lands...), []string{knot}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatalf("%s: precondition: Archway of Innovation was not activated (%v)", tc.name, ok)
		}
		var d Decision
		s.StepInto(&d)
		got := hasOption(&d, MakeAction(AkCast, TCode(s.pl[0].hand[0]), 1, castFace))
		if got != tc.want {
			t.Errorf("%s: Throw a Line offered %v, want %v", tc.name, got, tc.want)
		}
	}
}
