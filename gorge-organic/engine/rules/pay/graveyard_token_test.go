package pay

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/engine/rules/cost"
	"github.com/adams-shaun/gorge/engine/state"
)

// TestExileZoneCardsSkipsTokens: a token sacrificed for a payment's mana is
// still in the graveyard until state-based actions run, and is no card (CR
// 108.2b, 111.7).
func TestExileZoneCardsSkipsTokens(t *testing.T) {
	g := state.NewGame([]string{"a", "b"})
	card := g.AddObject(nil, 0).ID
	tok := g.AddObject(nil, 0)
	tok.IsToken = true
	g.SetZone(state.ZGraveyard, 0, []state.ObjID{card, tok.ID})
	for _, anyGrave := range []bool{false, true} {
		got := ExileZoneCards(g, state.ZGraveyard, 0, cost.CostPart{AnyGrave: anyGrave})
		if !slices.Equal(got, []state.ObjID{card}) {
			t.Errorf("AnyGrave=%v: got %v, want only the card %d", anyGrave, got, card)
		}
	}
}
