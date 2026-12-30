package dirac

import (
	"sync/atomic"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Improvise's planned cast (CR 702.126a, 601.2h). gorge's cast planner prices a
// plain hand cast whose only tap-paid keyword is improvise at the credited cost
// (castOfferBase's greedy artifacts), with those artifacts held back from the
// mana plan (planImprovise); the lands pay the pips an artifact cannot. A cast
// the plan cannot pay at that credit is the planner's "cost:credit" decline
// and stays the manual window's (a greedy credit is no proof of unpayable).

// improviseLifted reports whether gorge's cast planner prices p's cast of c
// (object o, fromHand) at the improvise credit: a plain hand or command-zone
// (CR 903.8; the planner's scope is "" for both) cast with the one
// keyword, no X, and no sacrificed or tapped permanent beside the mana
// (payment_plan.go paymentPlanCastShapeDetailAltAdd). Convoke and delve keep
// "shape:contribution".
func (s *State) improviseLifted(k *prep, p uint8, c CardID, o Obj, fromHand bool) bool {
	return s.improviseLiftedFrom(k, p, c, o, fromHand, fromHand)
}

// improviseLiftedFrom is improviseLifted with plain set for a hand or
// command-zone origin: the keyword grants still read fromHand.
func (s *State) improviseLiftedFrom(k *prep, p uint8, c CardID, o Obj, fromHand, plain bool) bool {
	if !plain || k.t.Cards[c].Cost.X != 0 || !s.isImprovise(k, p, c, o, fromHand) ||
		s.hasConvoke(k, p, c, o, fromHand) || s.hasCastDelve(k, p, c, o, fromHand) {
		return false
	}
	return spellAddCost(k, c).Flags&(kop.CostSac|kop.CostTapX) == 0
}

// improviseReserved is the artifacts gorge's improviseCost credits against a
// printed generic of gen (battlefield order, untapped, none already used), the
// ones the plan leaves out of its mana sources.
func (s *State) improviseReserved(k *prep, p uint8, gen uint8) slotMask {
	var used slotMask
	var ord [MaxPerm]Slot
	n := s.battlefieldOrder(SeatIx(p), s.ctrlM[SeatIx(p)].and(s.occ), ord[:], 0)
	for _, sl := range ord[:n] {
		if gen == 0 {
			break
		}
		if !s.tapPayCand(k, sl, true) {
			continue
		}
		used = used.with(sl)
		gen--
	}
	return used
}

// improviseSpareTries bounds the credits tried beside the greedy one.
//
//lockstep:const engine/rules.improviseSpareTries
const improviseSpareTries = 256

// ImproviseSparedCasts counts the casts planned with a credit other than the
// greedy one (tests read it).
var ImproviseSparedCasts atomic.Int64

// improviseSpared is the artifacts credit number try (from 1) taps for
// improvise against cost, when the greedy credit (improviseReserved) cannot
// pay: gorge's planImproviseSparing order. Artifacts whose mana is no better
// than the {1} they improvise tap first, then the others but the spared ones,
// in battlefield order; the spared sets come smallest first, in lexical order.
// ok is false when there is no such try.
func (s *State) improviseSpared(k *prep, p uint8, cost *kop.ManaCost, try uint16) (taps slotMask, ok bool) {
	if try > improviseSpareTries {
		return taps, false
	}
	owed := pipMaskOf(cost)
	limit := 0
	for _, n := range cost.Pips {
		limit += int(n)
	}
	if cost.Hyb[0] == kop.HybTwobrid {
		for i := range cost.TbN() {
			owed |= 1 << uint(cost.TbCol(i))
			limit++
		}
	}
	var ord, mana [MaxPerm]Slot
	gen, m := cost.Generic, 0
	n := s.battlefieldOrder(SeatIx(p), s.ctrlM[SeatIx(p)].and(s.occ), ord[:], 0)
	for _, sl := range ord[:n] {
		if !s.tapPayCand(k, sl, true) {
			continue
		}
		pip, many := s.improviseMaker(k, p, sl, owed)
		if many {
			limit++
		}
		if pip || many {
			mana[m] = sl
			m++
		} else if gen > 0 {
			gen--
			taps = taps.with(sl)
		}
	}
	spared, ok := sparedSet(m, limit, int(try)-1)
	if !ok {
		return slotMask{}, false
	}
	for i, sl := range mana[:m] {
		if gen > 0 && !spared.has(Slot(i)) {
			gen--
			taps = taps.with(sl)
		}
	}
	return taps, true
}

// improviseMaker reports whether the artifact at sl is worth more tapped for
// its mana than for improvise: it makes mana of a colour in owed (pip), or two
// or more mana (many).
func (s *State) improviseMaker(k *prep, p uint8, sl Slot, owed uint8) (pip, many bool) {
	si := SeatIx(p)
	m, pool := s.ctrlM[si], s.pl[si].pool
	s.ctrlM[si], s.pl[si].pool = slotMask{}.with(sl), [kop.NumManaKinds]uint8{}
	var av avail
	s.availFor(k, p, &av)
	s.ctrlM[si], s.pl[si].pool = m, pool
	many = av.total > 1
	for i := range kop.NumManaKinds {
		if owed&(1<<i) == 0 {
			continue
		}
		var one kop.ManaCost
		one.Pips[i] = 1
		pip = pip || av.affords(&one, 1<<i, 0)
	}
	return pip, many
}

// sparedSet is set number at (from 0) of the sets of at most limit of the
// numbers below n, smaller sets first and each size in lexical order.
func sparedSet(n, limit, at int) (set slotMask, ok bool) {
	for size := 0; size <= min(n, limit); size++ {
		var ix [MaxPerm]int
		for i := range size {
			ix[i] = i
		}
		for {
			if at == 0 {
				for _, i := range ix[:size] {
					set = set.with(Slot(i))
				}
				return set, true
			}
			at--
			i := size - 1
			for i >= 0 && ix[i] == n-size+i {
				i--
			}
			if i < 0 {
				break
			}
			ix[i]++
			for j := i + 1; j < size; j++ {
				ix[j] = ix[j-1] + 1
			}
		}
	}
	return set, false
}

// improviseRest is the artifacts still to announce for the improvise cast under
// way so that the mana left pays the rest of its cost, beside those already
// announced: the first of improviseSpared's credits that does. It is empty when
// none does.
func (s *State) improviseRest(k *prep) slotMask {
	e := &s.bld().e
	if e.kind != seSpell || !s.isImprovise(k, e.ctrl, e.card, e.obj, s.castFromHandBy(e, e.ctrl)) {
		return slotMask{}
	}
	cost := s.convokeApplyPicksTo(k, s.convokeCost(k))
	// (the announced artifacts make no mana, but an amount that counts them still does: hideTaps)
	hidden, held := s.convokeHidden(), s.ctrlM[SeatIx(e.ctrl)]
	s.ctrlM[SeatIx(e.ctrl)] = held.andNot(hidden)
	defer func() { s.ctrlM[SeatIx(e.ctrl)] = held }()
	for try := uint16(1); ; try++ {
		taps, ok := s.improviseSpared(k, e.ctrl, &cost, try)
		if !ok {
			return slotMask{}
		}
		left := cost
		left.Generic -= uint8(taps.count())
		if s.improviseSourcesPay(k, e.ctrl, e.obj, taps.or(hidden), &left, false) {
			return taps
		}
	}
}

// improviseSparing is the first of improviseSpared's credits whose remaining
// sources pay the rest of total, p's whole cost of casting o (gorge
// planImproviseSparing). When every source together cannot pay what is left
// with every artifact credited, no credit is tried.
func (s *State) improviseSparing(k *prep, p uint8, o Obj, total *kop.ManaCost) (taps slotMask, ok bool) {
	if DebugImproviseWithholdAll {
		return slotMask{}, false // the old behaviour tried no other credit
	}
	n := 0
	for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
		if s.tapPayCand(k, m.first(), true) {
			n++
		}
	}
	least := *total
	least.Generic -= uint8(min(n, int(least.Generic)))
	if !s.improviseSourcesPay(k, p, o, slotMask{}, &least, false) {
		return slotMask{}, false
	}
	for try := uint16(1); ; try++ {
		taps, ok := s.improviseSpared(k, p, total, try)
		if !ok {
			return slotMask{}, false
		}
		left := *total
		left.Generic -= uint8(taps.count())
		if s.improviseSourcesPay(k, p, o, taps, &left, true) {
			return taps, true
		}
	}
}

