package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// CR 701.59c, 607.1: "if evidence was collected" is linked to the spell's own
// additional cost. Behind the Mask cast for Conspiracy Unraveler's "collect
// evidence 10 rather than pay the mana cost" has not paid it, so its target
// becomes 4/3, not 1/1 (Conspiracy Unraveler ruling, 2 February 2024).
func TestAlternativeCostEvidenceIsNotTheSpellsOwn(t *testing.T) {
	t.Parallel()
	e, cfg, _ := altCostEngine(t, 733, []string{"Behind the Mask", "Conspiracy Unraveler",
		"Colossal Dreadmaw", "Colossal Dreadmaw"}, nil, []string{altBearSrc})
	searchMoveByName(t, e, "Conspiracy Unraveler", state.ZBattlefield)
	evidence := []state.ObjID{evidenceToGraveyard(t, e), evidenceToGraveyard(t, e)}
	foe := findCardObj(t, e, 1, "Bear", state.ZBattlefield)
	spell := findCardObj(t, e, 0, "Behind the Mask", state.ZHand)
	// No mana: only the alternative is payable.
	cast := -1
	for _, o := range e.Pending().Options {
		if o.Kind == "cast" && o.Obj == spell && o.Mode == "" && o.AltCostIndex > 0 {
			cast = o.Index
		}
	}
	if cast < 0 {
		t.Fatalf("the alternative cost is not offered: %+v", e.Pending().Options)
	}
	submitChoices(t, e, cast)
	for i := 0; i < 4 && e.Pending() != nil && e.Pending().Kind != decision.KPriority; i++ {
		switch d := e.Pending(); d.Kind {
		case decision.KTarget:
			drainTarget(t, e, d, foe)
		case decision.KChoose:
			all := make([]int, len(d.Options))
			for j := range all {
				all[j] = j
			}
			submitChoices(t, e, all...)
		default:
			t.Fatalf("unexpected cast ask %+v", d)
		}
	}
	drainAnswering(t, e, foe)
	for _, id := range evidence {
		if o := e.G.Obj(id); o == nil || o.Zone != state.ZExile {
			t.Fatal("precondition: the evidence was not exiled")
		}
	}
	assertDerivedPT(t, e, foe, 4, 3)
	replayCheck(t, e, cfg)
}
