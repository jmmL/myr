package dirac

import (
	"math/rand"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// TestDecisionsPosedAgainOnACopy: a search copies a position whose decision has been posed and poses it again. Every decision of
// random MH3 games is then the same one. The exile question of an escape (Phlage, Nethergoyf) used to be taken for the cast's
// sacrifice or discard question the second time, and panicked.
func TestDecisionsPosedAgainOnACopy(t *testing.T) {
	set := cardsettest.Set(t, "fdnblbmh3")
	var names []string
	ok := set.Supported()
	for i, n := range set.Names() {
		if i < set.NumCards() && ok[i] {
			names = append(names, n)
		}
	}
	games := 150
	if testing.Short() {
		games = 40
	}
	s, c := new(State), new(State)
	exiles := 0
	for g := range games {
		r := rand.New(rand.NewSource(int64(g)))
		deck := func() []cardset.Entry {
			d := []cardset.Entry{{Name: "Phlage, Titan of Fire's Fury", Count: 2}, {Name: "Nethergoyf", Count: 2}}
			for _, l := range []string{"Plains", "Island", "Swamp", "Mountain", "Forest"} {
				d = append(d, cardset.Entry{Name: l, Count: 3})
			}
			for range 21 {
				d = append(d, cardset.Entry{Name: names[r.Intn(len(names))], Count: 1})
			}
			return d
		}
		tbl, a, b, err := set.Matchup(deck(), deck())
		if err != nil {
			continue // a pair of cards the table refuses
		}
		s.InitN(tbl, [MaxSeats][]CardID{a, b}, 2, uint64(g)+1, PlayAllConfig())
		var d, again Decision
		for range 4000 {
			if s.StepInto(&d); d.Kind == DkNone {
				break
			}
			c.CopyFrom(s)
			c.StepInto(&again)
			if d.Kind != again.Kind || d.Sub != again.Sub || !slices.Equal(d.Options[:d.N], again.Options[:again.N]) {
				t.Fatalf("game %d: decision %d/%d with %d options is %d/%d with %d on a copy", g, d.Kind, d.Sub, d.N, again.Kind, again.Sub, again.N)
			}
			if d.Kind == DkChoose && d.Sub == ChCostExile {
				exiles++
			}
			s.Apply(d.Options[r.Intn(int(d.N))])
		}
		ReleaseTable(tbl)
	}
	if exiles == 0 {
		t.Error("no escape asked for its exiled cards: the games no longer reach the case")
	}
}

// TestEscapeExilesNoToken: Nethergoyf escapes for {2}{B} and four or more card types exiled from the graveyard. A Treasure
// sacrificed for the mana is still in the graveyard when the cards are chosen; it is a token, no card (CR 108.2b), and isn't offered.
func TestEscapeExilesNoToken(t *testing.T) {
	grave := []string{"Nethergoyf", "Llanowar Elves", "Stab", "Swiftwater Cliffs", "Goldvein Pick", "Fleeting Distraction"}
	sc, id := offerScen(t, PlayAllConfig(), []string{"Swamp", "Swamp", offerTreasure}, nil, grave)
	s := sc.s
	var d Decision
	s.StepInto(&d)
	i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool { return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id["Nethergoyf"] })
	if i < 0 {
		t.Fatal("the escape is not offered")
	}
	s.Apply(d.Options[i])
	asked := false
	for s.StepInto(&d); d.Kind != DkPriority; s.StepInto(&d) {
		if d.Kind == DkChoose && d.Sub == ChCostExile {
			asked = true
			for _, o := range d.Options[:d.N] {
				if s.objs[Obj(o.Source())].of&ofToken != 0 {
					t.Fatalf("a token is offered among the cards to exile")
				}
			}
		}
		s.Apply(d.Options[0])
	}
	if !asked {
		t.Error("the escape asked for no cards")
	}
}

// TestEscapeExileAskedAgainOnACopy: Phlage escapes for {R}{R}{W}{W} and five other cards exiled, with six and a token in the
// graveyard. A search copies the position at any question and poses it again: it is the same question. The exile question
// used to be taken for the cast's sacrifice question the second time, and panicked. The Treasure sacrificed for the mana is
// still in the graveyard then; it is a token, no card (CR 108.2b), and isn't offered.
func TestEscapeExileAskedAgainOnACopy(t *testing.T) {
	const phlage = "Phlage, Titan of Fire's Fury"
	grave := []string{phlage, "Llanowar Elves", "Stab", "Swiftwater Cliffs", "Goldvein Pick", "Fleeting Distraction", "Island"}
	sc, id := offerScen(t, PlayAllConfig(), []string{"Mountain", "Mountain", "Plains", offerTreasure}, nil, grave)
	s, c := sc.s, new(State)
	var d, again Decision
	s.StepInto(&d)
	i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool { return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[phlage] })
	if i < 0 {
		t.Fatal("the escape is not offered")
	}
	s.Apply(d.Options[i])
	exiles := 0
	for s.StepInto(&d); d.Kind != DkPriority; s.StepInto(&d) {
		c.CopyFrom(s)
		c.StepInto(&again)
		if d.Kind != again.Kind || d.Sub != again.Sub || !slices.Equal(d.Options[:d.N], again.Options[:again.N]) {
			t.Fatalf("question %d/%d with %d options is %d/%d with %d on a copy", d.Kind, d.Sub, d.N, again.Kind, again.Sub, again.N)
		}
		if d.Kind == DkChoose && d.Sub == ChCostExile {
			exiles++
			for _, o := range d.Options[:d.N] {
				if s.objs[Obj(o.Source())].of&ofToken != 0 {
					t.Fatal("a token is offered among the cards to exile")
				}
			}
		}
		s.Apply(d.Options[0])
	}
	if exiles != 5 {
		t.Errorf("asked for %d cards to exile, want 5", exiles)
	}
}
