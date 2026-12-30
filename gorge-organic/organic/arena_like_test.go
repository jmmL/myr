package organic

import "testing"

// An arena like another has that one's card tables and closed list, and one for other cards is refused.
func TestArenaLike(t *testing.T) {
	deck := sampleDecks(t, 1)[0]
	a, err := NewArena(ArenaConfig{Deck: deck}, zeroEval{})
	if err != nil {
		t.Fatal(err)
	}
	b, err := NewArena(ArenaConfig{Deck: deck, Like: a}, zeroEval{})
	if err != nil {
		t.Fatal(err)
	}
	if b.e.Cards != a.e.Cards || b.e.CardsX != a.e.CardsX || b.e.CardCodes != a.e.CardCodes {
		t.Error("the card tables were made again")
	}
	if _, err := NewArena(ArenaConfig{Deck: deck, Set: "fdnblb", Like: a}, zeroEval{}); err == nil {
		t.Error("an arena for other cards was taken")
	}
}
