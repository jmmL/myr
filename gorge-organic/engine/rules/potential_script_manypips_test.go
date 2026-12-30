package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
)

// TestManyPipsPaidByAnyColourSources: Hugs, Grisly Guardian's {X}{R}{R}{G}{G} and
// Koma, World-Eater's {3}{G}{G}{U}{U} are payable by Solar Transformers alone ("{T}:
// Add {C}", "{T}, Pay {E}: Add one mana of any color"; CR 601.2g, 605.3a). The plain
// search spent its nodes on the first Transformers' other colours (scriptManyPips).
// With too little energy the cast has no script.
func TestManyPipsPaidByAnyColourSources(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		card   string
		solars int
		energy int32
		want   bool
	}{
		{"Hugs, Grisly Guardian", 4, 4, true},
		{"Hugs, Grisly Guardian", 4, 3, false},
		{"Koma, World-Eater", 7, 4, true},
		{"Koma, World-Eater", 7, 3, false},
	} {
		hand := []string{tc.card}
		for range tc.solars {
			hand = append(hand, "Solar Transformer")
		}
		e := boundBoard(t, nil, hand)
		for range tc.solars {
			id := findAndMoveToHand(t, e, 0, "Solar Transformer")
			moveToBattlefield(t, e, id)
			e.pending = nil
			e.Advance()
			drainStackEmpty(t, e, 10) // its energy
			e.G.Obj(id).Tapped = false
		}
		have := e.G.Players[0].Counter("ENERGY")
		e.emit(events.Event{Kind: events.PlayerCounterChange, Player: 0, Counter: "ENERGY", Amount: tc.energy - have})
		e.pending = nil
		e.Advance()
		id := boundHandID(t, e, tc.card)
		got := false
		for _, pp := range e.PotentialPaymentPlans(0) {
			if pp.Action.Kind == "cast" && pp.Action.Obj == id && pp.Reason == "" {
				got = len(pp.Script) != 0
			}
		}
		if got != tc.want {
			t.Errorf("%s from %d Solar Transformers and %d energy: script %v, want %v", tc.card, tc.solars, tc.energy, got, tc.want)
		}
	}
}
