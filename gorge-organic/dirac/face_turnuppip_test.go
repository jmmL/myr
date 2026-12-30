package dirac

import "testing"

// TestManifestedTurnUpBesideKrrikOffered: the menu a bot plays from lists the
// turn-up of a manifested Vampire Nighthawk ({1}{B}{B}) from untapped lands
// where K'rrik's life covers the {B} the lands do not, and no announced payment
// is taken back or paid short (CR 107.4f, 116.2b, 119.4, 701.40b).
func TestManifestedTurnUpBesideKrrikOffered(t *testing.T) {
	const krrik, card = "K'rrik, Son of Yawgmoth", "Vampire Nighthawk"
	for _, b := range []struct {
		name  string
		lands []string
		krrik bool
		life  int16
		want  bool
		paid  map[[2]int]bool // {life lost, lands tapped} of a payment
	}{
		{"one Forest and 4 life", []string{"Forest"}, true, 20, true, map[[2]int]bool{{4, 1}: true}},
		{"3 life is not 4", []string{"Forest"}, true, 3, false, nil},
		{"no land for the generic", nil, true, 20, false, nil},
		{"a Swamp pays one {B}", []string{"Forest", "Swamp"}, true, 20, true, map[[2]int]bool{{4, 1}: true, {2, 2}: true}},
		{"all in mana", []string{"Forest", "Swamp", "Swamp"}, true, 20, true, map[[2]int]bool{{4, 1}: true, {2, 2}: true, {0, 3}: true}},
		{"no K'rrik", []string{"Forest"}, false, 20, false, nil},
	} {
		t.Run(b.name, func(t *testing.T) {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			board := append([]string{"Guardian of the Forgotten"}, b.lands...) // (it manifests)
			if b.krrik {
				board = append(board, krrik)
			}
			sc, _ := offerScen(t, cfg, board, []string{card}, nil)
			s := sc.s
			s.pl[0].life = b.life
			o := s.pl[0].hand[0]
			s.detach(o)
			sl := s.enterFaceDown(sc.k, o, 0, 1)
			s.markFaceDown(sl, false)
			var d Decision
			s.StepInto(&d)
			offered := false
			got := map[[2]int]bool{}
			for _, a := range d.Options[:d.N] {
				if a.Kind() != AkTurnFaceUp {
					continue
				}
				offered = true
				r, w, f := coverRNG(5), new(State), Decision{}
				for range 60 {
					w.CopyFrom(s)
					w.Apply(a)
					for range 8 {
						if w.StepInto(&f); f.Sub != ChGenPip || f.Kind != DkChoose {
							break
						}
						w.Apply(f.Options[r.n(int(f.N))])
					}
					if w.faceDown(w.k(), sl) {
						t.Fatal("an offered turn-up left the card face down")
					}
					tapped := 0
					for m := w.occ; m.any(); m = m.rest() {
						if w.perms[m.first()].flags&pfTapped != 0 {
							tapped++
						}
					}
					got[[2]int{int(b.life - w.pl[0].life), tapped}] = true
				}
			}
			if offered != b.want {
				t.Fatalf("offered %v, want %v", offered, b.want)
			}
			if len(got) != len(b.paid) {
				t.Errorf("payments {life, lands} %v, want %v", got, b.paid)
			}
			for g := range got {
				if !b.paid[g] {
					t.Errorf("paid %v, want one of %v", g, b.paid)
				}
			}
		})
	}
}