// improviseArmed is the artifacts credited by the plan armed at the offer of
// Improvise entry e: the greedy credit, or improviseSparing's.
func (s *State) improviseArmed(k *prep, e *stackEntry) slotMask {
	if s.bld().impSpared {
		return s.bld().impTaps
	}
	return s.improviseReserved(k, e.ctrl, k.cards[e.card].cost.Generic)
}

// improviseSourcesPay reports whether p's pool and sources, less the reserved
// artifacts, pay cost (the plan's census), the restricted sources and mana
// the spell's payment may spend beside it (CR 106.6, 601.2g-h; restrFallback).
// The census holds no granted mana ability, so a price the credit's artifacts
// were withheld for that only a grant pays is the planner's "cost:credit"
// decline too (a cast crediting no artifact is planned plainly and its prefix
// search taps the grant: improviseAloneCast).
// ungranted asks that check for an empty credit too (improviseSpared).
func (s *State) improviseSourcesPay(k *prep, p uint8, o Obj, res slotMask, cost *kop.ManaCost, ungranted bool) bool {
	m := s.ctrlM[SeatIx(p)]
	s.ctrlM[SeatIx(p)] = m.andNot(s.improviseWithheld(k, res))
	var av avail
	s.availFor(k, p, &av)
	ok := av.affords(cost, pipMaskOf(cost), 0) ||
		s.restrFallback(k, p, s.objs[o].card, s.restrOriginOfObj(o), cost, &av)
	if ok && (ungranted || res.any()) && k.gen != nil && len(k.gen.grantPC) != 0 {
		// the planner's census holds no granted mana ability (pay/board.go
		// PaymentAbility): a credited price only a grant pays is its
		// "cost:credit" decline, the prefix search's (potentialCensusNeeded)
		ok = s.affordsUngrantedCast(k, p, o, cost, payDesc{class: pdSpell, card: s.objs[o].card, src: NoSlot, og: s.restrOriginOfObj(o)})
	}
	s.ctrlM[SeatIx(p)] = m
	return ok
}

