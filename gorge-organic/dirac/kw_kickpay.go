package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// What a cast an effect makes can pay for its kicker (CR 601.2f-h; gorge
// engine/rules/kicked_pay.go): the pool, every source the cast's mana window
// activates, at most one creature sacrificed for mana (Phyrexian Tower), and
// the permanents that convoke, improvise or delve for part of the total.

// playKickPays reports whether the caster of the spell being built can pay cost.
func (s *State) playKickPays(k *prep, cost *kop.ManaCost) bool {
	if s.playKickCreditsPay(k, *cost, NoSlot, false) {
		return true
	}
	p := s.bld().e.ctrl
	for b := s.playKickSacs(k, p); b.any(); b = b.rest() {
		f := k.tapXAbOf(s.cardAt(b.first())).Cost.Filter
		for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
			if v := m.first(); s.matchPerm(k, f, v, p, b.first()) && s.playKickCreditsPay(k, *cost, v, true) {
				return true
			}
		}
	}
	if !s.planFees() {
		return false
	}
	_, ok := s.tapFitBuild(k, *cost, slotMask{}) // with creatures kept back for their mana (kw_convokefit.go)
	return ok
}

// playKickSacs are p's live sources that sacrifice another permanent for mana.
func (s *State) playKickSacs(k *prep, p uint8) slotMask {
	if !k.tapMana {
		return slotMask{}
	}
	m := s.scriptTapXModelled(k, p)
	for b := m; b.any(); b = b.rest() {
		if k.tapXAbOf(s.cardAt(b.first())).Cost.Flags&kop.CostSac == 0 {
			m.clr(b.first())
		}
	}
	return m
}

// DebugNoFreeRaiseSac pays a free cast's tax without a sacrifice the window's walk does not reach (mutation tests).
var DebugNoFreeRaiseSac bool

// freeRaiseOwed reports whether e is a spell cast without paying its mana cost that a tax may still charge for (CR 118.9d, 601.2f).
// It is paid like a kicker: two Charitable Levys' {2} by Phyrexian Tower's {B}{B}, where the window's walk takes the Tower's {C}.
func (s *State) freeRaiseOwed(k *prep, e *stackEntry) bool {
	return !DebugNoFreeRaiseSac && e.kind == seSpell && e.flags&sfFree != 0 && s.freeOwes(k)
}

// playKickSacTap sacrifices a creature for mana when only that pays the kicker
// (playKickPays): the window's own walk taps Phyrexian Tower for {C}, and the
// play surface has no action that chooses otherwise. It reports whether it asks
// which creature.
func (s *State) playKickSacTap(k *prep, cost *kop.ManaCost) bool {
	p := s.bld().e.ctrl
	sacs := s.playKickSacs(k, p)
	if s.playKickDouble(k, cost) {
		return false
	}
	if !sacs.any() || s.playKickCreditsPay(k, *cost, NoSlot, false) || s.playKickWalkKeeps(k, cost) {
		return false
	}
	src := sacs.first()
	m := s.playKickVictims(k, cost, src)
	switch m.count() {
	case 0:
		return false // no sacrifice pays it: the window's walk does, or the cast is reversed with nothing sacrificed
	case 1:
	default:
		if s.castWinTapPause(src, s.windowTapXCol(k, p, cost, src, false, true)) {
			return true // (castWinTapOptions lists m)
		}
	}
	s.playKickSacDo(k, cost, m.first(), src)
	s.playKickDouble(k, cost)
	return false
}

// playKickWalkKeeps reports whether the window's own walk pays cost and no permanent leaves for it. It taps sources that
// playKickCreditsPay does not price (Bloom Tender's one mana of each colour).
func (s *State) playKickWalkKeeps(k *prep, cost *kop.ManaCost) bool {
	e, c := &s.bld().e, *cost
	anyColor := s.bld().bfl&bflAnyColor != 0
	w := s.fork()
	defer s.unfork()
	pays, _ := w.windowTapUseful(k, e.ctrl, &c, &c, e.flags&sfAnyMana == 0 && !anyColor, anyColor, s.bld().pipN == 0, false)
	return pays && w.ctrlM[SeatIx(e.ctrl)] == s.ctrlM[SeatIx(e.ctrl)]
}

