package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A copy token's own "At the beginning of the end step, sacrifice this token"
// (CopyPermanent | AtEOTTrig$ Sacrifice) is a triggered ability of the token
// (CR 707.2 copiable value; gorge trigger_granted.go
// checkGrantedAtEOTTriggers -> queueTrigger), so a Panharmonicon static whose
// filter matches the token makes it trigger an additional time (CR 603.2d;
// gorge statics_echo.go queueTriggerLimited). The kernel records it as a
// delayed record whose creator is the token itself; fireDelayed echoes it like
// a keyword trigger of the token's slot (panharmKeyword's shape). An AtEOT$
// rider is a delayed trigger sourced on its creator and is never echoed.

// ownTrig reports whether delayed record d is a copy token's own AtEOTTrig$
// sacrifice trigger (the only record whose creator is its affected object).
func (d *delayed) ownTrig() bool {
	return d.creator == d.obj && d.obj != NoObj && d.act == uint8(kop.OpSacrifice) && d.when == 0
}

// ownTrigOf reports whether the permanent o, or the one it was when it left
// the battlefield, has a copy token's own AtEOTTrig$ trigger. It is part of the
// token's copiable values, so a copy of o has it too (CR 707.2, 707.3; gorge
// state.Object.AtEOTTrigBody).
func (s *State) ownTrigOf(o Obj) bool {
	if o == NoObj || s.objs[o].of&ofToken == 0 {
		return false
	}
	for i := 0; i < int(s.ndly); i++ {
		// the record holds the object: a departed token's id is not reused
		// while it stands (zone_objreuse.go heldReferenced)
		if d := &s.dly[i]; d.obj == o && d.ownTrig() {
			return true
		}
	}
	return false
}

// ownTrigAdd gives the token t of the resolving entry the AtEOTTrig$ trigger
// (ownTrigLive reads its controller anew each end step).
func (s *State) ownTrigAdd(t Obj) {
	if s.ndly >= MaxDelayed {
		s.capFull(StallDelayed)
		return
	}
	s.dly[s.ndly] = delayed{act: uint8(kop.OpSacrifice), ctrl: s.res.e.ctrl, obj: t, ver: objWord(s.objs[t].ver), creator: t}
	s.ndly++
}

// ownTrigLive reads the token of own-trigger record d as the end step begins:
// its controller now is the trigger's (CR 603.3a), and a token that has lost
// all abilities has no trigger (CR 613.1f). stays is false once the token has
// left the battlefield.
func (s *State) ownTrigLive(k *prep, d *delayed) (fires, stays bool) {
	ob := &s.objs[d.obj]
	if objWord(ob.ver) == d.ver && (ob.zone == kop.ZonePhased || ob.zone == kop.ZonePhasedInd) {
		return false, true // (CR 702.26b)
	}
	if ob.zone != kop.ZoneBattlefield || objWord(ob.ver) != d.ver {
		return false, false
	}
	d.ctrl = s.perms[ob.slot].ctrl
	_, lost := s.lossAt(k, ob.slot)
	return !lost, true
}

// echoOwnDelayed echoes the pending entry at index m, just enqueued for
// delayed record d, once per matching Panharmonicon static when d is the
// token's own trigger and the token is still the same battlefield permanent.
func (s *State) echoOwnDelayed(k *prep, d *delayed, m uint16) {
	if !d.ownTrig() || k.gen == nil || !k.gen.anyPanharm || s.npend <= m {
		return
	}
	ob := &s.objs[d.obj]
	if ob.zone != kop.ZoneBattlefield || objWord(ob.ver) != d.ver {
		return
	}
	sl := ob.slot
	if sl == NoSlot || !s.occ.has(sl) || s.perms[sl].obj != d.obj {
		return
	}
	p := &s.perms[sl]
	s.panharmEcho(k, trigListener{obj: d.obj, sl: sl, ctrl: p.ctrl, card: s.cardAt(sl)}, kop.TrigPhase, NoObj, p.ctrl, m)
}
