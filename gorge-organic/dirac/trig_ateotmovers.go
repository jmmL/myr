package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// AtEOT$ on a ChangeZoneAll sweep onto the battlefield.
//
// gorge's effChangeZoneAll ends with scheduleAtEOT over the moved set: one
// next-end-step promise (sacrifice or exile) per object that moved. The
// kernel registers each entrant as it enters, through the sweep's MvEntryRiders
// hook (kop.EntryAtEOT in the instruction's A, decoded by sweepRidersOf), so
// the promise set is exactly the entrants.

// DebugAteotMoversSkip skips the sweep's per-entrant registration; the
// lockstep mutation test flips it and requires a divergence.
var DebugAteotMoversSkip bool

// entryAtEOT registers the sweep's next-end-step promise on entrant o. A
// sacrifice over several entrants is one delayed triggered ability naming all
// of them (gorge scheduleAtEOTGroup, CR 603.7): later is true for every
// entrant after the first, which joins the first one's trigger.
func (s *State) entryAtEOT(r *sweepRiders, o Obj, later bool) {
	if !r.eot || DebugAteotMoversSkip {
		return
	}
	if later && !r.eotExile && s.sacAtEndJoin(o, dlyUntracked) {
		return
	}
	s.atEOTRider(o, r.eotExile)
}

// decodeEntryAtEOT reads the AtEOT bits out of a sweep's A and returns the
// counter word without them.
func decodeEntryAtEOT(a int16) (word uint16, eot, exile bool) {
	w := uint16(a)
	return w &^ (kop.EntryAtEOT | kop.EntryAtEOTExile), w&kop.EntryAtEOT != 0, w&kop.EntryAtEOTExile != 0
}

// opSacUntracked is the stack entry's trigAmt for a fired dlyUntracked
// record (kernel-internal, beside opLeaveReturn; never in an op dispatch).
const opSacUntracked = 231

// opSacAnyCtrl is the act and trigAmt of AtEOT$ SacrificeCtrl's record, "its
// controller sacrifices it at the beginning of the next end step" (Celestial
// Sword): resolveSacUntracked whoever controls the permanent by then
// (kernel-internal, beside opBlitzDraw; never in an op dispatch).
const opSacAnyCtrl = 234

// delayedAmt is the action a fired next-end-step record is enqueued with.
// A token's own trigger sacrifices it only for the trigger's controller too
// (CR 701.21a); evoke's and the Ring's, "its controller sacrifices it", don't.
func delayedAmt(d delayed) int16 {
	if d.when == dlyUntracked && d.act != opSacAnyCtrl || d.ownTrig() {
		return opSacUntracked
	}
	return int16(d.act)
}

// resolveSacUntracked resolves an AtEOT$ Sacrifice promise (gorge's
// __kwEncoreSacrifice, __kwEncoreSacrificeGroup and __kwBlitzSacrifice bodies)
// on the permanent it was made for and the group's followers. "Sacrifice it"
// names that permanent: a card that left the battlefield and returned is a new
// object and stays (CR 400.7, 603.7c), and so does one another player controls
// by now, since the trigger's controller can't sacrifice it (CR 701.21a). The
// record is untracked only in that the trigger still goes on the stack, over
// a permanent that left, and does nothing there.
func (s *State) resolveSacUntracked(k *prep, e *stackEntry) {
	head := dlyRef(e.obj, e.trigObj)
	ob := &s.objs[head]
	var hit slotMask
	if ob.ver == e.srcVer && ob.zone == kop.ZoneBattlefield && !s.sacBlocked(k, ob.slot) &&
		(e.trigAmt == opSacAnyCtrl || s.perms[ob.slot].ctrl == e.ctrl) {
		hit = hit.with(ob.slot)
	}
	s.sacAtEndFollowers(k, head, hit)
}

// staleOrdered: a next-end-step action whose gorge body is incarnation-
// tracked (__kwWarpExile, __kwUnearth, __kwAtEOTDestroy; AtEOT$ Exile reuses
// the warp body, OpExile). Registered over a permanent that has since left,
// it still takes part in the end step's trigger order, is put on the stack and
// resolves doing nothing (CR 603.7, resolveDelayed's version check).
func staleOrdered(op kop.Op) bool {
	return op == opDashReturn || op == kop.OpWarpExile || op == kop.OpUnearth || op == kop.OpDestroy || op == kop.OpExile
}
