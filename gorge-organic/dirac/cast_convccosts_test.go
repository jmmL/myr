package dirac

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

const (
	ccWastes   = "Snow-Covered Wastes"
	ccHerigast = "Herigast, Erupting Nullkite"
	ccThrasher = "Party Thrasher"
	ccPath     = "Path of Annihilation"
)

// ccExiled puts a card player 1 owns in exile, with the permission Abstruse
// Appropriation gives player 0 over it.
func ccExiled(t *testing.T, cfg Config, board []string, card string) (*scen, Obj) {
	t.Helper()
	sc, id := offerScen(t, cfg, board, []string{"Abstruse Appropriation"}, []string{card}) // (the hand arms the conversion)
	s := sc.s
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	o := sc.obj(id[card], 1)
	s.place(o, kop.ZoneExile, false)
	*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn) | mayTurnConvC}
	s.g.nmay++
	return sc, o
}

// "You may spend colorless mana as though it were mana of any color to cast
// that spell": whatever the cost, printed or another, an {X} or a hybrid pip in
// it (CR 609.4b). topX is the largest X asked, -1 for no question. "Each
// creature spell you cast has emerge" (Herigast) and "noncreature spells you
// cast from exile have convoke" (Party Thrasher) are for an opponent's card too.
func TestAbstruseCardCosts(t *testing.T) {
	for _, tc := range []struct {
		name  string
		board []string
		card  string
		kind  ActionKind
		want  bool
		topX  int
	}{
		{"X", []string{ccWastes, ccWastes, ccWastes, ccWastes}, "Wildwood Scourge", AkCast, true, 3},
		{"X, a Spawn and a Treasure", []string{ccWastes, ccWastes, offerSpawn, offerTreasure}, "Wildwood Scourge", AkCast, true, 3},
		{"X, Path of Annihilation", []string{ccWastes, ccPath, offerSpawn, offerSpawn}, "Nyxborn Hydra", AkCast, true, 4},
		{"X, a Forest pays the {G}", []string{"Forest", ccWastes, ccWastes}, "Wildwood Scourge", AkCast, true, 2},
		{"X, no {C} for the {G}", []string{"Mountain", "Mountain"}, "Wildwood Scourge", AkCast, false, -1},
		{"hybrid", []string{ccWastes, "Swamp"}, "Fiend Artisan", AkCast, true, -1},
		{"hybrid, no {C}", []string{"Mountain", "Swamp"}, "Fiend Artisan", AkCast, false, -1},
		{"affinity, the Treasure counts and pays", []string{ccWastes, ccWastes, ccWastes, ccWastes, offerSpawn, offerTreasure}, "Furnace Hellkite", AkCast, true, -1},
		{"affinity, one short", []string{ccWastes, ccWastes, ccWastes, ccWastes, offerTreasure}, "Furnace Hellkite", AkCast, false, -1},
		{"evoke", []string{ccWastes, ccWastes, ccWastes}, aeDrifter, AkCast, true, -1},
		{"overload", []string{ccWastes, ccWastes, ccWastes, ccWastes, ccWastes, ccWastes, "Guide of Souls"}, "Fangs of Kalonia", AkCast, true, -1},
		{"bestow", []string{ccWastes, ccWastes, ccWastes, ccWastes, "Guide of Souls"}, "Nyxborn Unicorn", AkBestow, true, -1},
		{"bestow, X", []string{ccWastes, ccWastes, ccWastes, ccWastes, "Guide of Souls"}, "Nyxborn Hydra", AkBestow, true, 2},
		{"bestow, mana for creature spells only", []string{ccWastes, "Helga, Skittish Seer"}, "Nyxborn Hydra", AkBestow, false, -1},
		{"bestow, one short", []string{ccWastes, ccWastes, ccWastes, "Guide of Souls"}, "Nyxborn Unicorn", AkBestow, false, -1},
		{"bestow, no {C} for the {W}", []string{"Mountain", "Mountain", "Mountain", "Mountain", "Guide of Souls"}, "Nyxborn Unicorn", AkBestow, false, -1},
		{"emerge granted", []string{ccHerigast, ccWastes, ccWastes}, "Serra Angel", AkMayFlash, true, -1},
		{"emerge granted, own colours", []string{ccHerigast, "Plains", "Plains"}, "Serra Angel", AkMayFlash, true, -1},
		{"emerge granted, one short", []string{ccHerigast, ccWastes}, "Serra Angel", AkMayFlash, false, -1},
		{"emerge granted, X", []string{ccHerigast, ccWastes}, "Wildwood Scourge", AkMayFlash, true, 9},
		{"Phyrexian, three {C} for them", []string{ccWastes, ccWastes, ccWastes, ccWastes, ccWastes, ccWastes, ccWastes}, "K'rrik, Son of Yawgmoth", AkCast, true, -1},
		{"Phyrexian, one {C} at two life", []string{ccWastes, ccWastes, ccWastes, ccWastes, ccWastes}, "K'rrik, Son of Yawgmoth", AkCast, false, -1},
		{"convoke granted", []string{ccThrasher, ccWastes, ccWastes}, "Estrid's Invocation", AkCast, true, -1},
		{"convoke granted, one short", []string{ccThrasher, ccWastes}, "Estrid's Invocation", AkCast, false, -1},
	} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			cfg.NoElide = true
			sc, o := ccExiled(t, cfg, tc.board, tc.card)
			s := sc.s
			if strings.HasPrefix(tc.name, "Phyrexian") {
				s.pl[0].life = 2
			}
			var d Decision
			s.StepInto(&d)
			var a Action
			got := false
			for _, x := range d.Options[:d.N] {
				if x.Source() == TCode(o) && x.Kind() == tc.kind {
					a, got = x, true
				}
			}
			if got != tc.want {
				t.Errorf("%s (offerAll %v): offered %v, want %v", tc.name, cfg.OfferAll, got, tc.want)
			}
			if !got || !tc.want {
				continue
			}
			undos, topX := s.undos, -1
			for s.Apply(a); ; s.Apply(a) {
				s.StepInto(&d)
				if d.Kind == DkNone || d.Kind == DkPriority {
					break
				}
				a = d.Options[0]
				if a.Kind() == AkDone && d.N > 1 {
					a = d.Options[1] // the first tap for convoke
				}
				if d.Sub == ChX {
					a = d.Options[d.N-1]
					topX = int(a.Mode())
				}
			}
			if s.undos != undos || s.sp == 0 {
				t.Errorf("%s (offerAll %v): the cast was taken back", tc.name, cfg.OfferAll)
			}
			if topX != tc.topX {
				t.Errorf("%s (offerAll %v): the largest X is %d, want %d", tc.name, cfg.OfferAll, topX, tc.topX)
			}
			if s.pl[0].pool != [6]uint8{} {
				t.Errorf("%s (offerAll %v): %v is left floating", tc.name, cfg.OfferAll, s.pl[0].pool)
			}
		}
	}
}