// improvisePlanned classifies the mana step of spell entry e when gorge's planner
// priced its Improvise cast (build.impPlan, set at the cast). With artifacts
// announced the planned payment is re-armed on what they leave (rearmAutoPay):
// plan. With none announced beside a credit the cast is the cost_changed
// fallback (manual: the manual window) only when the unannounced credit lowered
// the composed price; when the credited price still equals the payment's
// composed cost (the statics already zeroed the generic the credit covered,
// CR 601.2f after CR 702.126a) gorge's paymentPlanCheck re-derives the plan's
// cost from the announcements, matches it, and keeps the offer's witness, so
// the planned payment runs with the credit's artifacts held back: plan. With no
// credit at all the witness stands at the printed cost: printed.
func (s *State) improvisePlanned(k *prep, e *stackEntry) (plan, manual, printed bool) {
	if k.gen == nil || !k.gen.anyConvoke || !s.bld().impPlan || e.kind != seSpell ||
		e.flags&(sfMayPlay|sfFlashback|sfKicked) != 0 || !s.tapPaysEntry(k, e) ||
		!s.improviseLiftedFrom(k, e.ctrl, e.card, e.obj, s.bld().origin == kop.ZoneHand, plainCastZone(s.bld().origin)) {
		return false, false, false
	}
	if s.convokePickCount() > 0 {
		return true, false, false
	}
	if g := s.improviseArmed(k, e); g.any() {
		if DebugPlannerFlexCensus || s.improviseCreditPrice(k, e, g) != s.improviseCreditPrice(k, e, slotMask{}) {
			return false, true, false
		}
		return true, false, false
	}
	return false, false, true
}

// improviseCreditPrice is the price of Improvise entry e with the artifacts of
// g credited, composed the way plannedCastCostOf composes it: the greedy credit
// comes off the printed cost, before the cost statics, and improviseSparing's
// off the whole cost (CR 601.2f, 702.126a). The offer's cast is plain (cast.go's
// impPlan arm: a hand cast, no X, no may-play, flashback or alternate shape),
// so nothing else folds here.
func (s *State) improviseCreditPrice(k *prep, e *stackEntry, g slotMask) kop.ManaCost {
	cost := k.cards[e.card].cost
	spared := s.bld().impSpared
	if !spared {
		cost.Generic -= uint8(g.count())
	}
	if s.statM.any() || k.gen != nil {
		cost = s.featCost(k, SeatIx(e.ctrl), e.card, e.obj, cost)
	}
	if spared {
		cost.Generic -= uint8(min(g.count(), int(cost.Generic)))
	}
	return cost
}