// playKickDouble pays cost by a plan in which an Eldrazi Spawn may tap for a colour and then be sacrificed (tapFitPlan). The window's
// own walk does one of the two, and pays where it keeps more permanents.
func (s *State) playKickDouble(k *prep, cost *kop.ManaCost) bool {
	e := &s.bld().e
	p := e.ctrl
	if !s.planFees() || !s.tapsThenSacs(k, p).any() {
		return false
	}
	anyColor := s.bld().bfl&bflAnyColor != 0
	w, c := s.fork(), *cost
	walks, _ := w.windowTapUseful(k, p, &c, &c, e.flags&sfAnyMana == 0 && !anyColor, anyColor, s.bld().pipN == 0, false)
	keeps := w.ctrlM[SeatIx(p)].count()
	s.unfork()
	t := s.fork()
	defer s.unfork()
	if !t.tapFitOnce(k, &t.bld().e, cost, s.convokeHidden(), anyColor, NoSlot, NoSlot, -1) || walks && t.ctrlM[SeatIx(p)].count() < keeps {
		return false
	}
	s.CopyFrom(t)
	return true
}

// playKickVictims are the permanents whose sacrifice to src completes the payment of cost, some only by their own mana first
// (CR 605.3a).
func (s *State) playKickVictims(k *prep, cost *kop.ManaCost, src Slot) (out slotMask) {
	var cs [MaxPerm]Slot
	for _, v := range cs[:s.tapXCands(k, s.bld().e.ctrl, src, &cs)] {
		t := s.fork()
		if t.playKickSacDo(k, cost, v, src) {
			out.set(v)
		}
		s.unfork()
	}
	return out
}

// playKickSacDo sacrifices the permanent at v to src and reports whether cost can then be paid: from the pool and the other sources,
// else with v's own mana as well, everything tapped for cost here.
func (s *State) playKickSacDo(k *prep, cost *kop.ManaCost, v, src Slot) bool {
	e := &s.bld().e
	if s.playKickVictimPays(k, *cost, v, true, false) {
		s.tapXDo(k, e.ctrl, tapXStep{sl: src, cand: v, cand2: NoSlot, col: s.windowTapXCol(k, e.ctrl, cost, src, false, true)})
		return true
	}
	return s.planFees() && s.tapFitVictim(k, e, cost, s.convokeHidden(), s.bld().bfl&bflAnyColor != 0, v, src)
}

// playKickAsked is the creatures playKickSacTap asks to choose from, none when the window's pick is another one.
func (s *State) playKickAsked(k *prep) slotMask {
	e := &s.bld().e
	if e.flags&(sfFree|sfKicked) != sfFree|sfKicked && !s.freeRaiseOwed(k, e) || s.bld().stage != bsPay || !s.offerAll(e.ctrl) || !s.playKickSacs(k, e.ctrl).has(s.g.winSrc) {
		return slotMask{}
	}
	cost := s.buildCost(k)
	return s.playKickVictims(k, &cost, s.g.winSrc)
}

// playKickCreditsPay is playKickPays with the permanent at victim sacrificed for
// mana when sac: it may tap first, but neither convokes nor makes mana by its
// own sacrifice. A permanent that makes no mana always convokes; a source taps
// for the one or the other, so those join in battlefield order.
func (s *State) playKickCreditsPay(k *prep, cost kop.ManaCost, victim Slot, sac bool) bool {
	return s.playKickVictimPays(k, cost, victim, sac, true)
}

// playKickVictimPays is playKickCreditsPay; own: the victim may tap for its own mana first.
func (s *State) playKickVictimPays(k *prep, cost kop.ManaCost, victim Slot, sac, own bool) bool {
	e := &s.bld().e
	p := SeatIx(e.ctrl)
	fromHand := s.castFromHandBy(e, e.ctrl)
	delve := s.delveOfferCredit(k, p, e.card, e.obj, fromHand, kop.ManaCost{Generic: 255}).Generic
	delve = 255 - delve
	var out slotMask // the sources not left to tap for mana
	if sac && (!own || s.sacSelfMana(k, victim)) {
		out = out.with(victim)
	}
	if s.playKickSourcesPay(k, cost, delve, out, sac) {
		return true
	}
	convoke, improvise := false, false
	if k.gen != nil && k.gen.anyConvoke {
		convoke, improvise = s.hasConvoke(k, p, e.card, e.obj, fromHand), s.isImprovise(k, p, e.card, e.obj, fromHand)
	}
	if !convoke && !improvise {
		return false
	}
	var ord [MaxPerm]Slot
	n := s.battlefieldOrder(p, s.ctrlM[p].and(s.occ), ord[:], 0)
	for _, sources := range [2]bool{false, true} {
		for _, sl := range ord[:n] {
			if sac && sl == victim || (s.canTapForMana(k, sl) || s.canSacOnlyNowAt(k, sl)) != sources || !s.playKickTap(k, sl, &cost, convoke, improvise) || !sources {
				continue
			}
			out = out.with(sl)
			if s.playKickSourcesPay(k, cost, delve, out, sac) {
				return true
			}
		}
		if !sources && s.playKickSourcesPay(k, cost, delve, out, sac) {
			return true
		}
	}
	return false
}

