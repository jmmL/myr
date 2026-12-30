package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// TestSignatureSlamOwnTargetGone pins CR 608.2b for a chain whose second link
// reads nothing from the first: Signature Slam's creature to get the counter
// is gone, and every other modified creature you control still deals its damage
// (the card's ruling). An unmodified one deals none.
func TestSignatureSlamOwnTargetGone(t *testing.T) {
	e, cfg, mine, theirs := cr601Board(t, 90211,
		map[string]state.Zone{"Signature Slam": state.ZHand, "Grizzly Bears": state.ZBattlefield,
			"Hill Giant": state.ZBattlefield, "Elvish Mystic": state.ZBattlefield},
		map[string]state.Zone{"Serra Angel": state.ZBattlefield})
	bears, giant, angel, spell := mine["Grizzly Bears"], mine["Hill Giant"], theirs["Serra Angel"], mine["Signature Slam"]
	e.emit(events.Event{Kind: events.CounterChange, Obj: giant, Counter: "P1P1", Amount: 1})
	addMana(t, e, 0, "GGG")
	cr601Cast(t, e, spell, "")
	answerTargetAsk(t, e, []state.ObjID{bears})
	answerCastSubObj(t, e, angel)
	e.emit(events.Event{Kind: events.MoveZone, Obj: bears, From: state.ZBattlefield, To: state.ZHand})
	mark := len(e.L.Events)
	cr601ResolveQuietly(t, e)
	if got := cr18cDamageTo(e, mark, angel); len(got) != 1 {
		t.Fatalf("Serra Angel took %+v, want the Giant's 4 alone", got)
	}
	replayCheck(t, e, cfg)
}
