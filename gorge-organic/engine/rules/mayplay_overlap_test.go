package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// overlapAlts is how many ways seat 0 may cast id for an alternative cost now.
func overlapAlts(e *Engine, id state.ObjID) (alts int) {
	for _, o := range e.legalActions(0) {
		if o.Kind == "cast" && o.Obj == id && o.AltCostIndex > 0 {
			alts++
		}
	}
	return alts
}

// TestTypedPermissionTakesAnAlternativeCost: a creature card Muldrotha lets a
// player cast from the graveyard may be cast for As Foretold's {0} (CR 118.9),
// and the cast uses both effects' turns: the next creature has no permission,
// an artifact no {0}.
func TestTypedPermissionTakesAnAlternativeCost(t *testing.T) {
	e, _, ids := mpRiderGame(t, []string{"Grizzly Bears", "Elvish Mystic", "Ornithopter"}, nil,
		[]string{"Muldrotha, the Gravetide", "As Foretold"}, nil)
	mpRiderDrive(t, e, 1, 0, state.StepMain1)
	e.emit(events.Event{Kind: events.CounterChange, Obj: ids[0]["As Foretold"][0], Counter: "TIME", Amount: 5})
	bear, elf, thopter := ids[0]["Grizzly Bears"][0], ids[0]["Elvish Mystic"][0], ids[0]["Ornithopter"][0]
	for _, id := range []state.ObjID{bear, elf, thopter} {
		if e.G.Obj(id).Zone != state.ZHand {
			t.Fatal("precondition: the card is in hand")
		}
		e.emit(events.Event{Kind: events.MoveZone, Obj: id, From: state.ZHand, To: state.ZGraveyard})
	}
	for _, id := range []state.ObjID{bear, elf, thopter} {
		if n := overlapAlts(e, id); n == 0 {
			t.Fatalf("%s: no {0} cast from the graveyard", e.G.Obj(id).Face().Name)
		}
	}
	e.priorityRound()
	for _, o := range e.Pending().Options {
		if o.Kind == "cast" && o.Obj == bear && o.AltCostIndex > 0 {
			submitChoices(t, e, o.Index)
			break
		}
	}
	if z := e.G.Obj(bear).Zone; z != state.ZStack {
		t.Fatalf("the {0} cast left the card in %s", z)
	}
	for _, id := range []state.ObjID{elf, thopter} {
		if n := overlapAlts(e, id); n != 0 {
			t.Fatalf("%s: %d alternative casts after As Foretold's turn was used", e.G.Obj(id).Face().Name, n)
		}
	}
	e.G.Players[0].Pool = state.Mana{5, 5, 5, 5, 5, 5}
	for _, o := range e.legalActions(0) {
		if o.Obj == elf {
			t.Fatalf("a second creature is offered from the graveyard: %q", o.Label)
		}
	}
}

// TestFlashAlternativeOffTheHand: Primal Prayers' {E} cast of a creature
// another effect lets a player cast from the graveyard is as though the
// spell had flash (CR 702.8a), its printed cast is not.
func TestFlashAlternativeOffTheHand(t *testing.T) {
	e, _, ids := mpRiderGame(t, []string{"Grizzly Bears"}, nil, []string{"Muldrotha, the Gravetide", "Primal Prayers"}, nil)
	mpRiderDrive(t, e, 1, 0, state.StepEnd)
	e.emit(events.Event{Kind: events.PlayerCounterChange, Player: 0, Counter: "ENERGY", Amount: 1})
	bear := ids[0]["Grizzly Bears"][0]
	e.emit(events.Event{Kind: events.MoveZone, Obj: bear, From: state.ZHand, To: state.ZGraveyard})
	if z := e.G.Obj(bear).Zone; z != state.ZGraveyard {
		t.Fatalf("precondition: the bear is in %s", z)
	}
	e.G.Players[0].Pool = state.Mana{5, 5, 5, 5, 5, 5}
	casts := 0
	for _, o := range e.legalActions(0) {
		if o.Kind == "cast" && o.Obj == bear {
			casts++
		}
	}
	if alts := overlapAlts(e, bear); casts != 1 || alts != 1 {
		t.Fatalf("in the end step: %d casts of the graveyard's creature, %d of them for {E}; want the {E} cast alone", casts, alts)
	}
}
