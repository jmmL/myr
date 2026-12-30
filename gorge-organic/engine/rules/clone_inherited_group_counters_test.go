package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// CR 614.12: Clone entering as a copy of Gorma, the Gullet gets the original
// Gorma's one counter for the creature that died this turn. The line the copy
// brings speaks of a group ("Nontoken creatures you control enter with ..."),
// so it does not apply to the copy's own entry.
func TestCloneDoesNotApplyItsCopiedGroupEntryCounters(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	e, cfg := searchEngine(t, reg, "Gorma, the Gullet", "Clone", "Grizzly Bears")
	gorma := searchMoveByName(t, e, "Gorma, the Gullet", state.ZBattlefield)
	bears := searchMoveByName(t, e, "Grizzly Bears", state.ZBattlefield)
	e.emit(events.Event{Kind: events.MoveZone, Obj: bears, From: state.ZBattlefield, To: state.ZGraveyard})
	clone := searchMoveByName(t, e, "Clone", state.ZHand)
	passUntilStackEmpty(t, e, 10) // Gorma's own dies trigger
	addMana(t, e, 0, "CCCU")
	castCardByName(t, e, clone)
	d := passUntilAsk(t, e)
	if d == nil || d.Kind != decision.KChoose || d.ResumeKind != "etb" {
		t.Fatalf("no copy election: %+v", d)
	}
	idx := -1
	for _, o := range d.Options {
		if o.Kind == "clone" && o.Obj == gorma {
			idx = o.Index
		}
	}
	if idx < 0 {
		t.Fatal("Gorma is not offered as a template")
	}
	submitChoices(t, e, idx)
	// CR 616.1c: the copy is applied first, so no order is asked; the next ask
	// is the legend rule's.
	if d := e.Pending(); d == nil || d.Kind == decision.KReplacement {
		t.Fatalf("an order was asked over the copy: %+v", d)
	}
	if o := e.G.Obj(clone); o == nil || o.Counter("P1P1") != 1 {
		t.Fatalf("the copy entered with %+v, want one +1/+1 counter", o.Counters)
	}
	replayCheck(t, e, cfg)
}
