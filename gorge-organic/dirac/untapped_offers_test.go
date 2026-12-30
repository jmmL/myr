package dirac

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestUntappedOffers asks for a play from untapped sources, with nothing
// floating: a player of the game environment has no action that taps a land, so
// a play listed only once its mana floats is one a bot never sees. The rules
// scenarios (oracle/testdata/scenbridge) mostly float the mana first and cannot
// tell. Every row holds on both play surfaces. board, hand and grave are lists
// split at "|"; top is p0's top library card; card is the one played.
func TestUntappedOffers(t *testing.T) {
	const crab, herigast, eladamri = "Crabomination", "Herigast, Erupting Nullkite", "Eladamri, Korvecdal"
	const boxer, hawk = "Bark-Knuckle Boxer", "Vampire Nighthawk" // {1}{G}, {1}{B}{B}
	for _, c := range []struct {
		name               string
		board, hand, grave string
		top, card          string
		kind               ActionKind
		want               bool
	}{
		{"emerge for {B}{B}{1} and an artifact of mana value 4", "Swamp|Swamp|Swamp|Juggernaut", crab, "", "", crab, AkMayFlash, true},
		{"emerge with a smaller artifact beside it", "Goldvein Pick|Juggernaut|Swamp|Swamp|Swamp", crab, "", "", crab, AkMayFlash, true},
		{"emerge from artifact takes no creature", "Swamp|Swamp|Swamp|Swamp|" + hawk, crab, "", "", crab, AkMayFlash, false},
		{"emerge a land short", "Swamp|Swamp|Juggernaut", crab, "", "", crab, AkMayFlash, false},
		{"an artifact tapped for mana and then sacrificed (CR 601.2g-h)", "Swamp|Swamp|Worn Powerstone", crab, "", "", crab, AkMayFlash, true},
		{"the same a land short", "Swamp|Worn Powerstone", crab, "", "", crab, AkMayFlash, false},
		{"Herigast's own emerge", "Mountain|Mountain|Mountain|Mountain|Mountain|Mountain|" + boxer, herigast, "", "", herigast, AkMayFlash, true},
		{"Herigast's own emerge a land short", "Mountain|Mountain|Mountain|Mountain|Mountain|" + boxer, herigast, "", "", herigast, AkMayFlash, false},
		{"emerge granted by Herigast", herigast + "|Swamp|Swamp|" + boxer, hawk, "", "", hawk, AkMayFlash, true},
		{"a creature cast from the library's top", eladamri + "|Forest|Forest", "", "", boxer, boxer, AkCast, true},
		{"that cast a land short", eladamri + "|Forest", "", "", boxer, boxer, AkCast, false},
		{"no noncreature card from the library's top", eladamri + "|Forest|Forest", "", "", "Emerald Medallion", "Emerald Medallion", AkCast, false},
		{"Eladamri's ability", eladamri + "|Forest|" + boxer + "|" + hawk, "", "", "", eladamri, AkActivate, true},
		{"Eladamri's ability with one other creature", eladamri + "|Forest|" + boxer, "", "", "", eladamri, AkActivate, false},
		{"Emperor of Bones adapts", "Emperor of Bones|Swamp|Forest", "", "", "", "Emperor of Bones", AkActivate, true},
		{"Emperor of Bones a land short", "Emperor of Bones|Swamp", "", "", "", "Emperor of Bones", AkActivate, false},
		{"delirium", "Shifting Woodland|Forest|Forest|Forest|Forest", "", "Juggernaut|Island|Boltwave|Primal Prayers", "", "Shifting Woodland", AkActivate, true},
		{"three card types only", "Shifting Woodland|Forest|Forest|Forest|Forest", "", "Juggernaut|Island", "", "Shifting Woodland", AkActivate, false},
		{"delirium beside three lands and the Woodland's own mana", "Shifting Woodland|Forest|Forest|Forest", "", "Juggernaut|Island|Boltwave|Primal Prayers", "", "Shifting Woodland", AkActivate, true},
		{"delirium two lands short", "Shifting Woodland|Forest|Forest", "", "Juggernaut|Island|Boltwave|Primal Prayers", "", "Shifting Woodland", AkActivate, false},
		{"Wheel of Potential", "Mountain|Forest|Forest", "Wheel of Potential", "", "", "Wheel of Potential", AkCast, true},
		{"Volatile Stormdrake", "Island|Forest", "Volatile Stormdrake", "", "", "Volatile Stormdrake", AkCast, true},
		{"Estrid's Invocation with nothing to copy", "Island|Forest|Forest", "Estrid's Invocation", "", "", "Estrid's Invocation", AkCast, true},
		{"Kaalia", "Mountain|Plains|Swamp|Forest", "Kaalia of the Vast", "", "", "Kaalia of the Vast", AkCast, true},
		{"Kaalia with a colour missing", "Mountain|Plains|Forest|Forest", "Kaalia of the Vast", "", "", "Kaalia of the Vast", AkCast, false},
		{"Ulamog paid by ten lands", strings.Repeat("Forest|", 9) + "Forest", "Ulamog, the Defiler", "", "", "Ulamog, the Defiler", AkCast, true},
		{"Kozilek", strings.Repeat("Forest|", 8) + "Forest", "Kozilek, the Broken Reality", "", "", "Kozilek, the Broken Reality", AkCast, true},
		{"Invert Polarity with no spell to choose", "Island|Island|Mountain", "Invert Polarity", "", "", "Invert Polarity", AkCast, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
				list := func(s string) []string {
					if s == "" {
						return nil
					}
					return strings.Split(s, "|")
				}
				cfg.NoElide = true
				grave := list(c.grave)
				if c.top != "" {
					grave = append(grave, c.top)
				}
				sc, id := offerScen(t, cfg, list(c.board), list(c.hand), grave)
				s := sc.s
				for m := s.ctrlM[0]; m.any(); m = m.rest() {
					s.perms[m.first()].flags &^= pfTapped | pfSick // Worn Powerstone enters tapped
				}
				if c.top != "" {
					pl := &s.pl[0]
					top := pl.lib[pl.libLo] // the top library card and the graveyard's change places
					for i := 0; i < int(s.nobj); i++ {
						if ob := &s.objs[i]; ob.card == id[c.top] && ob.zone == kop.ZoneGraveyard {
							ob.card, s.objs[top].card = s.objs[top].card, ob.card
							break
						}
					}
				}
				var d Decision
				_, ok := offeredAction(s, &d, func(a Action) bool {
					return a.Kind() == c.kind && s.objs[Obj(a.Source())].card == id[c.card]
				})
				if d.Kind != DkPriority {
					t.Fatalf("decision kind %d, want the priority menu", d.Kind)
				}
				if ok != c.want {
					t.Errorf("offer all %v: offered %v, want %v", s.offerAll(0), ok, c.want)
				}
			}
		})
	}
}