// DebugImproviseCountOnly is the mutation switch: an armed plan is kept only
// when as many artifacts were announced as the offer credited.
var DebugImproviseCountOnly bool

// improviseOfferPrice is the mana gorge's offer planned for Improvise entry e:
// the printed cost less one generic for each credited artifact of g, then the
// cost statics (planCastPaymentChecked). A reduction can cover generic the
// credit already took: with a Ruby Medallion, {2}{R}{R} credited two artifacts
// is planned at {R}{R}, and announcing one artifact against the reduced
// {1}{R}{R} leaves that same {R}{R}, so the armed plan still stands
// (paymentPlanCheck, CR 601.2f, 702.126a).
func (s *State) improviseOfferPrice(k *prep, e *stackEntry, g slotMask) kop.ManaCost {
	if s.bld().impSpared && !DebugImproviseCountOnly {
		return s.improviseCreditPrice(k, e, g)
	}
	cost := k.cards[e.card].cost
	if DebugImproviseCountOnly || int(cost.Generic) < g.count() {
		return kop.ManaCost{} // (no planned Improvise payment is free of pips and generic)
	}
	cost.Generic -= uint8(g.count())
	return s.featCost(k, SeatIx(e.ctrl), e.card, e.obj, cost)
}

// improvisePlanPay pays an Improvise cast gorge's planner priced, with the
// artifacts announced. gorge runs the plan armed at the offer (priced with the
// greedy credit's artifacts held back) while it still describes the payment: the
// same mana is left to pay and no step taps an announced artifact. Otherwise
// the plan is re-armed on what the announced artifacts leave (rearmAutoPay). The
// planner reads the seat's control mask, so the held-back artifacts leave that.
// It reports stranded (the cast was reversed) and paid (the plan tapped). A
// plan with no payment on what the artifacts leave is stranded too when no
// way through the window pays (gorge's paymentStranded, CR 733.1); when the
// window can (a restricted mana the spell admits, which the plan never counts,
// CR 106.6) it is neither, and the manual window pays.
func (s *State) improvisePlanPay(k *prep, e *stackEntry, cost *kop.ManaCost, anyColor bool, saved *[len(build{}.picks)]uint8) (stranded, paid bool) {
	hidden := s.convokeHidden()
	printed := *cost
	*cost = s.convokeApplyPicks(k, xFolded(*cost, int(e.x)))
	s.hideTaps(hidden)
	stranded = s.bld().bfl&bflMsDone == 0 && s.paymentStranded(k, e, cost)
	s.unhide(hidden)
	if stranded {
		s.releaseCostTaps(k, saved)
		s.reverseCast(k)
		return true, false
	}
	si := SeatIx(e.ctrl)
	ctrl := s.ctrlM[si]
	hold := hidden
	skipPlan := false
	if g := s.improviseArmed(k, e); g.count() == hidden.count() || (!DebugPlannerFlexCensus && hidden.count() == 0) || s.improviseOfferPrice(k, e, g) == *cost {
		c := *cost
		t := s.fork()
		t.ctrlM[si] = ctrl.andNot(g)
		conflict := !t.tapForTry(k, e.ctrl, &c, int(e.x), e.obj, anyColor)
		for m := hidden; m.any(); m = m.rest() {
			if t.perms[m.first()].flags&pfTapped != 0 {
				conflict = true
			}
		}
		s.unfork()
		if conflict && hidden.count() == 0 && !DebugPlannerFlexCensus {
			// The plan armed at the offer (priced with the greedy credit's
			// artifacts held back) replans to nothing, so the payment falls
			// back the way gorge's cost_changed does -- the manual CR 601.2g
			// window (manaStep).
			skipPlan = true
		} else if !conflict {
			hold = g
		}
	}
	if !skipPlan {
		s.ctrlM[si] = ctrl.andNot(hold)
		paid = s.tapForTry(k, e.ctrl, cost, int(e.x), e.obj, anyColor)
		// Restore the artifacts this payment withheld, not the whole saved mask: the
		// plan behind tapForTry may have sacrificed an Eldrazi Scion (or another
		// sacrifice source) to fund the cost, and removePerm cleared its control bit
		// while its occupancy bit went with it. Putting the old mask back would leave
		// the sacrificed source in ctrlM with no occupancy, and attackerOptions reads
		// ctrlM without s.occ: a stale token would be offered as an attacker.
		s.ctrlM[si] = s.ctrlM[si].or(hold.and(s.occ))
	}
	if paid {
		return false, true
	}
	s.hideTaps(hidden)
	strand := s.bld().bfl&bflMsDone == 0 && s.paymentStranded(k, e, cost)
	s.unhide(hidden)
	if !strand {
		*cost = printed // the manual window applies the picks itself (manaStep)
		return false, false
	}
	s.releaseCostTaps(k, saved)
	s.reverseCast(k)
	return true, false
}

