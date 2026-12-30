package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// TestEntryCopyIsNeverOrdered: CR 616.1c applies the effect that has Vesuva
// enter as a copy before any other, so the CR 616.1 order ask over Kismet,
// Spelunking and Vesuva offers only the two left after it (CR 616.1f).
func TestEntryCopyIsNeverOrdered(t *testing.T) {
	t.Parallel()
	reg := sharedCorpus(t)
	e := newSeats(t, 2)
	e.pending = nil
	kismet := onBoardCard(t, e, 1, mustCorpusCard(t, reg, "Kismet"))
	spelunking := onBoardCard(t, e, 0, mustCorpusCard(t, reg, "Spelunking"))
	forest := onBoardCard(t, e, 0, mustCorpusCard(t, reg, "Forest"))
	ent := e.G.AddObject(mustCorpusCard(t, reg, "Vesuva"), 0)
	ent.Zone = state.ZHand
	e.G.SetZone(state.ZHand, 0, append(e.G.Zone(state.ZHand, 0), ent.ID))
	e.emit(events.Event{Kind: events.MoveZone, Obj: ent.ID, From: state.ZHand, To: state.ZBattlefield})
	d := e.Pending()
	if d == nil || d.Kind != decision.KChoose {
		t.Fatalf("pending = %+v, want the copy election", d)
	}
	submitChoices(t, e, optionFor(t, d, forest))
	d = e.Pending()
	if d == nil || d.Kind != decision.KReplacement || len(d.Options) != 2 {
		t.Fatalf("pending = %+v, want an order ask over the two bodies left after the copy", d)
	}
	optionFor(t, d, kismet)
	submitChoices(t, e, optionFor(t, d, spelunking))
	// Spelunking's untap first, so Kismet's tap is last.
	o := e.G.Obj(ent.ID)
	if o.Zone != state.ZBattlefield || o.CopyFace == nil || !o.Tapped || e.Pending().Kind == decision.KReplacement {
		t.Fatalf("zone %s, copy %v, tapped %v, pending %+v; want a tapped copy on the battlefield", o.Zone, o.CopyFace != nil, o.Tapped, e.Pending())
	}
}
