package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// Detective's Phoenix's own permission is for its bestow cast alone (CR 702.103a), so under
// Muldrotha, the Gravetide its plain cast from the graveyard is Muldrotha's: one offer for
// each of her unused types, each naming the permission it uses up (CR 601.2b).
func TestPhoenixPlainCastFromGraveyardIsMuldrothas(t *testing.T) {
	e, _ := fdnCensusEngine(t, "Detective's Phoenix", "Muldrotha, the Gravetide", "Juggernaut", "Juggernaut")
	ph := moveByName(t, e, 0, "Detective's Phoenix", state.ZGraveyard)
	moveByName(t, e, 0, "Juggernaut", state.ZGraveyard)
	moveByName(t, e, 0, "Juggernaut", state.ZGraveyard)
	addMana(t, e, 0, "RRRCCC")
	count := func() (plain, unnamed, bestow int) {
		for _, o := range castOptionsFor(e, ph) {
			switch {
			case o.Mode == "bestow" || o.Mode == "bestowed":
				bestow++
			case o.MayPlayPerm == "":
				unnamed++
			default:
				plain++
			}
		}
		return
	}
	if p, u, _ := count(); p+u != 0 {
		t.Fatalf("without Muldrotha the plain cast is offered (%d named, %d unnamed)", p, u)
	}
	moveByName(t, e, 0, "Muldrotha, the Gravetide", state.ZBattlefield)
	if p, u, b := count(); p != 2 || u != 0 || b != 1 {
		t.Fatalf("under Muldrotha: %d plain casts by her types, %d by no named permission, %d bestow casts; want 2, 0, 1", p, u, b)
	}
}

// A Rosheen that lost its abilities (Imprisoned in the Moon, CR 613.1f) can't reveal for mana.
func TestImprisonedRosheenCannotReveal(t *testing.T) {
	e, _ := fdnCensusEngine(t, "Rosheen, Roaring Prophet", "Imprisoned in the Moon", "Meltdown")
	r := moveByName(t, e, 0, "Rosheen, Roaring Prophet", state.ZBattlefield)
	e.G.Obj(r).SummonSick = false
	moveByName(t, e, 0, "Meltdown", state.ZHand)
	ma := e.G.Obj(r).Face().Abilities[0]
	if !e.CanRevealForMana(0, r, ma) {
		t.Fatal("precondition: Rosheen can't reveal Meltdown")
	}
	moon := moveByName(t, e, 0, "Imprisoned in the Moon", state.ZBattlefield)
	e.emit(events.Event{Kind: events.Attach, Obj: moon, IDs: []state.ObjID{r}})
	if e.CanRevealForMana(0, r, ma) {
		t.Fatal("Rosheen reveals for mana under Imprisoned in the Moon")
	}
}
