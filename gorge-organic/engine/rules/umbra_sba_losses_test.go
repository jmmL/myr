package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestUmbraChoiceBesideLossesInFourSeats: the losses and the destructions of
// one state-based check are one event (CR 704.3). With the game going on, the
// controller of a creature with two umbra armor Auras is asked which one is
// destroyed when another player loses in the check, and is asked nothing when
// they lose in it themselves (CR 800.4a). The Auras still replace the
// destruction, whoever loses.
func TestUmbraChoiceBesideLossesInFourSeats(t *testing.T) {
	reg := testutil.CorpusRegistry(t)
	dog, hyena := mustCorpusCard(t, reg, "Dog Umbra"), mustCorpusCard(t, reg, "Hyena Umbra")
	for _, c := range []struct {
		name  string
		loser state.PlayerID
		auras []*cards.Card
		owner state.PlayerID // of the Auras
		asked bool
	}{
		{"another player loses", 1, []*cards.Card{dog, hyena}, 0, true},
		{"the controller loses", 0, []*cards.Card{dog, hyena}, 0, false},
		{"the controller loses, one Aura", 0, []*cards.Card{hyena}, 0, false},
		{"the Aura's controller loses", 1, []*cards.Card{hyena}, 1, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			e := corpusFixtureEngine(t, 4)
			bearer := putToken(t, e, 0, umbraBearerSrc, state.ZBattlefield)
			for _, a := range c.auras {
				id := placeCard(t, e, c.owner, a, state.ZBattlefield)
				e.emit(events.Event{Kind: events.Attach, Obj: id, IDs: []state.ObjID{bearer}})
			}
			e.emit(events.Event{Kind: events.Damage, Obj: bearer, Amount: 9})
			e.emit(events.Event{Kind: events.LifeChange, Player: c.loser, Amount: -e.G.Players[c.loser].Life})
			e.pending = nil
			e.checkStateBased()
			for _, ev := range e.L.Events {
				if ev.Kind == events.MoveZone && ev.Obj == bearer && ev.To == state.ZGraveyard {
					t.Fatal("the creature died: umbra armor replaces the destruction")
				}
			}
			d := e.Pending()
			if asked := d != nil && d.Kind != decision.KPriority; asked != c.asked {
				t.Fatalf("asked %v (%+v), want %v", asked, d, c.asked)
			}
			if !c.asked && (!e.G.Players[c.loser].Lost || e.G.Over) {
				t.Fatalf("lost %v over %v, want the seat out and the game going on", e.G.Players[c.loser].Lost, e.G.Over)
			}
		})
	}
}
