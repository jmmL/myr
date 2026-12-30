package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// Disruptor Flute beside two-faced cards: each face is a name of its own (CR
// 201.4b-f, 712.8), so either can be named, a spell costs {3} more only under
// the name it is cast with, and a permanent's abilities stop only under the
// name of the face it shows. Cursed Mirror has the name of the creature it
// copies. The outcomes themselves are asserted from the printed text in
// testdata/scenbridge/scenarios/mh3-c/disruptor-flute.json.
func TestDisruptorFluteBesideTwoFacedCards(t *testing.T) {
	decks := [2][]cardset.Entry{
		{
			{Name: "Disruptor Flute", Count: 6}, {Name: "Tamiyo, Inquisitive Student", Count: 4}, {Name: "Divination", Count: 5},
			{Name: "Stump Stomp", Count: 4}, {Name: "Prodigal Pyromancer", Count: 4},
			{Name: "Island", Count: 8}, {Name: "Mountain", Count: 5}, {Name: "Forest", Count: 4},
		},
		{
			{Name: "Disruptor Flute", Count: 6}, {Name: "Cursed Mirror", Count: 5}, {Name: "Prodigal Pyromancer", Count: 5},
			{Name: "Hydroelectric Specimen", Count: 4}, {Name: "Stump Stomp", Count: 3},
			{Name: "Island", Count: 8}, {Name: "Mountain", Count: 9},
		},
	}
	if got := pairPlay(t, decks, 60, "", true, castFirstPolicy); got.clean != 60 {
		t.Errorf("%d of 60 games clean", got.clean)
	}
}

// TestFluteBesideNamedCardCopier: Ral and the Implicit Maze makes its Spellgorger
// Weird tokens from the whole card universe while the Flute still names only
// the cards of the two decks.
func TestFluteBesideNamedCardCopier(t *testing.T) {
	deck := []cardset.Entry{
		{Name: "Disruptor Flute", Count: 8}, {Name: "Ral and the Implicit Maze", Count: 10}, {Name: "Grizzly Bears", Count: 4},
		{Name: "Mountain", Count: 13}, {Name: "Forest", Count: 5},
	}
	if got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 40, "", true, castFirstPolicy); got.clean != 40 {
		t.Errorf("%d of 40 games clean", got.clean)
	}
}
