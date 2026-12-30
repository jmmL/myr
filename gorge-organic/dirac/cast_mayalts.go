package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Several effects that each let a player cast one card without paying its mana
// cost, or for another cost (CR 118.9, 118.9a: only one applies, the caster's
// choice): Omniscience beside Primal Prayers, As Foretold beside another, a
// card's own alternative cost beside either. gorge lists one cast per effect,
// at its AltCostIndex (rules mayPlayAltCosts); the kernel marks each with its
// place in the same list (mayAltTgt), so a cast pays that effect's cost and
// spends that effect's turn. A lone effect keeps the marker it always had
// (0, zeroAltTgt, zeroAltFreeTgt). Cold: behind the permission walks.

const (
	mayAltFree   = iota // a hand cast without paying its mana cost (Omniscience)
	mayAltPriced        // a non-granting alternative (zeroAltStatic)
	mayAltLife          // a pay-life permission off the hand (Bolas's Citadel)
)

// mayAlt is one entry of the list.
type mayAlt struct {
	st   statSrc
	kind uint8
}

const (
	mayAltTgt0 = 0xc0 // entry i's target byte is mayAltTgt0 + i<<2, the low bits the two-alternative Kicker's (kickRouteTgt)
	mayAltMax  = 11
	mayAltEnd  = mayAltTgt0 + (mayAltMax+1)<<2
	// mayAltPlainTgt marks the permission's own free cast beside a pay-life one,
	// whose cast has the same mode and target 0.
	mayAltPlainTgt = mayAltTgt0 + mayAltMax<<2
)

func mayAltTgt(i int) uint8 { return uint8(mayAltTgt0 + i<<2) }

// FeatIsMayAltTgt is mayAltIndexed for the canonical form.
func FeatIsMayAltTgt(t uint8) bool { return mayAltIndexed(t) }

// mayAltIndexed reports whether target byte t is a marker of this file.
func mayAltIndexed(t uint8) bool { return t >= mayAltTgt0 && t < mayAltEnd }

// mayAlts lists the may-play alternatives for p's cast of o in gorge's order:
// the battlefield by seat and entry, then the effects'. Unlimited copies of
// one alternative add no choice and fold. A list past the marker's range
// stalls. Off the hand the non-granting entries stand beside a permission only.
func (s *State) mayAlts(k *prep, p uint8, o Obj, out *[mayAltMax]mayAlt) int {
	hand := s.objs[o].zone == kop.ZoneHand
	var ts [mayAltMax]uint64
	n, over := 0, false
	add := func(st statSrc, kind uint8) bool {
		key := uint64(1) << 63 // an effect's: after the battlefield
		if st.sl != NoSlot {
			key = uint64(s.perms[st.sl].ctrl)<<48 | uint64(s.perms[st.sl].ts)<<8 | uint64(abIndex(k, s.cardAt(st.sl), st.a))
		}
		for i := 0; i < n; i++ {
			a, b := &out[i].st.a.Static, &st.a.Static
			if kind == mayAltFree && kind == out[i].kind && st.sl == NoSlot && out[i].st.sl == NoSlot {
				return true // gorge joins the effects' free grants (mayPlayNoZoneFree)
			}
			if kind == mayAltLife || kind != out[i].kind || (a.StFlags|b.StFlags)&kop.StOncePerTurn != 0 ||
				(st.sl == NoSlot) != (out[i].st.sl == NoSlot) {
				continue
			}
			if (a.StFlags^b.StFlags)&(kop.StFreeOnly|kop.StMayPayLife|kop.StMayPayEnergy|kop.StMayPayEvidence) == 0 && a.A == b.A && a.B == b.B {
				if key < ts[i] {
					out[i].st, ts[i] = st, key
				}
				return true
			}
		}
		if n == mayAltMax {
			over = true
			return false
		}
		j := n
		for ; j > 0 && ts[j-1] > key; j-- {
			out[j], ts[j] = out[j-1], ts[j-1]
		}
		out[j], ts[j] = mayAlt{st, kind}, key
		n++
		return true
	}
	s.mayPlayStatics(k, p, o, func(st statSrc) bool {
		switch fl := st.a.Static.StFlags; {
		case hand && fl&kop.StWithoutManaCost != 0:
			return add(st, mayAltFree)
		case !hand && fl&kop.StMayPayLife != 0:
			return add(st, mayAltLife)
		}
		return true
	})
	if k.gen.anyZeroAlt {
		s.mayPlayStaticsOf(k, p, o, true, func(st statSrc) bool { return add(st, mayAltPriced) })
	}
	if over || hand && n+s.altCostsBefore(k, p, o, true) > 15 {
		s.capFull(StallZeroAltShared) // more casts of one card than the markers name
		return 0
	}
	// a fold keeps the earliest copy: restore the order
	for i := 1; i < n; i++ {
		for j := i; j > 0 && ts[j-1] > ts[j]; j-- {
			out[j], out[j-1], ts[j], ts[j-1] = out[j-1], out[j], ts[j-1], ts[j]
		}
	}
	return n
}

// mayAltMark is the target byte of entry i of o's n alternatives beside a
// plain cast that is free or not.
func (s *State) mayAltMark(k *prep, o Obj, m *mayAlt, i, n int, free bool) uint8 {
	own := s.objs[o].zone == kop.ZoneHand && k.gen.altFree != nil && k.gen.altFree[s.objs[o].card] != 0
	switch {
	case n > 1 || own || m.kind == mayAltLife && free:
		return mayAltTgt(i)
	case m.kind != mayAltPriced:
		return 0
	case free:
		return zeroAltFreeTgt
	}
	return zeroAltTgt
}