// playKickTap takes from cost what tapping the permanent at sl for convoke or
// improvise pays: an owed pip of the creature's colour, else {1} (CR 702.51a,
// 702.126a). It reports whether that is anything.
func (s *State) playKickTap(k *prep, sl Slot, cost *kop.ManaCost, convoke, improvise bool) bool {
	convoke = convoke && s.tapPayCand(k, sl, false)
	if convoke {
		col := s.colorsAt(k, sl)
		for c := 0; c < 5; c++ {
			if cost.Pips[c] > 0 && col&(1<<c) != 0 {
				cost.Pips[c]--
				return true
			}
		}
	}
	if cost.Generic == 0 || !convoke && !(improvise && s.tapPayAskCand(k, sl, true)) {
		return false
	}
	cost.Generic--
	return true
}

// playKickSourcesPay reports whether the pool and the sources outside out pay
// cost less delve generic, those that sacrifice another permanent only when sac.
func (s *State) playKickSourcesPay(k *prep, cost kop.ManaCost, delve uint8, out slotMask, sac bool) bool {
	e := &s.bld().e
	p := SeatIx(e.ctrl)
	cost.Generic -= min(cost.Generic, delve)
	var av avail
	mode := s.g.availX
	if k.painMana {
		s.g.availX |= availWinCol // damage that would be lethal does not stop a tap (availCastWindowFor)
	}
	s.availForExcluding(k, p, &av, out)
	s.g.availX = mode
	if s.rbAny(p) {
		s.restrAvail(k, p, e.card, s.payDescNow(NoObj).og, &av)
	}
	for b := s.scriptDeferred(k, p).andNot(out); b.any(); b = b.rest() {
		av.addUnits(s.deferMask(k, b.first()), 1) // Pyromancer's Goggles (addDeferredUnits)
	}
	if k.ctrMana {
		s.playKickCtr(k, p, &av, out)
	}
	if k.tapMana {
		s.playKickTapX(k, p, &av, sac)
	}
	return av.affords(&cost, pipMaskOf(&cost), 0) || k.restrSrc && s.restrSrcAffords(k, p, s.payDescNow(NoObj), &cost, &av, NoSlot, 0) ||
		k.gen != nil && k.gen.anyFilt && s.faceReachable(k, p, &av, &cost, 0)
}

// playKickTapX is availTapX with one sacrifice-another source counted when sac,
// for that ability's mana alone: it taps once, and playKickPays has tried its
// plain ability already (Phyrexian Tower's {B}{B} pays no {C}).
func (s *State) playKickTapX(k *prep, p uint8, av *avail, sac bool) {
	sacs := s.playKickSacs(k, p)
	for b := s.scriptTapXModelled(k, p); b.any(); b = b.rest() {
		sl := b.first()
		ab := k.tapXAbOf(s.cardAt(sl))
		if sacs.has(sl) {
			if !sac {
				continue
			}
			sac = false
			if c := s.cardAt(sl); ab.Cost.Flags&kop.CostTap != 0 && k.tapXSecond(c) && !kop.SacReflManaAb(ab) && s.canTapForMana(k, sl) {
				pc := &k.cards[c]
				if k.gen != nil {
					pc = s.manaPCGen(k, sl) // as joinTapXSecond
				}
				av.takeWide(s.srcMaskAt(pc, sl), uint16(max(pc.manaN, 1)))
				s.addTapX(k, p, sl, ab, av, false)
				continue
			}
		}
		s.addTapX(k, p, sl, ab, av, true)
	}
}

// playKickCtr widens av by what p's sources outside out make for energy (Solar
// Transformer) or for counters of their own (Ramos, Dragon Engine).
func (s *State) playKickCtr(k *prep, p uint8, av *avail, out slotMask) {
	held := s.ctrlM[p]
	s.ctrlM[p] = held.andNot(out)
	s.widenEnergyUnits(k, p, av, max(int(s.g.energy[p])-int(s.bld().payEnergy), 0)) // the cast's own energy is spoken for (CR 601.2g-h)
	for b := s.scriptCtr(k, p); b.any(); b = b.rest() {
		c := s.cardAt(b.first())
		if a := k.ctrAbOf(c); (a.ManaEach || kop.CtrRemoveManaAb(a)) && !k.ctrSecond(c) {
			addCtrUnits(av, a)
		}
	}
	s.ctrlM[p] = held
}
