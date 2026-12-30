package dirac

import "testing"

// TestFaceOffersFromUntappedLands: the menu that lists every play counts what
// taps for a card's other face as it does for the card (CR 702.126a), and a
// granted retrace must cover the face (CR 601.3e). The small boards of
// mh3-faults ask the same with the mana floating.
func TestFaceOffersFromUntappedLands(t *testing.T) {
	archway := func(more ...string) []string {
		return append([]string{"Island", "Archway of Innovation"}, more...)
	}
	for _, b := range []struct {
		name               string
		board, hand, grave []string
		card               string
		activate           string // activated first
		want               bool
	}{
		{"improvise, prototyped", archway("Mountain", "Goldvein Pick", "Goldvein Pick"), []string{"Frogmyr Enforcer"}, nil, "Frogmyr Enforcer", "Archway of Innovation", true},
		{"no improvise, prototyped", []string{"Mountain", "Goldvein Pick", "Goldvein Pick"}, []string{"Frogmyr Enforcer"}, nil, "Frogmyr Enforcer", "", false},
		{"improvise pays no {R}", archway("Forest", "Goldvein Pick", "Goldvein Pick"), []string{"Frogmyr Enforcer"}, nil, "Frogmyr Enforcer", "Archway of Innovation", false},
		{"Six, prototyped", []string{"Six", "Mountain", "Mountain", "Mountain", "Mountain"}, []string{"Forest"}, []string{"Frogmyr Enforcer"}, "Frogmyr Enforcer", "", true},
		{"Six, an Adventure", []string{"Six", "Plains", "Swamp"}, []string{"Forest"}, []string{"Ondu Knotmaster"}, "Ondu Knotmaster", "", false},
		{"an Adventure from the hand", []string{"Six", "Plains", "Swamp"}, []string{"Ondu Knotmaster"}, nil, "Ondu Knotmaster", "", true},
		{"emerged, prototyped", []string{"Herigast, Erupting Nullkite", "Six", "Mountain", "Island"}, []string{"Frogmyr Enforcer"}, nil, "Frogmyr Enforcer", "", true},
		{"emerged, prototyped, no {R}", []string{"Herigast, Erupting Nullkite", "Six", "Forest", "Island"}, []string{"Frogmyr Enforcer"}, nil, "Frogmyr Enforcer", "", false},
		{"no emerge, too little mana to prototype", []string{"Six", "Mountain", "Island"}, []string{"Frogmyr Enforcer"}, nil, "Frogmyr Enforcer", "", false},
	} {
		t.Run(b.name, func(t *testing.T) {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, b.board, b.hand, b.grave)
			s := sc.s
			var d Decision
			play := func(card CardID, want func(Action) bool) (Action, bool) {
				for _, a := range d.Options[:d.N] {
					if a.Kind() != AkPass && s.objs[Obj(a.Source())].card == card && want(a) {
						return a, true
					}
				}
				return 0, false
			}
			s.StepInto(&d)
			if b.activate != "" {
				a, ok := play(id[b.activate], func(a Action) bool { return a.Kind() == AkActivate })
				if !ok {
					t.Fatalf("%s can't be activated: %v", b.activate, d.Options[:d.N])
				}
				s.Apply(a)
				s.StepInto(&d)
				for n := 0; s.sp > 0 || d.Kind != DkPriority || d.Player != 0; n++ {
					if n == 40 {
						t.Fatal("the ability did not resolve")
					}
					next := d.Options[0]
					for _, a := range d.Options[:d.N] {
						if a.Kind() == AkPass {
							next = a
						}
					}
					s.Apply(next)
					s.StepInto(&d)
				}
			}
			if _, ok := play(id[b.card], func(a Action) bool { return a.Kind() == AkCast && a.Mode()&castFace != 0 || emergeFaceAct(a) }); ok != b.want {
				t.Errorf("offered: %v, want %v", ok, b.want)
			}
		})
	}
}
