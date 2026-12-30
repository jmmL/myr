package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestMH3LastCardsPairs plays decks stuffed with one of the last MH3 cards and
// what its rule reads: every game follows gorge, and with that rule's switch
// thrown at least one leaves it. The outcomes themselves are asserted from the
// printed text in testdata/scenbridge/scenarios/mh3-c and mh3-argentum.
func TestMH3LastCardsPairs(t *testing.T) {
	if isolate(t) {
		return
	}
	for _, c := range []struct {
		name string
		off  *bool
		deck []cardset.Entry
	}{
		{"an Aura's copy enters on a chosen host", &dirac.DebugCloneAuraOff, []cardset.Entry{
			{Name: "Estrid's Invocation", Count: 8}, {Name: "Holy Strength", Count: 8}, {Name: "Grizzly Bears", Count: 8},
			{Name: "Island", Count: 7}, {Name: "Plains", Count: 5}, {Name: "Forest", Count: 4},
		}},
		{"the attacker's Aura and Equipment are copied onto it", &dirac.DebugCopyBearerOff, []cardset.Entry{
			{Name: "Arna Kennerüd, Skycaptain", Count: 8}, {Name: "Bonesplitter", Count: 8}, {Name: "Rancor", Count: 4},
			{Name: "Plains", Count: 7}, {Name: "Island", Count: 5}, {Name: "Swamp", Count: 5}, {Name: "Forest", Count: 3},
		}},
		{"a permanent entering from exile counts itself there", &dirac.DebugEntrantZoneOff, []cardset.Entry{
			{Name: "Ulamog, the Defiler", Count: 8}, {Name: "Cloudshift", Count: 10}, {Name: "Sol Ring", Count: 8},
			{Name: "Plains", Count: 14},
		}},
		{"a finality counter's exile is not the ability's", &dirac.DebugFinalityExwOff, []cardset.Entry{
			{Name: "Emperor of Bones", Count: 10}, {Name: "Battlegrowth", Count: 8}, {Name: "Centaur Courser", Count: 6},
			{Name: "Swamp", Count: 9}, {Name: "Forest", Count: 7},
		}},
	} {
		t.Run(c.name, func(t *testing.T) {
			decks := [2][]cardset.Entry{c.deck, c.deck}
			if got := pairPlay(t, decks, 40, "", true, castFirstPolicy); got.clean != 40 {
				t.Errorf("%d of 40 games clean", got.clean)
			}
			*c.off = true
			defer func() { *c.off = false }()
			if got := pairPlay(t, decks, 40, "", false, castFirstPolicy); got.div == 0 {
				t.Error("no divergence with the rule off: the games do not reach the case")
			}
		})
	}
}
