package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestShieldCounterDoesNotAnswerSBALethal: CR 122.1c's replacement is for a
// destruction that is "the result of an effect", so the CR 704.5g lethal-damage
// state-based action destroys the creature with its shield counter still there
// (the Streets of New Capenna release notes: "A creature with a shield counter on
// it may still be destroyed by state-based actions"). Spider-Punk makes the
// damage unpreventable, so it is marked despite the counter.
func TestShieldCounterDoesNotAnswerSBALethal(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	e := newSeats(t, 2)
	spider := onBoardCard(t, e, 0, mustCorpusCard(t, reg, "Spider-Punk"))
	shielded := onBoard(t, e, 1, "Name:Shielded Bear\nTypes:Creature Bear\nPT:2/3\nOracle:x\n")
	bare := onBoard(t, e, 1, "Name:Bare Bear\nTypes:Creature Bear\nPT:2/3\nOracle:x\n")
	seedObjectCounter(t, e, shielded, "SHIELD", 1)

	e.damaging = spider
	e.emit(events.Event{Kind: events.Damage, Obj: shielded, Amount: 3})
	e.emit(events.Event{Kind: events.Damage, Obj: bare, Amount: 3})
	e.damaging = 0

	// Precondition: the damage really landed (unpreventable) and is lethal
	// for both, and the shielded one still holds its counter when the SBA
	// runs. Without this the assertion below could pass vacuously.
	for _, id := range []state.ObjID{shielded, bare} {
		o := e.G.Obj(id)
		if o.Zone != state.ZBattlefield || o.Damage != 3 {
			t.Fatalf("precondition: creature %d zone %v damage %d, want battlefield and 3 unpreventable damage", id, o.Zone, o.Damage)
		}
	}
	if n := e.G.Obj(shielded).Counter("SHIELD"); n != 1 {
		t.Fatalf("precondition: shielded creature has %d shield counters, want 1", n)
	}

	e.checkStateBased()

	if z := e.G.Obj(shielded).Zone; z != state.ZGraveyard {
		t.Fatalf("the creature with a shield counter: zone %v, want graveyard (a state-based action is no effect)", z)
	}
	if z := e.G.Obj(bare).Zone; z != state.ZGraveyard {
		t.Fatalf("the creature with no shield counter: zone %v, want graveyard", z)
	}
}
