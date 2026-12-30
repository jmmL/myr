package dirac

import "testing"

// TestEmergeTotalCost (a tax or a kicker: engine/rules TestEmergeReductionPaysTax and
// oracle TestEmergeXLockstep): the sacrificed creature's mana value comes off the total
// cost of the spell: off an announced {X} too (CR 601.2f,
// 702.119a). X is asked with nothing tapped or sacrificed (CR 601.2b, 601.2g), and
// every answer can be paid.
func TestEmergeTotalCost(t *testing.T) {
	for _, tc := range []struct {
		name  string
		board []string
		card  string
		want  bool
		topX  int // -1: not asked
	}{
		{"X from lands", []string{ccHerigast, "Forest", "Forest", "Forest", "Forest", "Forest"}, "Wildwood Scourge", true, 13},
		{"X beside Path of Annihilation", []string{ccHerigast, ccPath, offerSpawn, offerSpawn, "Forest"}, "Wildwood Scourge", true, 14},
	} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, _, o := aeScen(t, cfg, tc.board, "hand", tc.card)
			s := sc.s
			var d Decision
			s.StepInto(&d)
			got := false
			for _, a := range d.Options[:d.N] {
				if a.Kind() != AkMayFlash || a.Source() != TCode(o) {
					continue
				}
				got = true
				xs, spent, bad := xAnswers(s, a, 1)
				if bad != "" {
					t.Errorf("%s (offerAll %v): %s", tc.name, cfg.OfferAll, bad)
				}
				top := -1
				if len(xs) != 0 {
					top = xs[len(xs)-1]
				}
				if top != tc.topX || spent != 0 {
					t.Errorf("%s (offerAll %v): the largest X is %d, want %d; %d sources spent before", tc.name, cfg.OfferAll, top, tc.topX, spent)
				}
			}
			if got != tc.want {
				t.Errorf("%s (offerAll %v): offered %v, want %v", tc.name, cfg.OfferAll, got, tc.want)
			}
		}
	}
}

// The kicker of a card Abstruse Appropriation exiled is paid like the rest of
// its cost: colourless mana is spent as any colour (CR 118.9d, 609.4b).
func TestAbstruseKicked(t *testing.T) {
	for card, n := range map[string]int{"Gnarlid Colony": 5, "Goblin Bushwhacker": 2, "Sun-Blessed Healer": 4, "Voidpouncer": 5, "Depth Defiler": 6} {
		for short := range 2 {
			for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
				cfg.NoElide = true
				board := []string{"Llanowar Elves"}
				for range n - short {
					board = append(board, ccWastes)
				}
				sc, o := ccExiled(t, cfg, board, card)
				for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
					if sl := m.first(); sc.s.isCreature(sc.s.k(), sl) {
						sc.s.perms[sl].flags |= pfTapped
					}
				}
				var d Decision
				sc.s.StepInto(&d)
				got := false
				for _, a := range d.Options[:d.N] {
					if a.Kind() == AkCast && a.Source() == TCode(o) && a.Mode()&1 != 0 {
						got = true
						if _, _, bad := xAnswers(sc.s, a, 1); bad != "" {
							t.Errorf("%s (offerAll %v): %s", card, cfg.OfferAll, bad)
						}
					}
				}
				if got != (short == 0) {
					t.Errorf("%s with %d Wastes (offerAll %v): kicked cast offered %v", card, n-short, cfg.OfferAll, got)
				}
			}
		}
	}
}
