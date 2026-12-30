package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// Volrath's Gardens' "{2}, Tap an untapped creature you control" beside
// Llanowar Elves as the only green source and one other untapped creature.
// The {2} needs the Elves and a colourless rock, and mana abilities come before
// the costs (CR 601.2g-h), so the Elves are not a tap candidate: the other
// creature is the one choice, is taken, and one creature never pays both.

const tapxManaRock = "Name:Mana Rock\nTypes:Artifact\n" +
	"A:AB$ Mana | Cost$ T | Produced$ C | SpellDescription$ Add {C}.\nOracle:x\n"

func tapxBoard(t *testing.T, seed uint64) (e *Engine, gardens, elf, bear, rock state.ObjID) {
	t.Helper()
	e, _, ids := manaTapBoard(t, seed, "Volrath's Gardens", "Llanowar Elves", "Grizzly Bears")
	gardens, elf, bear = ids["Volrath's Gardens"], ids["Llanowar Elves"], ids["Grizzly Bears"]
	rock = onBoard(t, e, 0, tapxManaRock)
	e.pending = nil
	e.priorityRound()
	edrSeatZeroPriority(t, e)
	if e.G.Obj(elf).Tapped || e.G.Obj(bear).Tapped || e.G.Obj(rock).Tapped {
		t.Fatal("fixture: every permanent must start untapped")
	}
	return e, gardens, elf, bear, rock
}

func tapxGardensOption(t *testing.T, e *Engine, gardens state.ObjID) int {
	t.Helper()
	for _, o := range e.Pending().Options {
		if o.Kind == "ability" && o.Obj == gardens {
			return o.Index
		}
	}
	t.Fatalf("Volrath's Gardens not offered: %+v", e.Pending().Options)
	return -1
}

func TestTapXCostNotDoubleUsedForMana(t *testing.T) {
	t.Parallel()
	e, gardens, elf, bear, rock := tapxBoard(t, 9911)
	life := e.G.Players[0].Life
	submitChoices(t, e, tapxGardensOption(t, e, gardens))
	if d := e.Pending(); d == nil || d.Kind != decision.KPriority {
		t.Fatalf("pending = %+v, want priority: the Bears are the only tap choice", d)
	}
	passUntilStackEmpty(t, e, 20)
	if got := e.G.Players[0].Life; got != life+2 {
		t.Fatalf("life %d -> %d, want +2 after the ability resolves", life, got)
	}
	for _, id := range []state.ObjID{elf, bear, rock} {
		if !e.G.Obj(id).Tapped {
			t.Errorf("%s untapped after the payment", e.G.Obj(id).Face().Name)
		}
	}
}
