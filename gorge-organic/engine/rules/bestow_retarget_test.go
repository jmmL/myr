package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestRedirectMovesABestowedAuraSpell: a bestowed spell is an Aura spell for a
// creature (CR 702.103b), so "you may choose new targets" moves it to
// another creature (CR 115.7d) and the Aura enters attached to that one.
func TestRedirectMovesABestowedAuraSpell(t *testing.T) {
	reg := testutil.CorpusRegistry(t)
	redirect := mustCorpusCard(t, reg, "Redirect")
	jaguar := mustCorpusCard(t, reg, "Pouncing Jaguar")
	e, cfg, satyrID, bearsID, _ := bestowIllegalTargetGame(t, 7103, redirect, jaguar)
	jaguarID := moveSeededCard(t, e, 1, jaguar, state.ZBattlefield)
	redirectID := moveSeededCard(t, e, 1, redirect, state.ZHand)
	addMana(t, e, 1, "UU")
	e.priorityRound()

	submitChoices(t, e, bestowedCastOption(t, e, satyrID).Index)
	submitChoices(t, e, indexOfObjOption(e.Pending(), bearsID))
	shockInResponse(t, e, redirectID, satyrID)
	asked := false
	for i := 0; i < 20 && len(e.G.Stack) > 0; i++ {
		d := e.Pending()
		if d == nil {
			t.Fatal("no decision with a spell on the stack")
		}
		switch d.Kind {
		case decision.KPriority:
			passPriorityOnce(t, e)
		default:
			ti := indexOfObjOption(d, jaguarID)
			if ti >= 0 {
				asked = true
				submitChoices(t, e, ti)
				continue
			}
			submitChoices(t, e, 0)
		}
	}
	if !asked {
		t.Fatal("Redirect never offered the other creature as the bestowed spell's new target")
	}
	if o := e.G.Obj(satyrID); o == nil || o.Zone != state.ZBattlefield || o.AttachedTo != jaguarID {
		t.Fatalf("Boon Satyr = %+v, want attached to the new target %d", o, jaguarID)
	}
	replayCheck(t, e, cfg)
}
