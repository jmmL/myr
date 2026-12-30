package dirac

import (
	"github.com/adams-shaun/gorge/dirac/kop"
)

// An either-or additional cost (Eaten Alive's "sacrifice a creature or pay
// {3}{B}") paid with Convoke or Improvise. The part is chosen before the taps
// are announced, and they pay it as they pay the printed cost (CR 601.2b,
// 601.2f, 702.51a, 702.126a).

// announcedTapsPay reports whether cost, the total of the cast being built with
// the part in question, is payable once the caster taps for Convoke or
// Improvise (gorge announcedTapsPay).
func (s *State) announcedTapsPay(k *prep, e *stackEntry, cost kop.ManaCost) bool {
	if k.gen == nil || !k.gen.anyConvoke || e.kind != seSpell || !s.tapPaysEntry(k, e) {
		return false
	}
	if s.tapsPayKeeping(k, e, cost, NoSlot) {
		return true
	}
	if !k.tapMana {
		return false
	}
	// Phyrexian Tower may need the one creature the taps would use
	var tried slotMask
	for b := s.scriptTapX(k, e.ctrl).and(s.occ); b.any(); b = b.rest() {
		if k.tapXAbOf(s.cardAt(b.first())).Cost.Flags&(kop.CostSac|kop.CostExileGrave) != kop.CostSac {
			continue
		}
		var cands [MaxPerm]Slot
		for _, x := range cands[:s.tapXCands(k, e.ctrl, b.first(), &cands)] {
			if x != b.first() && !tried.has(x) && s.tapsPayKeeping(k, e, cost, x) {
				return true
			}
			tried = tried.with(x)
		}
	}
	return false
}

// tapsPayKeeping is announcedTapsPay with the permanent at keep left untapped. A
// permanent with no mana ability always taps; one that has one is tapped or kept
// as a source, whichever pays (gorge tapsPayKeeping).
func (s *State) tapsPayKeeping(k *prep, e *stackEntry, cost kop.ManaCost, keep Slot) bool {
	fromHand := s.castFromHandBy(e, e.ctrl)
	si := SeatIx(e.ctrl)
	occ, held := s.occ, s.ctrlM[si]
	free := held.and(occ)
	if keep != NoSlot {
		free = free.without(keep)
	}
	var sources slotMask
	for m := free; m.any(); m = m.rest() {
		if sl := m.first(); s.canTapForMana(k, sl) || s.hasManaAbility(k, sl) {
			sources = sources.with(sl)
		}
	}
	// credit is cost less what the permanents of mask pay by tapping
	credit := func(cost kop.ManaCost, mask slotMask) (kop.ManaCost, slotMask) {
		s.occ = occ.and(mask)
		left, used := s.convokeCreditUsed(k, e.ctrl, e.card, e.obj, fromHand, cost)
		s.occ = occ
		return left, used
	}
	pays := func(cost kop.ManaCost, used slotMask) bool {
		s.ctrlM[si] = held.andNot(used)
		var av avail
		s.availForBuilt(k, e, &av)
		if k.tapMana {
			s.availTapX(k, e.ctrl, &av)
		}
		ok := av.affords(&cost, pipMaskOf(&cost), 0) || k.restrSrc && s.restrSrcAffords(k, e.ctrl, s.payDescNow(NoObj), &cost, &av, NoSlot, 0) ||
			k.gen.anyFilt && s.faceReachable(k, e.ctrl, &av, &cost, 0)
		s.ctrlM[si] = held
		return ok
	}
	cost, used := credit(cost, free.andNot(sources))
	if pays(cost, used) {
		return true
	}
	var list [6]Slot // each may double the search
	n := 0
	for m := sources; m.any() && n < len(list); m = m.rest() {
		if _, u := credit(cost, slotMask{}.with(m.first())); u.any() {
			list[n] = m.first()
			n++
		}
	}
	for pick := 1; pick < 1<<n; pick++ {
		var mask slotMask
		for i := 0; i < n; i++ {
			if pick>>i&1 != 0 {
				mask = mask.with(list[i])
			}
		}
		if left, u := credit(cost, mask); u == mask && pays(left, used.or(u)) {
			return true
		}
	}
	left, u := credit(cost, sources) // more sources than the search tries
	return n == len(list) && pays(left, used.or(u))
}

// altAddTapsOffer is altAddCastableFrom's second chance for p's plain or
// may-play cast: the taps credited over the whole total, the either-or part's mana
// included, which the credit against the printed cost cannot see (gorge
// taxedTapsCast over each part). printed is the cost before any credit;
// anyMana as altAddCastableFrom's.
func (s *State) altAddTapsOffer(k *prep, c CardID, p uint8, o Obj, printed kop.ManaCost, anyMana bool, av *avail) bool {
	cd := &k.t.Cards[c]
	if !cd.HasAltAdd || k.gen == nil || !k.gen.anyConvoke || !s.tapPays(k, p, c, o, s.objs[o].zone == kop.ZoneHand) {
		return false
	}
	for _, part := range [...]*kop.Cost{&cd.AltAddCost, &cd.AltAddCost2} {
		if *part == (kop.Cost{}) || !s.pickCostPayable(k, SeatIx(p), part, o) {
			continue
		}
		t := s.convokeCredit(k, p, c, o, s.adjustFit(k, av, p, c, o, addCost(printed, part.Mana), false))
		if anyMana {
			t = anyType(t)
		}
		if s.castAffordsR(k, p, c, s.restrOriginOfObj(o), &t, av) {
			return true
		}
	}
	return false
}

// DebugAltAddWithoutEach leaves Bloom Tender's mana out of an either-or part's price (mutation tests).
var DebugAltAddWithoutEach bool

// altAddEachPays reports whether an either-or part is payable with the mana of
// an each-colour source (Bloom Tender), which the census altAddPayable reads
// does not count (scriptGaps): the window's own walk is tried on a copy (CR
// 601.2g). Games played only (Config.OfferAll, PlanFees): gorge's part leaves it out.
func (s *State) altAddEachPays(k *prep, part uint8) bool {
	p := s.bld().e.ctrl
	if DebugAltAddWithoutEach || k.gen == nil || !s.offerAll(p) || !s.planFees() || !s.scriptGaps(k, p).any() {
		return false
	}
	w := s.fork()
	defer s.unfork()
	b := w.bld()
	b.altAdd = altAddBuildOf(part)
	c, anyColor := w.buildCost(k), b.bfl&bflAnyColor != 0
	ok, _ := w.windowTapUseful(k, p, &c, &c, b.e.flags&sfAnyMana == 0 && !anyColor, anyColor, b.pipN == 0, false)
	return ok
}
