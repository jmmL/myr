package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Permanents that enter at the same time enter one after another in the kernel.
// What CR 614.12 judges against the battlefield as it was before the event must
// leave the ones already moved out: they are neither the source of a replacement
// effect for a later entrant, nor a setter of its land types, nor counted by its
// enters-with counters and conditions, nor there to be copied as it enters
// (CR 614.12a). genState.entFloor is the entry stamp of the first of them; every
// permanent stamped at or above it entered in the same event (gorge
// Engine.entryBatchFloor).

// DebugEnterTogetherSeen is the mutation switch: a later entrant sees the
// permanents that entered before it in the same event.
var DebugEnterTogetherSeen bool

// joinEntryBatch notes sl, just entered as part of a group, first when it is the
// group's first.
func (s *State) joinEntryBatch(sl Slot, first bool) {
	if (first || s.g.entFloor == 0) && !DebugEnterTogetherSeen {
		s.g.entFloor = s.perms[sl].ts
	}
}

// endEntryBatch closes the group once every permanent of it has entered and
// answered its as-enters questions (Banner of Kinship counts after its choice).
func (s *State) endEntryBatch() {
	if s.g.nask == 0 && s.g.held == 0 {
		s.g.entFloor = 0
	}
}

// waitingBatch is an entry batch suspended on a choice: its held enters checks
// and its floor.
type waitingBatch struct {
	held  uint8
	floor uint16
}

// keepBatch notes a waiting entry batch before something leaves the battlefield
// while it waits (Devour's sacrifice): the departure's own frame reuses held and
// would drop it.
func (s *State) keepBatch() waitingBatch {
	if s.g.held == 0 || s.g.entFloor == 0 {
		return waitingBatch{}
	}
	b := waitingBatch{s.g.held, s.g.entFloor}
	s.g.held = 0 // the departure's frame opens empty: these entrants aren't its own (holdEntries)
	return b
}

// restoreBatch puts keepBatch's batch back.
func (s *State) restoreBatch(b waitingBatch) {
	if b.held != 0 {
		s.g.held |= b.held
		s.g.entFloor = b.floor
	}
}

// holdEntry holds sl's enters check for the group's end (genState.held).
func (s *State) holdEntry(sl Slot) {
	first := s.g.held == 0
	s.g.held |= 1 << (s.perms[sl].ts & 7)
	s.joinEntryBatch(sl, first)
}

// entersBeside reports whether the permanent at sl entered earlier in the event
// that is still putting permanents onto the battlefield.
func (s *State) entersBeside(sl Slot) bool {
	return s.g.entFloor != 0 && s.perms[sl].ts >= s.g.entFloor
}

// hidEntrants is what hideEntryBatch took off the battlefield.
type hidEntrants struct{ occ, stat slotMask }

// hideEntryBatch takes the permanents entersBeside names off the battlefield's
// masks while the replacements of the next entrant are found and applied, and
// returns them for showEntryBatch. Their static abilities stop applying with them,
// also to what stays (Yavimaya fetched beside a check land makes no Forest yet);
// entrant's own still apply (CR 614.12). A nested call finds none left.
func (s *State) hideEntryBatch(k *prep, entrant Slot) (hid hidEntrants) {
	if s.g.entFloor == 0 {
		return hid
	}
	for m := s.occ; m.any(); m = m.rest() {
		if sl := m.first(); s.perms[sl].ts >= s.g.entFloor {
			hid.occ.set(sl)
			if sl != entrant && s.statM.has(sl) {
				hid.stat.set(sl)
			}
		}
	}
	if hid.stat.any() {
		s.statM = s.statM.andNot(hid.stat)
		s.tyCacheDrop()
		s.refreshTy(k) // while every slot is still there to be refreshed
	}
	for m := hid.occ; m.any(); m = m.rest() {
		sl := m.first()
		s.occ.clr(sl)
		s.ctrlM[s.perms[sl].ctrl].clr(sl)
	}
	return hid
}

// showEntryBatch puts hideEntryBatch's permanents back.
func (s *State) showEntryBatch(k *prep, hid hidEntrants) {
	for m := hid.occ; m.any(); m = m.rest() {
		sl := m.first()
		s.occ.set(sl)
		s.ctrlM[s.perms[sl].ctrl].set(sl)
	}
	if hid.stat.any() {
		s.statM = s.statM.or(hid.stat)
		s.tyCacheDrop()
		s.refreshTy(k)
	}
}

// carryEntries holds b's entrants for the ones the resolution still has to put
// onto the battlefield in the same event: the copy or token whose question it now
// asks, and those after it. closeEntries fires them all.
func (s *State) carryEntries(b *entBatch) {
	if b.n == 0 {
		return
	}
	if s.g.held == 0 {
		s.g.retTS = s.perms[b.sl[0]].ts - 1
	}
	s.holdBatch(b)
	b.n = 0
}

// closeEntries is fireOrHoldEntries for the last of an event's entrants: the
// carried ones' enters checks fire with b's, in entry order.
func (s *State) closeEntries(k *prep, b *entBatch) {
	if s.g.held == 0 || (s.g.inLoop || s.zoneLoopHeld()) && s.g.batchLatch&batchHeld != 0 {
		s.fireOrHoldEntries(k, b)
		return
	}
	s.carryEntries(b)
	s.fireHeld(k, s.g.retTS)
}

// copyParks reports whether the resolution has just posed a question about a token
// copy that waits outside every zone (parkCopy): its answer enters the copy.
func (s *State) copyParks() bool {
	const want = ofCopy | ofPending
	if s.res.ask != raGenTokChoice && s.res.ask != raGenEnchant && s.res.ask != raGenEntryOrder {
		return false
	}
	return s.res.lastTok != NoObj && s.objs[s.res.lastTok].of&want == want
}

// closeCopies ends one run of copy op in over the entrants b: copies that still
// wait for an answer, for the loop's later targets or for later owners enter in the
// same event (gorge effCopyPermanent's zone batch, CR 603.6a, 614.12).
func (s *State) closeCopies(k *prep, in *kop.Instr, b *entBatch) {
	framed := (s.g.inLoop || s.zoneLoopHeld()) && s.g.batchLatch&batchHeld != 0
	if !framed && (s.copyParks() || s.g.each.j != 0 || in.Op == kop.OpCopyAsTokenEx && uint16(in.B.N)&kop.CopyNonRemCtrl != 0) {
		s.carryEntries(b)
		return
	}
	s.closeEntries(k, b)
}

// closeTokens ends one replaced token of a creation decided token by token
// (tokOrd): the whole creation is one event, so its tokens wait for the last.
func (s *State) closeTokens(k *prep, b *entBatch) {
	framed := (s.g.inLoop || s.zoneLoopHeld()) && s.g.batchLatch&batchHeld != 0
	if !framed && s.g.tok.on && s.g.tok.left > 1 {
		s.carryEntries(b)
		return
	}
	s.closeEntries(k, b)
}
