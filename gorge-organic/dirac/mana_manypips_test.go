package dirac

import (
	"testing"
)

// TestManyPipsPaidByAnyColourSources: Hugs, Koma, and Phlage's escape are cast from
// sources that each make {C} or any colour (CR 601.2g, 605.3a): the payment search
// used to spend its nodes on the first sources' other colours (manyPips), so all
// three were missing. An unpayable board stays off the menu, and an offered cast
// completes.
func TestManyPipsPaidByAnyColourSources(t *testing.T) {
	const (
		hugs   = "Hugs, Grisly Guardian"
		koma   = "Koma, World-Eater"
		phlage = "Phlage, Titan of Fire's Fury"
		solar  = "Solar Transformer"
		path   = "Path of Annihilation"
	)
	eldrazi := []string{"Glaring Fleshraker", "Breaker of Creation", "Drownyard Lurker"}
	for _, tc := range []struct {
		name   string
		card   string
		board  []string
		energy uint8
		want   bool
	}{
		{"Hugs, four Transformers", hugs, []string{solar, solar, solar, solar}, 4, true},
		{"Hugs, one energy short", hugs, []string{solar, solar, solar, solar}, 3, false},
		{"Hugs, one Transformer to spare", hugs, append([]string{solar, solar, path}, eldrazi...), 1, true},
		{"Koma, seven Transformers", koma, []string{solar, solar, solar, solar, solar, solar, solar}, 4, true},
		{"Koma, one energy short", koma, []string{solar, solar, solar, solar, solar, solar, solar}, 3, false},
		{"Koma, Eldrazi and Swamps", koma, append([]string{solar, path, "Swamp", "Swamp", "Swamp"}, eldrazi...), 1, true},
		{"Phlage, four Transformers", phlage, []string{solar, solar, solar, solar}, 4, true},
		{"Phlage, one energy short", phlage, []string{solar, solar, solar, solar}, 3, false},
		{"Breya, a filter", "Breya, Etherium Shaper", []string{"Three Tree Mascot", solar, solar, "Island", "Forest"}, 2, true},
		{"Phlage, a filter", phlage, []string{"Island", "Swamp", "Paradise Druid", solar, solar, solar, "Three Tree Mascot"}, 4, true},
		{"Phlage, a Transformer and Eldrazi", phlage, append([]string{solar, path}, eldrazi...), 1, true},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			hand, grave := []string{tc.card}, []string(nil)
			if tc.card == phlage {
				hand, grave = nil, []string{phlage, "Forest", "Forest", "Forest", "Forest", "Forest"}
			}
			sc, id := offerScen(t, cfg, tc.board, hand, grave)
			s := sc.s
			s.g.energy[0] = tc.energy
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			a, got := playAt(s, id[tc.card], AkCast)
			if got != tc.want {
				t.Errorf("%s (offerAll %d): offered %v, want %v", tc.name, cfg.OfferAll, got, tc.want)
			}
			if got && !finishPlay(s, a) {
				t.Errorf("%s (offerAll %d): the cast was taken back", tc.name, cfg.OfferAll)
			}
		}
	}
}

// TestSharedEnergyPaysOnce: two Solar Transformers share the player's energy
// (CR 118.3), so one energy makes one coloured mana, also beside a source that
// brings in the step-by-step search (Arena of Glory, Bloom Tender), which used to
// take each Transformer's "Pay {E}" without looking at what was left.
func TestSharedEnergyPaysOnce(t *testing.T) {
	const solar = "Solar Transformer"
	for _, tc := range []struct {
		card   string
		board  []string
		energy uint8
		want   bool
	}{
		{"Serra Angel", []string{"Arena of Glory", "Swamp", "Swamp", solar, solar}, 1, false},
		{"Serra Angel", []string{"Arena of Glory", "Swamp", "Swamp", solar, solar}, 2, true},
		{"Ashling, Flame Dancer", []string{"Bloom Tender", solar, solar, solar}, 1, false},
		{"Ashling, Flame Dancer", []string{"Bloom Tender", solar, solar, solar}, 2, true},
		{"Hugs, Grisly Guardian", []string{"Arena of Glory", "Forest", solar, solar}, 1, false},
		{"Hugs, Grisly Guardian", []string{"Arena of Glory", "Forest", solar, solar}, 2, true},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			sc, id := offerScen(t, cfg, tc.board, []string{tc.card}, nil)
			s := sc.s
			s.g.energy[0] = tc.energy
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			a, got := playAt(s, id[tc.card], AkCast)
			if got != tc.want {
				t.Errorf("%s from %v with %d energy (offerAll %d): offered %v, want %v", tc.card, tc.board, tc.energy, cfg.OfferAll, got, tc.want)
			}
			if got && !finishPlay(s, a) {
				t.Errorf("%s from %v (offerAll %d): the cast was taken back", tc.card, tc.board, cfg.OfferAll)
			}
		}
	}
}
