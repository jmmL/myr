package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestAmassTypeEndsWithTheObject: a changeling is an Army, so amass can make a card an Orc as well. Exiled and returned it is a
// new object, and no Orc by that amass (CR 400.7, 701.47a).
func TestAmassTypeEndsWithTheObject(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	amass := card(t, amassFixtureSrc)
	// an Army by its printed type only, so that "Orc" can come from the amass alone
	army := card(t, "Name:Lone Army\nManaCost:1\nTypes:Creature Army\nPT:2/2\nOracle:\n")
	e, _ := corpusEngineCfg(t, reg, []*cards.Card{amass, army}, nil)
	id := moveByName(t, e, 0, "Lone Army", state.ZBattlefield)
	moveByName(t, e, 0, "AmassMe", state.ZHand)
	addMana(t, e, 0, "U")
	castNamed(t, e, "AmassMe")
	passUntilStackEmpty(t, e, 60)
	if n := e.G.Obj(id).Counter("P1P1"); n == 0 || !e.matchesSpecFrom("Creature.Orc", id, 0, 0) {
		t.Fatalf("precondition: %d counters, types %v; want it amassed and an Orc", n, e.Derived(id).Types)
	}
	e.emit(events.Event{Kind: events.MoveZone, Obj: id, From: state.ZBattlefield, To: state.ZExile})
	e.emit(events.Event{Kind: events.MoveZone, Obj: id, From: state.ZExile, To: state.ZBattlefield})
	if e.matchesSpecFrom("Orc", id, 0, 0) {
		t.Fatalf("back from exile: types %v, want no Orc", e.Derived(id).Types)
	}
}
