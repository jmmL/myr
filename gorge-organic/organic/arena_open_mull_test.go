package organic

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestArenaOpenNetMulligan (exp 192, review 15 Dec): an arena seat with an opening model makes its first mulligan
// pick. The arena's matchup has no deck ids (the host brings the table), so the opening features must take the
// seat's list from the cards it owns.
func TestArenaOpenNetMulligan(t *testing.T) {
	deck := sampleDecks(t, 1)[0]
	ar, err := NewArena(ArenaConfig{Deck: deck, OpenNet: writeOpenNet(t, 0.5)}, zeroEval{})
	if err != nil {
		t.Fatal(err)
	}
	d := ar.e.decks[0].Cards
	tbl, a, b, err := ar.e.set.Matchup(d, d)
	if err != nil {
		t.Fatal(err)
	}
	dirac.Register(tbl)
	var s dirac.State
	var decks [dirac.MaxSeats][]dirac.CardID
	decks[0], decks[1] = a, b
	s.InitN(tbl, decks, 2, 7, ar.e.dcfg)
	g, err := ar.NewGame(tbl, 0, 7)
	if err != nil {
		t.Fatal(err)
	}
	dd := s.Step()
	if dd.N < 2 {
		t.Fatalf("first decision has %d options", dd.N)
	}
	act, err := g.Pick(&s, &dd)
	if err != nil {
		t.Fatal(err)
	}
	ok := false
	for _, o := range dd.Options[:dd.N] {
		ok = ok || o == act
	}
	if !ok {
		t.Fatalf("pick %v not among the options", act)
	}
}

// zeroEval answers every row with uniform logits and an even value.
type zeroEval struct{}

func (zeroEval) Eval(r Row, logits []float32) (float32, error) {
	clear(logits)
	return 0, nil
}
