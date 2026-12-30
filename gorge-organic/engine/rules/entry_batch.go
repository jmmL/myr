package rules

import (
	"slices"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// heldEntryCheck is one battlefield entry whose trigger check an open zone
// batch holds (Engine.entryHeld): the event as checkTriggers received it (a
// token mint already carries its minted id) and the pre-move LKI emit
// captured. The LKI is never mutated, so a clone shares it. An entry's counter
// notice (events.EntryCounterNotice) is held too, with adder, the player who put
// the counters.
type heldEntryCheck struct {
	ev    events.Event
	lki   *state.Object
	adder state.PlayerID
}

// entryCounterNotice reports the record of counters a permanent entered with.
func entryCounterNotice(ev *events.Event) bool {
	return ev.Kind == events.CounterChange && ev.Text == events.EntryCounterNotice
}

// cloneHeldEntryChecks copies the held list for a clone: each event by value
// (cloneHeldEvent's discipline), each LKI shared.
func cloneHeldEntryChecks(h []heldEntryCheck) []heldEntryCheck {
	if h == nil {
		return nil
	}
	return append([]heldEntryCheck(nil), h...)
}

// entersBattlefield reports an event that puts a permanent onto the
// battlefield: a MoveZone from another zone, or a token mint.
func entersBattlefield(ev *events.Event) bool {
	switch ev.Kind {
	case events.MoveZone:
		return ev.To == state.ZBattlefield && ev.From != state.ZBattlefield
	case events.TokenCreate, events.CardToken:
		return true
	}
	return false
}

// holdEntryCheck holds ev's trigger check when it is a battlefield entry
// inside an open zone batch (CR 603.6a) and reports whether it did. An
// entry's LKI is never a battlefield object, so the held check needs no
// look-back power/toughness. The LKI is copied off the decision arena,
// since the batch can outlive the decision it was captured in. A token's
// pre-entry object (a CopyToken mint staged outside the battlefield) is no
// last-known information -- a token exists only once it is on the
// battlefield (CR 111.1) -- so the held check reads the entered token, as
// a TokenCreate entry (which carries no LKI) already does.
//
// The counters a permanent enters with are part of its entry (CR 122.6), so their
// notice waits with it: a watcher entering at the same time sees them (Cursed Wombat
// returned together with a creature that enters with +1/+1 counters). Outside a batch
// the notice of an as-enters copy waits as well, until its Clone body has made it the
// copy (CR 707.5): "counters are put on a creature you control" judges Cursed Mirror
// as the creature it entered as. That notice is checked just before the entry is.
func (e *Engine) holdEntryCheck(ev *events.Event, lki *state.Object) bool {
	if e.entryFlushing {
		return false
	}
	notice := entryCounterNotice(ev)
	if !e.zoneBatchOpen {
		if entersBattlefield(ev) && e.entryNoticeHeld(ev.Obj) {
			e.flushHeldEntries()
		}
		if !notice || e.cloneRiderTemplate(ev.Obj) == nil {
			return false
		}
	} else if !notice && !entersBattlefield(ev) {
		return false
	}
	var held *state.Object
	if lki != nil && !lki.IsToken {
		cp := lki.CloneDeep()
		held = &cp
	}
	h := heldEntryCheck{ev: *ev, lki: held}
	if notice {
		h.adder, _ = e.inFlightCounterAdder()
	}
	e.entryHeld = append(e.entryHeld, h)
	return true
}

// entryNoticeHeld reports whether the counters id entered with still wait for
// their check.
func (e *Engine) entryNoticeHeld(id state.ObjID) bool {
	for i := range e.entryHeld {
		if e.entryHeld[i].ev.Obj == id && entryCounterNotice(&e.entryHeld[i].ev) {
			return true
		}
	}
	return false
}

// flushHeldEntries runs every held entry check, in emit order, against the
// board as it stands after the batch's last entry (CR 603.6a: "all
// permanents on the battlefield (including the newcomers) are checked").
// closeZoneBatch calls it while the outermost bracket is still open, so a
// Mode$ ChangesZoneAll line still latches once for the batch. The counters the
// batch's permanents entered with are checked first, as a lone entrant's are.
func (e *Engine) flushHeldEntries() {
	held := e.entryHeld
	e.entryHeld = nil
	saved, savedFloor := e.entryFlushing, e.entryFlushFloor
	e.entryFlushing = true
	e.entryFlushFloor = 0
	for i := range held {
		if o := e.G.Obj(held[i].ev.Obj); o != nil && o.Zone == state.ZBattlefield && (e.entryFlushFloor == 0 || o.Timestamp < e.entryFlushFloor) {
			e.entryFlushFloor = o.Timestamp
		}
	}
	for i := range held {
		if entryCounterNotice(&held[i].ev) {
			saved := e.SetCounterAdder(held[i].adder)
			e.checkTriggers(&held[i].ev, held[i].lki, 0, 0, false)
			e.SetCounterAdder(saved)
		}
	}
	for i := range held {
		if !entryCounterNotice(&held[i].ev) {
			e.checkTriggers(&held[i].ev, held[i].lki, 0, 0, false)
		}
	}
	e.entryFlushing, e.entryFlushFloor = saved, savedFloor
}

// entryBatchFloor is the lowest battlefield timestamp among the permanents the
// open zone batch has put onto the battlefield so far, 0 when there is none.
// They enter at the same time as the batch's next entrant, although the kernel
// folds them one by one, so what CR 614.12 judges against the battlefield before
// that entry must not see a permanent stamped at or above the floor: neither as
// the source of a replacement effect, nor as a setter of land types, nor as
// something an entrant's counters or conditions count.
func (e *Engine) entryBatchFloor() uint32 {
	if e.entryFlushing {
		return 0
	}
	floor := uint32(0)
	for i := range e.entryHeld {
		if entryCounterNotice(&e.entryHeld[i].ev) {
			continue // its entry is held apart, once it is complete
		}
		o := e.G.Obj(e.entryHeld[i].ev.Obj)
		if o != nil && o.Zone == state.ZBattlefield && (floor == 0 || o.Timestamp < floor) {
			floor = o.Timestamp
		}
	}
	return floor
}

// entersBeside reports whether id is a permanent the open zone batch has already
// put onto the battlefield (entryBatchFloor).
func (e *Engine) entersBeside(id state.ObjID) bool {
	if len(e.entryHeld) == 0 {
		return false
	}
	o := e.G.Obj(id)
	floor := e.entryBatchFloor()
	return floor != 0 && o != nil && o.Zone == state.ZBattlefield && o.Timestamp >= floor
}

// entryBatchPeers lists the permanents entersBeside names, nil for an event that
// is no battlefield entry.
func (e *Engine) entryBatchPeers(ev *events.Event) []state.ObjID {
	if len(e.entryHeld) == 0 || !entersBattlefield(ev) {
		return nil
	}
	floor := e.entryBatchFloor()
	if floor == 0 {
		return nil
	}
	var peers []state.ObjID
	for _, p := range e.G.AliveFrom(0) {
		for _, id := range e.G.Zone(state.ZBattlefield, p) {
			if o := e.G.Obj(id); o != nil && id != ev.Obj && o.Timestamp >= floor {
				peers = append(peers, id)
			}
		}
	}
	return peers
}

// openEntryView makes active() leave out the continuous effects of the permanents
// that entered beside ev's entrant, while that entry's replacements are found and
// applied: the entrant is judged as it would exist without them (CR 614.12;
// Yavimaya fetched beside a check land makes nothing a Forest yet). The entrant's
// own effects stay. It reports whether closeEntryView must follow, and does nothing
// when no such effect exists.
func (e *Engine) openEntryView(ev *events.Event) bool {
	if len(e.entryHeld) == 0 || e.entryView || e.entryFlushing || !entersBattlefield(ev) {
		return false
	}
	for _, ce := range e.active() {
		if ce.Source != ev.Obj && e.entersBeside(ce.Source) {
			e.entryView, e.entryViewObj = true, ev.Obj
			e.entryViewTables()
			return true
		}
	}
	return false
}

func (e *Engine) closeEntryView() {
	e.entryView, e.entryViewObj = false, 0
	e.entryViewTables()
}

// entryViewTables publishes the derived names and types again after an entry view
// opened or closed: no list or table built for the other view serves this one.
func (e *Engine) entryViewTables() {
	e.continuousVersion++
	e.refreshRenames()
	e.refreshDerivedTypes()
}

// entryViewDrop removes from the list active() is assembling the effects an open
// entry view leaves out.
func (e *Engine) entryViewDrop(src []*ContinuousEffect) []*ContinuousEffect {
	if !e.entryView {
		return src
	}
	return slices.DeleteFunc(src, e.entryViewHides)
}

// entryViewHides reports whether the open entry view leaves ce out. continuousLive
// asks it too, so the checks that read the registered effects without active()'s
// list (anyLayer4Active) agree with that list.
func (e *Engine) entryViewHides(ce *ContinuousEffect) bool {
	return ce.Source != e.entryViewObj && e.entersBeside(ce.Source)
}