// improviseRoute routes the mana step of a spell cast whose plan gorge's
// planner takes at the printed price with the tap-paid permanents held out of
// it: a target-paid convoke cast with no creature announced (state.go
// bflTargetPaid), and an Improvise cast it priced at the credited cost
// (build.impPlan, kw_improvisepay.go). Both shapes pay through the plan here;
// the shapes that fall back to the manual CR 601.2g window — convoke or delve
// beside the mana, an Improvise credit reserved but not announced (manual)
// unless announced Phyrexian pips re-plan it — return not handled and manaStep's own arms pay. impPlan and bflTargetPaid
// are set exclusively (cast.go), so a manual improvise cast can never take the
// target-paid arm. It reports (handled, stranded): stranded, the payment
// stranded and the cast was already reversed (CR 733.1).
func (s *State) improviseRoute(k *prep, e *stackEntry, cost *kop.ManaCost, anyColor bool, saved *[len(build{}.picks)]uint8) (handled, stranded bool) {
	plan, manual, printed := s.improvisePlanned(k, e)
	if k.gen != nil && k.gen.anyConvoke && s.tapPaysEntry(k, e) && (s.bld().bfl&bflTargetPaid != 0 || printed) && s.convokePickCount() == 0 && !manual {
		// a target-paid convoke cast with no creature announced keeps its
		// plan at the printed cost (state.go bflTargetPaid): the planner
		// pays, the Treasure for the colour the cost owes. An Improvise cast
		// with the credit printed and no artifact beside it (printed) takes
		// the same shape.
		s.tapForRider(k, e.ctrl, cost, int(e.x), e.obj, anyColor)
		return true, false
	}
	if manual && k.phyMana && !DebugPhyImproviseWindow && s.bld().pipN != 0 && s.phyBuild(k) {
		// no artifact announced, but the Phyrexian pips were (CR 601.2b):
		// gorge plans again for the cost they settled (rearmAutoPay), every
		// source in it; with no plan the manual window pays (Dismember given
		// improvise by Archway of Innovation)
		// (floating restricted mana the spell admits pays first, CR 106.6)
		half, c := s.restrAdmShortCost(k, e, phyPlanHalf(s.buildCost0(k))), s.restrAdmShortCost(k, e, *cost)
		if s.phyCastPlanSettles(k, e, half, c) {
			s.tapForRider(k, e.ctrl, &c, int(e.x), e.obj, anyColor)
			return true, false
		}
	}
	if plan {
		// an Improvise cast gorge's planner prices: the plan pays it while it
		// still describes the payment; stranded, the cast is reversed; with
		// no plan and a source the census does not price, the manual window pays
		stranded, paid := s.improvisePlanPay(k, e, cost, anyColor, saved)
		return paid || stranded, stranded
	}
	return false, false
}

// plainCastZone reports whether a cast from zone z is a plain cast to gorge's
// planner (scope ""): from a hand or, a commander, the command zone (CR 903.8).
func plainCastZone(z kop.Zone) bool { return z == kop.ZoneHand || z == kop.ZoneCommand }

// improviseWithheld is the credited artifacts the plan leaves out of its
// sources: gorge's planner drops only a tapped source's tapping alternatives
// (pay.planPaymentCostResolved's withhold), so a sacrifice-only mana artifact
// (a Gold token) the credit also taps still pays its pip (CR 605.3a mana
// abilities first, CR 702.126a improvise after).
func (s *State) improviseWithheld(k *prep, res slotMask) slotMask {
	if !s.sacOnlyLive(k) || DebugImproviseWithholdAll {
		return res
	}
	for m := res; m.any(); m = m.rest() {
		if sl := m.first(); s.manaPCAt(k, sl).manaSacOnly {
			res = res.without(sl)
		}
	}
	return res
}

// DebugImproviseWithholdAll withholds every credited artifact from the plan's
// sources, the old behaviour; the lockstep mutation test only.
var DebugImproviseWithholdAll bool