// mayAltPayable reports whether p can pay what entry m asks beside the spell's
// own costs: the life (CR 119.4), the energy or the evidence (CR 701.59a).
func (s *State) mayAltPayable(k *prep, p uint8, o Obj, m *mayAlt) bool {
	fl, a := m.st.a.Static.StFlags, int(m.st.a.Static.A)
	return m.kind == mayAltFree ||
		(fl&kop.StMayPayLife == 0 || s.payLifeOfferable(k, p, o)) &&
			(fl&kop.StMayPayEnergy == 0 || int(s.g.energy[SeatIx(p)]) >= a) &&
			(fl&kop.StMayPayEvidence == 0 || s.graveTotalMV(k, p) >= a)
}

// offerMayAlts offers o's alternatives of the kinds in want (bits 1<<kind)
// beside a plain cast that is free or not; flashOnly keeps those cast as though
// the spell had flash. A card two records name is offered once.
//
//go:noinline
func (s *State) offerMayAlts(k *prep, d *Decision, p uint8, o Obj, want uint8, free, sorc, flashOnly bool, av *avail) {
	var ms [mayAltMax]mayAlt
	n := s.mayAlts(k, p, o, &ms)
next:
	for i := range ms[:n] {
		m := &ms[i]
		flash := m.kind == mayAltPriced && m.st.a.Static.B == kop.MayAltFlash
		if want&(1<<m.kind) == 0 || flashOnly && !flash || !s.mayAltPayable(k, p, o, m) {
			continue
		}
		tgt := s.mayAltMark(k, o, m, i, n, free)
		for _, a := range d.Options[:d.N] {
			if a == MakeAction(AkCast, TCode(o), TCode(tgt), castMayPlay|castFree) { // code-ok: a cast marker
				continue next
			}
		}
		s.offerMarked(k, d, p, o, tgt, sorc || flash, m.kind == mayAltFree && s.mayPlayUnpriced(k, p, o, false, av), av)
	}
}

// offerMarked offers o's cast without its mana cost, marked tgt.
func (s *State) offerMarked(k *prep, d *Decision, p uint8, o Obj, tgt uint8, sorc, unpriced bool, av *avail) {
	n0 := int(d.N)
	s.offerPlay(k, d, p, o, castMayPlay|castFree, sorc, false, false, false, unpriced, av)
	s.markAltCast(k, d, n0, o, tgt)
}

// spendMayAlt charges the build of o's cast marked tgt what its alternative
// costs and spends that effect's turn. done: the cast needs no other
// permission (a hand cast, or one the effect itself permits).
//
//go:noinline
func (s *State) spendMayAlt(k *prep, o Obj, p, tgt uint8) (done bool) {
	var ms [mayAltMax]mayAlt
	n := s.mayAlts(k, p, o, &ms)
	i := int(tgt-mayAltTgt0) >> 2
	if !mayAltIndexed(tgt) {
		for i = 0; i < n && ms[i].kind != mayAltPriced; i++ {
		}
	}
	if i >= n {
		return false
	}
	st := &ms[i].st
	if st.a.Static.StFlags&kop.StOncePerTurn != 0 {
		u, ab, host := s.staticUseKey(k, *st)
		s.markUsedBy(u, ab, host)
		s.noteUsedMark()
	}
	if ms[i].kind != mayAltFree {
		if st.a.Static.StFlags&kop.StMayPayLife != 0 {
			s.bld().payLifeMV = true // the mana value in life (Demon of Fate's Design)
		}
		if st.a.Static.StFlags&kop.StMayPayEnergy != 0 {
			s.bld().payEnergy = uint8(st.a.Static.A) // Nissa, Worldsoul Speaker
		}
		if st.a.Static.StFlags&kop.StMayPayEvidence != 0 {
			s.bld().payEvidence = uint8(st.a.Static.A) // Conspiracy Unraveler
		}
	}
	return s.objs[o].zone == kop.ZoneHand || ms[i].kind == mayAltLife
}

// noteUsedMark records that this cast spent a once-per-turn effect's turn, for
// the reversal to give back (reverseCast).
func (s *State) noteUsedMark() {
	b := s.bld()
	b.usedTwo = b.bfl&bflUsedMark != 0
	b.bfl |= bflUsedMark
}

// mayPlainFree reports whether the permission p's cast of o goes through
// waives its mana cost: that permission is spent beside the alternative.
func (s *State) mayPlainFree(k *prep, p uint8, o Obj) bool {
	if k.gen.anyMayKind && s.mayKindAt(k, o, p, castMayPlay|castFree) >= 0 {
		return true
	}
	rest, _ := s.mayPlayParts(k, p, o)
	return rest.free
}

// FeatMayAltCast is gorge's AltCostIndex of the cast of o marked tgt among its
// may-play alternatives; ok is false for any other marker.
func (s *State) FeatMayAltCast(p uint8, o Obj, tgt uint8) (idx int, ok bool) {
	k := s.k()
	switch {
	case k.gen == nil || !mayAltIndexed(tgt):
		return 0, false
	case tgt == mayAltPlainTgt:
		return 0, true
	case s.objs[o].zone == kop.ZoneHand:
		idx = s.altCostsBefore(k, p, o, true)
	}
	return idx + int(tgt-mayAltTgt0)>>2 + 1, true
}
