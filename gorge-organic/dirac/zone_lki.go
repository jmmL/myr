package dirac

import (
	"unsafe"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// The shared last-known-information pool (CR 608.2h, 603.2h,
// 400.7). A snapshot of a permanent as it last existed on the battlefield is
// taken when a trigger is queued (enqueueLKI), when a cost sacrifices the
// source (payCosts) and when a targeted spell starts resolving (the target's
// last known P/T). Each holder -- a stack entry, a pending trigger, the
// build (b.e), the resolution (res.e) and a delayed program (dpLKI) --
// keeps a 1-byte index: 0 means "no snapshot", i >= 1 is record lk(i), in
// genState.lki or past lkiInline in coldArrays.lkiSpill.
//
// Reference counts are not maintained incrementally at every holder copy,
// shift and pop (a missed site would leak or free a live record). They are
// recomputed canonically by lkiSweep when a snapshot needs a record: a
// record's ref is the number of live holders (stack[:nstack], pend[:npend],
// b.e, res.e, dpLKI[:ndp], and a resolution or a spell set aside) naming it, and a record with ref 0 is free. So
// the pool's refcounts are a function of the holders, never of history.
// Identical snapshots of the same (obj, ver) share one record.
//
// Hash/projection stability: no hash (ViewHash, genViewHash, ObjHash) and
// no projection reads the pool or the holders' indices, so pool order and
// refcounts cannot make equal states hash differently. Readers only ever
// dereference an index, whose content is the snapshot itself.

// maxLKI is the LKI pool's records: as many as a holder's byte can name. The
// first lkiInline sit in genState and the rest in coldArrays.lkiSpill, which
// is empty until a game needs it (since 2026-12-27, when a board of Cat tokens
// from Ocelot Prides, each with its own enters trigger, filled 63).
const maxLKI = 255

// lkiInline is the pool's records in genState, at 36 B of State each on every
// pool. 63 before 2026-12-27; 63 since 2026-11-19, when random-policy
// four-seat Commander pods filled 31 in 2 of about 460 (a board of creatures
// dying together, each with its own trigger: 37 pending), and the subtype set
// moved to a cold region (coldLKISubs) so the larger pool cost 280 B, not
// 2 KB. 31 since 2026-11-03, past MaxPending's old 24: every trigger of a
// creature entering snapshots it, so twenty Cat tokens from Ajani, Caller of
// the Pride beside Mentor of the Meek took twenty.
const lkiInline = 24

// lkiSpillRec is one record past lkiInline, with the subtype set coldLKISubs
// keeps for the ones before it.
type lkiSpillRec struct {
	lkiRec
	subs kop.SubMask
}

// lkiSpillLen gives the spill n records, keeping the ones it has. The first
// allocation holds the whole pool, so a record's address never changes while
// the State plays on.
func (s *State) lkiSpillLen(n int) {
	if n > cap(s.cold.lkiSpill) {
		s.cold.lkiSpill = append(make([]lkiSpillRec, 0, maxLKI-lkiInline), s.cold.lkiSpill...)
	}
	s.cold.lkiSpill = s.cold.lkiSpill[:n]
}

// lkiSpillFrom copies src's spill.
//
//go:noinline
func (s *State) lkiSpillFrom(src *State) {
	s.lkiSpillLen(len(src.cold.lkiSpill))
	copy(s.cold.lkiSpill, src.cold.lkiSpill)
}

func lkiBytes(x []lkiSpillRec) []byte {
	return unsafe.Slice((*byte)(unsafe.Pointer(unsafe.SliceData(x))), len(x)*int(unsafe.Sizeof(lkiSpillRec{})))
}

// lkiN is the records the pool holds now, free ones included: lk(1..lkiN()).
func (s *State) lkiN() int { return lkiInline + len(s.cold.lkiSpill) }

// coldLKISubs is each inline LKI record's derived subtype set (lki[i]'s at [i]), for
// the Sacrificed$Valid Card/creature-type reads: the 192-bit mask is most of a
// record, and only a table that lowers such a read (genPrep.anySacSub) has
// the region.
var coldLKISubs = newCold[kop.SubMask]("lkiSubs", func(g *genPrep) int {
	if g.anySacSub {
		return lkiInline
	}
	return 0
})

// lkSubs is record index i's subtype set (empty for 0, or for a table
// without the region).
func (s *State) lkSubs(i uint8) kop.SubMask {
	if i > lkiInline {
		if n := int(i) - lkiInline; n <= len(s.cold.lkiSpill) {
			return s.cold.lkiSpill[n-1].subs
		}
		return kop.SubMask{}
	}
	if r := coldLKISubs.of(s); i != 0 && int(i) <= len(r) {
		return r[i-1]
	}
	return kop.SubMask{}
}

// lkiRec.bits (the byte that was faceDown): the snapshot's designations.
const (
	lkiFaceDown  uint8 = 1 << iota // CR 708.2: the snapshot was a face-down permanent
	lkiSuspected                   // CR 701.60b: the designation at the snapshot
	lkiTapped                      // CR 608.2h: "if it was tapped"
	lkiAttacking                   // CR 608.2h: "if it was attacking"
)

// lkiInfect (lkiRec.bits; bit 4 is zone_lkisource.go's lkiDepart): the
// snapshot had infect (infectAt; gorge lki.Infect, CR 113.7a), read by a
// departed DamageSource$ (act_damagefrom.go).
const lkiInfect uint8 = 1 << 5

// lkiWither (lkiRec.bits): the snapshot had wither (witherAt, printed over
// the whole pile or granted; gorge's lki.Wither, CR 113.7a), read by a
// departed ability source (kw_wither.go's srcWither): r.kw holds only a
// granted wither, never the printed CardDef.Wither.
const lkiWither uint8 = 1 << 6

// lkiCopy (lkiRec.bits): the snapshot was a copy of another card (ovCopy).
// A reflexive trigger minted by its source's own dies trigger reads the
// snapshot's power only when it was not (resolve.go VSelfPower N 1).
const lkiCopy uint8 = 1 << 7

// lkiRec is one snapshot: P/T, controller, every counter, and the derived
// (layered) types, colours and keywords (CR 608.2h in full).
//
// The fields run widest first, so the record has no interior padding (the
// object is two bytes): 36 bytes. The derived subtype set of the
// Sacrificed$Valid reads is beside the pool, in coldLKISubs (it was the
// record's first 24 bytes before 2026-11-19).
type lkiRec struct {
	kw     kop.KwMask
	power  int16
	tough  int16
	p1p1   uint16
	cn     [ctrSlots]uint16
	types  kop.TypeMask
	obj    Obj
	ver    uint8 // the object's ver when snapshot
	ref    uint8 // live holders at the last sweep (0 = free)
	ctrl   uint8
	ck     [ctrSlots]uint16
	col    kop.ColorMask
	bits   uint8 // lkiFaceDown / lkiSuspected; the byte faceDown used
	chosen uint8 // perm.chosen (gorge SpecContext.SourceChosenType: a sacrificed source's choice; act_choosetype.go)
	mv     uint8 // mana value, the copied card's on a copy (CR 707.2, 608.2h)
	bits2  uint8 // lki2Modified (the padding after mv; bits is full)
}

// lki2Modified (lkiRec.bits2): the snapshot was modified (CR 700.9: a
// counter, an Equipment, or an Aura its controller controls attached).
// Lethal Throwdown's "if the modified creature was sacrificed" reads it
// once the sacrifice has moved the creature (CR 608.2h; gorge
// SacrificedInfo.Modified).
const lki2Modified uint8 = 1

var (
	noLKI   lkiRec               // index 0: no snapshot (read-only)
	goneLKI = lkiRec{obj: NoObj} // an index past the spill (read-only)
)

// lk is the record index i names: the zero record for 0, and one of no object
// where the spill has it no longer (nothing held it at the last sweep).
func (s *State) lk(i uint8) *lkiRec {
	if i == 0 {
		return &noLKI
	}
	if i <= lkiInline {
		return &s.g.lki[i-1]
	}
	return s.lkSpilled(i)
}

//go:noinline
func (s *State) lkSpilled(i uint8) *lkiRec {
	if n := int(i) - lkiInline; n <= len(s.cold.lkiSpill) {
		return &s.cold.lkiSpill[n-1].lkiRec
	}
	return &goneLKI
}

// lkiCounter is record index i's last known count of counter kind c.
func (s *State) lkiCounter(i uint8, c kop.CounterKind) int {
	l := s.lk(i)
	if c == kop.CtrP1P1 {
		return int(l.p1p1)
	}
	for i := range l.ck {
		if l.ck[i] != 0 && kop.CounterKind(l.ck[i]) == c {
			return int(l.cn[i])
		}
	}
	if i != 0 && s.g.nctrOver != 0 {
		for _, e := range s.ctrOverOf(l.obj, i) {
			if e.kind == uint16(c) {
				return int(e.n)
			}
		}
	}
	return 0
}

// snapLKI snapshots object o's battlefield characteristics and returns its
// pool index (0 when o is not on the battlefield, or the pool is full: the
// game stalls, StallLKI).
//
//go:noinline
func (s *State) snapLKI(o Obj) uint8 {
	if o == NoObj || int(o) >= MaxObj || s.k().gen == nil {
		return 0
	}
	ob := &s.objs[o]
	if ob.zone != kop.ZoneBattlefield {
		return 0
	}
	k := s.k()
	sl := ob.slot
	p := &s.perms[sl]
	pw, t := s.pt(k, sl)
	r := lkiRec{obj: o, ver: ob.ver, ctrl: p.ctrl, power: int16(pw), tough: int16(t), p1p1: p.p1,
		col: s.colorsAt(k, sl), types: s.typesAt(k, sl), kw: s.kw(k, sl), chosen: uint8(p.chosen), mv: uint8(s.mvPerm(k, sl))}
	if s.faceDown(k, sl) {
		r.bits |= lkiFaceDown
	}
	var subs kop.SubMask
	if k.gen != nil && k.gen.anySacSub {
		subs = s.lkiSubs(k, sl) // Sacrificed$Valid Card/creature-type reads
	}
	if k.gen != nil && k.gen.anySuspect && s.suspected(k, sl) {
		r.bits |= lkiSuspected
	}
	if p.flags&pfTapped != 0 {
		r.bits |= lkiTapped
	}
	if p.flags&pfAttacking != 0 {
		r.bits |= lkiAttacking
	}
	if k.gen.anyInfect && s.infectAt(k, sl) {
		r.bits |= lkiInfect
	}
	if k.gen.anyInfect && s.witherAt(k, sl) {
		r.bits |= lkiWither
	}
	if p.ovr.flags&ovCopy != 0 {
		r.bits |= lkiCopy
	}
	if k.gen.anySacModified && s.predModified(k, sl) {
		r.bits2 |= lki2Modified
	}
	for i := range p.ck {
		if p.cn[i] > 0 {
			r.ck[i], r.cn[i] = p.ck[i], p.cn[i]
		}
	}
	s.lkiSweep()
	free := -1
	for i := range s.lkiN() {
		q := s.lk(uint8(i + 1))
		if q.ref == 0 {
			if free < 0 {
				free = i
			}
			continue
		}
		if r.obj == q.obj && r.ver == q.ver && r.same(q) && subs == s.lkSubs(uint8(i+1)) && (s.g.nctrOver == 0 || s.ctrOverSnapSame(o, uint8(i+1))) {
			return uint8(i + 1)
		}
	}
	if free < 0 {
		if free = s.lkiN(); free == maxLKI {
			s.capFull(StallLKI)
			return 0
		}
		s.lkiSpillLen(free + 1 - lkiInline) // seat-ok: a record number
	}
	r.ref = 1
	*s.lk(uint8(free + 1)) = r
	if free >= lkiInline {
		s.cold.lkiSpill[free-lkiInline].subs = subs
	} else if cs := coldLKISubs.of(s); free < len(cs) {
		cs[free] = subs
	}
	if p.ck[ctrSlots-1] != 0 {
		s.ctrOverSnap(o, uint8(free+1))
	}
	return uint8(free + 1)
}

// DebugLKISubsPrinted is the mutation: the snapshot takes the printed subtypes.
var DebugLKISubsPrinted bool

// lkiSubs is sl's derived subtype set as the snapshot takes it: the view's
// layer-aware type line, a printed changeling's every table creature type,
// and only the subtypes an effect gives for a face-down permanent (CR 708.2).
// Only called when the table lowers a Sacrificed$Valid type read (genPrep.anySacSub).
func (s *State) lkiSubs(k *prep, sl Slot) kop.SubMask {
	if s.faceDown(k, sl) {
		// No printed subtype, but an effect can give one (CR 708.2): a
		// manifested creature with Omo's everything counter is every type.
		if k.gen == nil {
			return kop.SubMask{}
		}
		subs, all := s.subsGen(k, sl)
		if all {
			subs = subs.Or(k.gen.creatSub)
		}
		return subs
	}
	c := s.cardAt(sl)
	if _, subs, all, _, ok := s.FeatViewTypes(s.perms[sl].obj); ok {
		if all && k.gen != nil {
			subs = subs.Or(k.gen.creatSub)
		}
		return subs
	}
	subs := k.t.Cards[c].Subtypes
	all := k.t.Cards[c].AllCreatureTypes
	if k.gen != nil && !DebugLKISubsPrinted {
		// Every creature type from a copy exception (Dominion Infiltration's
		// token) or a static grant (Omo's everything counter) leaves the view
		// line unchanged, so FeatViewTypes does not report it.
		subs, all = s.subsGen(k, sl)
	}
	if all && k.gen != nil {
		subs = subs.Or(k.gen.creatSub)
	}
	return subs
}

// same: q holds r's snapshot (ref aside).
func (r *lkiRec) same(q *lkiRec) bool {
	return r.ctrl == q.ctrl && r.power == q.power && r.tough == q.tough && r.p1p1 == q.p1p1 &&
		r.cn == q.cn && r.ck == q.ck && r.col == q.col && r.types == q.types && r.kw == q.kw &&
		r.bits == q.bits && r.chosen == q.chosen && r.bits2 == q.bits2
}

// lkiSweep recomputes every record's reference count from the live holders, and
// drops the spill's records past the last one held.
func (s *State) lkiSweep() {
	g := &s.g
	for i := range g.lki {
		g.lki[i].ref = 0
	}
	for i := range s.cold.lkiSpill {
		s.cold.lkiSpill[i].ref = 0
	}
	for i := 0; i < int(s.sp); i++ {
		s.lkiHold(s.stack[i].li)
	}
	for i := 0; i < int(s.npend); i++ {
		s.lkiHold(s.pend[i].li)
	}
	for i := 0; i < int(g.ndp); i++ {
		s.lkiHold(g.dpLKI[i])
	}
	if s.buildLive() {
		s.lkiHold(s.bld().e.li) // a finished build only leaves stale bytes (finishBuild copied the entry, li included, to the stack)
	}
	s.lkiHold(s.res.e.li)
	s.lkiHold(uint8(s.g.tli & tliIdx)) // also while the resolution is set aside (raGenEnterAsk)
	s.lkiHold(g.outerLI)
	for i := range s.cold.copyHeld {
		s.lkiHold(s.cold.copyHeld[i].res.e.li)
	}
	for _, p := range s.drawParkRecord() {
		if p.on {
			s.lkiHold(p.outer.e.li)
		}
	}
	for at, r := range coldDeparted.of(s) {
		if r.e.li != 0 && s.departedNamed(at+1) {
			s.lkiHold(r.e.li) // a countered spell its copy triggers still read (copy_departed.go)
		}
	}
	s.srcDepartHold() // the departure snapshots of a live ability's source (zone_lkisource.go)
	if g.nctrOver != 0 {
		s.ctrOverSweep()
	}
	for n := len(s.cold.lkiSpill); n > 0 && s.cold.lkiSpill[n-1].ref == 0; n-- {
		s.cold.lkiSpill = s.cold.lkiSpill[:n-1]
	}
}

func (s *State) lkiHold(i uint8) {
	if i == 0 || int(i) > s.lkiN() {
		return
	}
	if r := s.lk(i); r.ref < 255 {
		r.ref++
	}
}

// objVer is o's ver (0 for NoObj).
func (s *State) objVer(o Obj) uint8 {
	if o >= MaxObj {
		return 0
	}
	return s.objs[o].ver
}

const (
	tliOn     = 0x8000 // res.tli: matchTargetLKI is reading the snapshot
	tliRemLKI = 0x4000 // the snapshot is a RememberLKI$ move's capture: a remembered read takes its controller (zone_rememberparams.go)
	tliIdx    = 0xFF   // the record index (1..maxLKI)
)

// snapResTarget: a resolving effect is about to move o off the battlefield;
// when o is one of the resolution's targets its last known information is
// held in g.tli for the rest of the resolution (CR 608.2h: Driftgloom
// Coyote's "if that creature had power 2 or less").
//
//go:noinline
func (s *State) snapResTarget(o Obj) {
	e := &s.res.e
	held := false
	for i := 0; i < len(e.tgt); i++ {
		if e.tgt[i] != TCode(o) {
			continue
		}
		s.snapTgtLeaveMV(s.k(), i, o) // value_tgtmv.go
		if held {
			continue // one object chosen for two targets
		}
		held = true
		if li := s.snapLKI(o); li != 0 {
			s.g.tli = uint16(li)
		}
	}
}

// movedTargetLKIRec is snapResTarget's snapshot of a target the resolution
// moved off the battlefield, independent of a RememberLKI$ flag: a copy
// source read as Defined$ Targeted (Fractured Identity's new script) needs
// the controller it had, while only a remembered read carries tliRemLKI.
// nil when no snapshot covers this object at its current version.
func (s *State) movedTargetLKIRec(o Obj) *lkiRec {
	if s.g.tli&tliIdx == 0 || o == NoObj || s.objs[o].zone == kop.ZoneBattlefield {
		return nil
	}
	l := s.lk(uint8(s.g.tli & tliIdx))
	if l.obj != o || s.objs[o].ver != l.ver+1 {
		return nil
	}
	return l
}

// matchTargetLKI matches a target the resolution moved off the battlefield
// as gorge does (conditionDefinedMet, targetCountersLKI): the card in its
// new zone; its power, toughness, tapped and attacking status are the last
// known ones (lkiPT, lkiStatusOK), every other characteristic is read live.
// ok is false when no snapshot covers o.
//
//go:noinline
func (s *State) matchTargetLKI(k *prep, f kop.FilterID, o Obj, ctrl uint8) (m, ok bool) {
	l := s.lk(uint8(s.g.tli & tliIdx))
	ob := &s.objs[o]
	if l.obj != o || ob.ver != l.ver+1 {
		return false, false
	}
	owner := ob.owner()
	if s.g.tli&tliRemLKI != 0 {
		owner = l.ctrl // a RememberLKI$ capture: "a creature you controlled" reads the last controller (CR 608.2h)
	}
	s.g.tli |= tliOn
	m = s.matchCardGen(k, f, ob.card, owner, ctrl, o)
	s.g.tli &^= tliOn
	return m, true
}

// lkiStatusOK reads a filter's tapped and attacking flags from g.tli's
// snapshot. Blocking is not captured: a moved target reads as not blocking.
//
//go:noinline
func (s *State) lkiStatusOK(fl *kop.Filter) bool {
	bits := s.lk(uint8(s.g.tli & tliIdx)).bits
	tapped, attacking := bits&lkiTapped != 0, bits&lkiAttacking != 0
	return (fl.Flags&kop.FTapped == 0 || tapped) && (fl.Flags&kop.FUntapped == 0 || !tapped) &&
		(fl.Flags&kop.FAttacking == 0 || attacking) && (fl.Flags&kop.FNotAttacking == 0 || !attacking) &&
		fl.Flags&kop.FBlocking == 0 && (fl.Flags&kop.FAttackingOrBlocking == 0 || attacking)
}

// lkiPT is the last known (layer-derived) P/T of g.tli's snapshot:
// gorge (CR 608.2h) reads a departed target's battlefield
// power/toughness, statics and counters alike, not the printed P/T plus
// counters.
//
//go:noinline
func (s *State) lkiPT() (int, int) {
	l := s.lk(uint8(s.g.tli & tliIdx))
	return int(l.power), int(l.tough)
}

// The record index fits a holder's byte, and tliIdx.
var _ = [1]struct{}{}[maxLKI>>8]

// lkiHoldOuter keeps record li, which the resolution about to be set aside
// names, while another program runs in its place; the caller puts the value it
// returns back into genState.outerLI afterwards. A program inside that one
// whose own entry names no record leaves the outer hold in place.
func (s *State) lkiHoldOuter(li uint8) (was uint8) {
	was = s.g.outerLI
	if li != 0 {
		s.g.outerLI = li
	}
	return was
}
