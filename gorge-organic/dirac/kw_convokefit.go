package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Which permanents convoke or improvise, and which are kept for their mana (CR 601.2g, 702.51a, 702.126a).
//
// The offer's credit (convokeCredit) taps every creature it can for the spell. But a creature that convokes makes no mana, and one
// that Phyrexian Tower sacrifices is gone before it could convoke. Party Thrasher, Phyrexian Tower and a third permanent pay
// Mindless Conscription's {2}{B} from exile only when one creature is left for the Tower. Where games are played and not compared
// with gorge (Config.PlanFees) the offer, and the lines that try a play (tryLine), look for a split that pays.

// tapFitPick is one permanent of the split and what it pays, a mode of convokeOptions.
type tapFitPick struct {
	o    Obj
	mode uint8
}

// tapFitPlan is a split's picks. It is passed by value: the lines that try a play make this code recursive, so a buffer handed in
// would be allocated.
type tapFitPlan struct {
	n    int
	pick [MaxPerm]tapFitPick
}

// tapFitHeld is the most permanents kept back for their mana, beyond those with nothing left to pay.
const tapFitHeld = 3

// DebugNoTapFit leaves the greedy credit alone (mutation tests).
var DebugNoTapFit bool

// DebugConvokeNoHybrid leaves hybrid pips to the sources, as gorge does (mutation tests).
var DebugConvokeNoHybrid bool

// convokablePips reports whether cost has pips that are announced and that a creature's tap may pay in a colour announced (CR
// 702.51a): two-colour hybrid ones, and on the bots' menu the {B/P} that K'rrik, Son of Yawgmoth makes of {B} (CR 107.4f). A person's
// menu leaves those to the sources and the life total: it has no play that is Phyrexian Tower's sacrifice alone (mana_sacoffer.go), so
// a cast that life pays for would hide the one that the Tower pays for.
func (s *State) convokablePips(p uint8, cost *kop.ManaCost) bool {
	return cost.Hyb[0] != 0 && !DebugConvokeNoHybrid && (cost.Hyb[0] != kop.HybTwobrid && !cost.BlackLife() ||
		!DebugConvokeNoPhyrexian && s.offerAll(p) && (cost.BlackLife() || cost.Phyrexian()))
}

// DebugConvokeNoPhyrexian leaves Phyrexian pips to the sources and the life total (mutation tests).
var DebugConvokeNoPhyrexian bool

// pipsBeforeTaps reports whether the spell being cast has its hybrid and Phyrexian pips announced before its convoke taps. Both are
// announced together (CR 601.2b), and gorge asks for the taps first, when no creature can pay for a pip yet: with a black Germ and no
// other mana, Revitalizing Repast's {B/G} could not be paid. Where games are played the colour comes first, and the taps pay it. A
// spell with delve keeps gorge's order: what leaves the graveyard is not known when its pips are priced.
func (s *State) pipsBeforeTaps(k *prep) bool {
	if !s.planFees() || k.gen == nil || !k.gen.anyConvoke || s.bld().e.kind != seSpell || s.bld().bfl&bflPipsFirst != 0 {
		return false
	}
	e := &s.bld().e
	cost := s.buildCost(k)
	return s.convokablePips(e.ctrl, &cost) && s.hasConvoke(k, e.ctrl, e.card, e.obj, s.castFromHandBy(e, e.ctrl)) && !s.delvePaysEntry(k, e)
}

// tapFitPip reports whether the hybrid pip being announced before the taps, settled as in cost, leaves a cost that a split pays.
func (s *State) tapFitPip(k *prep, cost kop.ManaCost) bool {
	if s.bld().bfl&bflPipsBack == 0 {
		return false
	}
	_, ok := s.tapFitBuild(k, cost.AtX(0), slotMask{}) // (the least X is enough: it is asked later)
	return ok
}

// tapFit finds the permanents of p to tap for cost (a total before the riders anyMana and anyColor) so that p's other sources pay
// what is left; a creature pays a hybrid pip as either colour. gone is what convokes already or may not.
func (s *State) tapFit(k *prep, p uint8, c CardID, o Obj, convoke, improvise bool, cost kop.ManaCost, anyMana, anyColor bool, gone slotMask) (tapFitPlan, bool) {
	if !convoke || !s.convokablePips(p, &cost) || s.hasCastDelve(k, p, c, o, s.objs[o].zone == kop.ZoneHand) {
		return s.tapFitCost(k, p, c, o, convoke, improvise, cost, anyMana, anyColor, gone)
	}
	n, f := 0, hybFaces{}
	if !cost.Phyrexian() {
		n, f = hybFacesOf(&cost)
	}
	for m := range 1 << n {
		r := cost
		if n != 0 {
			r = f.resolve(cost, n, m)
		}
		if picks, ok := s.tapFitPhy(k, p, c, o, convoke, improvise, r, anyMana, anyColor, gone); ok {
			return picks, true
		}
	}
	return tapFitPlan{}, false
}

// tapFitPhy is tapFit for a cost without hybrid pips: each Phyrexian one is paid in its colour or, where p has it, by two life.
func (s *State) tapFitPhy(k *prep, p uint8, c CardID, o Obj, convoke, improvise bool, cost kop.ManaCost, anyMana, anyColor bool, gone slotMask) (tapFitPlan, bool) {
	if !cost.Phyrexian() {
		return s.tapFitCost(k, p, c, o, convoke, improvise, cost, anyMana, anyColor, gone)
	}
	life := s.payLife(k, p)
	if s.buildLive() {
		life -= 2*s.phyLifeAnnounced(k) + s.partLifeOwed(k)
	}
	n := cost.TbN()
	for m := range 1 << n {
		l := 2 * bits.OnesCount(uint(m))
		if l > 0 && l > life {
			continue // (CR 119.4)
		}
		r := cost
		for i := range n {
			r = r.ResolveTb(m>>i&1 != 0)
		}
		if picks, ok := s.tapFitCost(k, p, c, o, convoke, improvise, r, anyMana, anyColor, gone); ok {
			return picks, true
		}
	}
	return tapFitPlan{}, false
}

// tapFitCost is tapFit for one price; a hybrid pip left in it is left to the sources.
func (s *State) tapFitCost(k *prep, p uint8, c CardID, o Obj, convoke, improvise bool, cost kop.ManaCost, anyMana, anyColor bool, gone slotMask) (tapFitPlan, bool) {
	var cands [MaxPerm]Slot
	n := 0
	var ord [MaxPerm]Slot
	for _, sl := range ord[:s.battlefieldOrder(p, s.ctrlM[p].and(s.occ), ord[:], 0)] {
		if !gone.has(sl) && (convoke && s.tapPayCand(k, sl, false) || improvise && s.tapPayAskCand(k, sl, true)) {
			cands[n] = sl
			n++
		}
	}
	// An artifact that makes no mana, and that no mana ability taps or sacrifices, pays most by its tap: it is never kept back.
	// Those come first in cands, so they pay the generic mana first.
	var makers [MaxPerm]Slot
	keepN, inert, users := 0, 0, slotMask{}
	if k.tapMana {
		users = s.scriptTapXModelled(k, p)
	}
	for _, sl := range cands[:n] {
		if convoke && s.tapPayCand(k, sl, false) || s.mayMakeMana(k, sl) || s.anyTapXTakes(k, p, users, sl) {
			makers[keepN] = sl
			keepN++
		} else {
			cands[inert] = sl
			inert++
		}
	}
	copy(cands[inert:n], makers[:keepN])
	var held [tapFitHeld]int
	for h := 0; h <= min(tapFitHeld, keepN); h++ {
		for i := range h {
			held[i] = i
		}
		for {
			var keep slotMask
			for _, i := range held[:h] {
				keep.set(cands[inert+i])
			}
			if picks, ok := s.tapFitTry(k, p, c, o, convoke, cost, anyMana, anyColor, gone, keep, &cands, n); ok {
				return picks, true
			}
			i := h - 1 // the next h of the keepN
			for i >= 0 && held[i] == keepN-h+i {
				i--
			}
			if i < 0 {
				break
			}
			held[i]++
			for j := i + 1; j < h; j++ {
				held[j] = held[j-1] + 1
			}
		}
	}
	return tapFitPlan{}, false
}

// anyTapXTakes reports whether the mana ability of one of users taps or sacrifices the permanent at sl for its cost.
func (s *State) anyTapXTakes(k *prep, p uint8, users slotMask, sl Slot) bool {
	for ; users.any(); users = users.rest() {
		if u := users.first(); s.matchPerm(k, k.tapXAbOf(s.cardAt(u)).Cost.Filter, sl, p, u) {
			return true
		}
	}
	return false
}

// mayMakeMana reports whether the permanent at sl has a mana ability, printed or perhaps granted.
func (s *State) mayMakeMana(k *prep, sl Slot) bool {
	if k.gen != nil && k.gen.anyContGrant && s.grantMay(k, sl) {
		return true
	}
	ab := k.t.Cards[s.cardAt(sl)].Abilities
	for i := range ab {
		if ab[i].Kind == kop.AbMana {
			return true
		}
	}
	return false
}

// tapFitTry taps every permanent of cands but keep for what it can pay, a colour owed before generic mana.
func (s *State) tapFitTry(k *prep, p uint8, c CardID, o Obj, convoke bool, cost kop.ManaCost, anyMana, anyColor bool, gone, keep slotMask, cands *[MaxPerm]Slot, n int) (out tapFitPlan, ok bool) {
	for _, sl := range cands[:n] {
		if keep.has(sl) {
			continue
		}
		mode, creature := uint8(255), convoke && s.tapPayCand(k, sl, false)
		if creature {
			for col := range uint8(5) {
				if cost.Pips[col] > 0 && s.colorsAt(k, sl)&(1<<col) != 0 {
					cost.Pips[col]--
					mode = col
					break
				}
			}
		}
		if mode == 255 && cost.Generic > 0 {
			cost.Generic--
			mode = convokeGenMode(!creature)
		}
		if mode != 255 {
			gone.set(sl)
			out.pick[out.n] = tapFitPick{s.perms[sl].obj, mode}
			out.n++
		}
	}
	cost = s.riderCost(k, p, cost, anyMana, anyColor)
	s.pcMemoHold() // an unmarked in-place write (mana_pcmemo.go)
	ctrl := s.ctrlM[SeatIx(p)]
	s.ctrlM[SeatIx(p)] = ctrl.andNot(gone) // (they stay on the battlefield: hideTaps)
	ok = s.tapFitSourcesPay(k, p, c, o, &cost, out.n != 0 || s.buildLive() && s.convokePickCount() != 0)
	s.ctrlM[SeatIx(p)] = ctrl
	s.pcMemoRelease()
	return out, ok
}

// tapFitSourcesPay reports whether p's sources pay cost for the cast of o, with at most one permanent sacrificed to a source that
// takes another one: it may tap for mana first, and that source then makes nothing else. taps: some permanent is tapped for the cost.
func (s *State) tapFitSourcesPay(k *prep, p uint8, c CardID, o Obj, cost *kop.ManaCost, taps bool) bool {
	pays := func(out slotMask, sac bool) bool {
		var av avail
		s.availForExcluding(k, p, &av, out)
		if k.tapMana {
			s.playKickTapX(k, p, &av, sac)
		}
		return s.castAffordsR(k, p, c, s.restrOriginOfObj(o), cost, &av)
	}
	if pays(slotMask{}, false) {
		return true
	}
	sacs := s.playKickSacs(k, p)
	if !sacs.any() {
		return s.offerSourcesAfford(k, p, c, o, cost) // the census's gaps too
	}
	f := k.tapXAbOf(s.cardAt(sacs.first())).Cost.Filter
	for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
		v := m.first()
		if !s.matchPerm(k, f, v, p, sacs.first()) || !s.tapFitSpares(k, p, c, v) {
			continue
		}
		var out slotMask
		if s.sacSelfMana(k, v) {
			out.set(v)
		}
		if pays(out, true) && (!taps || s.tapsWithout(k, p, c, o, v)) {
			return true
		}
	}
	return false
}

// tapFitSpares reports whether the cast of card c can still sacrifice what its own additional cost asks once the permanent at v is
// gone: Phyrexian Tower can't take the one creature beside Arbiter of Woe (CR 601.2h).
func (s *State) tapFitSpares(k *prep, p uint8, c CardID, v Slot) bool {
	if s.buildLive() {
		return s.ownSacrificePayableWithout(k, p, v)
	}
	ac := spellAddCost(k, c)
	if ac.Flags&kop.CostSac == 0 {
		return true
	}
	si := SeatIx(p)
	held := s.ctrlM[si]
	s.ctrlM[si] = s.fieldM(p).without(v) // (one that improvises can be sacrificed too)
	ok := s.countCostSac(k, p, ac, NoSlot) >= s.sacOwed(k, p, ac, NoSlot)
	s.ctrlM[si] = held
	return ok
}

// tapsWithout reports whether permanents may still be tapped for the cost of o once the one at v is gone: Party Thrasher, which gives
// the spell convoke, can't be sacrificed while others convoke for it.
func (s *State) tapsWithout(k *prep, p uint8, c CardID, o Obj, v Slot) bool {
	t := s.fork()
	defer s.unfork()
	t.leave(k, v, kop.ZoneGraveyard, false)
	return t.tapPays(k, p, c, o, s.objs[o].zone == kop.ZoneHand)
}

// tapFitMay reports whether tapFitOffer can find anything for the cast of o, before its cost is worked out. The walks behind the menu
// (availX), which tell the payment what its printed sources pay, don't count a split.
func (s *State) tapFitMay(k *prep, p uint8, c CardID, o Obj, fromHand bool) bool {
	return s.planFees() && s.g.availX == 0 && k.gen != nil && k.gen.anyConvoke && (s.hasConvoke(k, p, c, o, fromHand) || s.isImprovise(k, p, c, o, fromHand))
}

// tapFitOffer reports that p can pay the cast of o, whose total is cost, by such a split.
func (s *State) tapFitOffer(k *prep, p uint8, c CardID, o Obj, cost kop.ManaCost, anyMana, anyColor bool) bool {
	if !s.planFees() || s.g.availX != 0 || DebugNoTapFit || k.gen == nil || !k.gen.anyConvoke || cost.X != 0 && (DebugTapFitNoX || !s.offerAll(p)) {
		return false // (the narrow menu doesn't screen the X's answers: Decree of Justice under Party Thrasher beside Phyrexian Tower stopped there)
	}
	cost = cost.AtX(0) // the least X a cast can have is enough for the offer (Decree of Justice, CR 601.2b)
	fromHand := s.objs[o].zone == kop.ZoneHand
	convoke, improvise := s.hasConvoke(k, p, c, o, fromHand), s.isImprovise(k, p, c, o, fromHand)
	if !convoke && !improvise {
		return false
	}
	_, ok := s.tapFit(k, p, c, o, convoke, improvise, cost, anyMana, anyColor, slotMask{})
	return ok
}

// DebugTapFitNoX leaves a cost with an {X} out of it (mutation tests).
var DebugTapFitNoX bool

// tapFitBuild is the picks still to announce for the spell being built, that its caster's other sources complete. The permanents of
// gone neither tap nor pay.
func (s *State) tapFitBuild(k *prep, cost kop.ManaCost, gone slotMask) (tapFitPlan, bool) {
	e := &s.bld().e
	if DebugNoTapFit || k.gen == nil || !k.gen.anyConvoke || e.kind != seSpell || cost.X != 0 {
		return tapFitPlan{}, false
	}
	fromHand := s.castFromHandBy(e, e.ctrl)
	convoke, improvise := s.hasConvoke(k, e.ctrl, e.card, e.obj, fromHand), s.isImprovise(k, e.ctrl, e.card, e.obj, fromHand)
	if !convoke && !improvise {
		return tapFitPlan{}, false
	}
	return s.tapFit(k, e.ctrl, e.card, e.obj, convoke, improvise, s.convokeApplyPicksTo(k, cost), e.flags&sfAnyMana != 0,
		s.bld().bfl&bflAnyColor != 0, s.convokeHidden().or(gone))
}

// windowEndsPaid reports whether the manual window (manaStep's walk) pays cost: it taps one source at a time for the first
// colour still owed, so a Combo R W land spent on {R} can leave {W} unpaid, and a cast that a plan pays would be taken back.
func (s *State) windowEndsPaid(k *prep, p uint8, cost, raw *kop.ManaCost, anyColor bool) bool {
	t := s.fork()
	defer s.unfork()
	ok, _ := t.windowTapUseful(k, p, cost, raw, true, anyColor, s.bld().pipN == 0, false)
	return ok || t.winPaused()
}

// tapFitPay taps p's sources for cost, what the announced permanents (hidden) leave of the cast being built, by a whole plan: with
// no other permanent sacrificed for mana, else with one that the player named or any that completes it. That one taps for its own
// mana first (CR 605.3a). On false nothing is tapped, and the window pays as it always did.
//
//go:noinline
func (s *State) tapFitPay(k *prep, e *stackEntry, cost, raw *kop.ManaCost, hidden slotMask, anyColor bool) bool {
	if !s.planFees() || DebugNoTapFit || s.bld().bfl&bflMsDone != 0 {
		return false
	}
	p := e.ctrl
	sacs := s.playKickSacs(k, p)
	if s.poolPays(p, cost) || !sacs.any() && !s.tapsThenSacs(k, p).andNot(hidden).any() && s.windowEndsPaid(k, p, cost, raw, anyColor) {
		return false
	}
	if s.tapFitOnce(k, e, cost, hidden, anyColor, NoSlot, NoSlot, -1) || !anyColor && s.tapFitEnergy(k, p, cost, hidden) {
		return true
	}
	if !sacs.any() {
		return false
	}
	src := sacs.first()
	var cs [MaxPerm]Slot
	for _, vic := range cs[:s.tapXCands(k, p, src, &cs)] {
		if !hidden.has(vic) && s.tapFitVictim(k, e, cost, hidden, anyColor, vic, src) {
			return true
		}
	}
	return false
}

// tapFitEnergy makes a payment with a source whose mana costs energy or counters, of which the planner knows the first ability only:
// Ajani, Caller of the Pride's {1}{W}{W} from Island, Solar Transformer for an energy and an Eldrazi Spawn that Path of Annihilation
// lets tap for {W}. One that leaves the player alive is looked for first. On false s is unchanged.
func (s *State) tapFitEnergy(k *prep, p uint8, cost *kop.ManaCost, hidden slotMask) bool {
	if DebugNoTapFitEnergy || !k.ctrMana || s.liveGrantRestr(k, p) || s.rbAny(p) || !s.scriptCtr(k, p).andNot(hidden).any() {
		return false // (feeSearch floats a granted source's restricted mana as if any spell could take it, and reads what floats as for no spell)
	}
	owed := s.buildLifeOwed(k, p)
	fs := feeSearch{k: k, p: p, cost: *cost, stalled: s.g.stalled}
	t := s.fork()
	defer s.unfork()
	si := SeatIx(p)
	for _, fs.least = range [2]int16{int16(owed + 1), int16(owed)} { // (as phyPayEnergy)
		fs.nodes = spareNodes
		t.CopyFrom(s)
		off := t.ctrlM[si].and(hidden) // an announced tap makes no mana
		t.ctrlM[si] = t.ctrlM[si].andNot(hidden)
		if fs.counters(t, 0, feeCounters) {
			t.ctrlM[si] = t.ctrlM[si].or(off)
			if t.ctrlM[si] != s.ctrlM[si] && s.owesSacrifice(k) {
				return false // (what it sacrificed for mana may be what the cost still asks for)
			}
			s.CopyFrom(t)
			return true
		}
	}
	return false
}

// liveGrantRestr reports whether a permanent of p has a granted mana ability with a spend restriction (Clement, the Worrywort's).
func (s *State) liveGrantRestr(k *prep, p uint8) bool {
	if !k.gen.anyGrantRestr() {
		return false
	}
	for m := s.ctrlM[SeatIx(p)]; m.any(); m = m.rest() {
		sl := m.first()
		if !s.grantMay(k, sl) {
			continue
		}
		var gi [maxGrants]int16
		for i, n := 0, s.grantIdxs(k, sl, &gi); i < n; i++ {
			if k.gen.grantRestr[gi[i]] != 0 {
				return true
			}
		}
	}
	return false
}

// energyPaysOffer reports that p can pay cost on the real menu only with a source whose mana costs energy or counters, for casts whose
// offer counts such a source by its first ability: Expel the Unworthy kicked, one {W} from Solar Transformer's energy and one from a
// Treasure, the rest from two Worn Powerstones. The payment is tapFitPay's.
func (s *State) energyPaysOffer(k *prep, p uint8, cost kop.ManaCost) bool {
	if DebugNoEnergyOffer || !s.offerAll(p) || !s.planFees() || s.g.availX != 0 || k.gen == nil {
		return false
	}
	cost = cost.AtX(0)
	t := s.fork()
	defer s.unfork()
	return t.tapFitEnergy(k, p, &cost, slotMask{})
}

// DebugNoEnergyOffer leaves those offers out (mutation tests).
var DebugNoEnergyOffer bool

// DebugNoTapFitEnergy leaves those payments out (mutation tests).
var DebugNoTapFitEnergy bool

// tapFitVictim is tapFitPay with the permanent at vic sacrificed to the source at src: with each mana of its own first, else none.
func (s *State) tapFitVictim(k *prep, e *stackEntry, cost *kop.ManaCost, hidden slotMask, anyColor bool, vic, src Slot) bool {
	if s.canTapForMana(k, vic) {
		mask := s.srcMaskAt(s.manaPCAt(k, vic), vic)
		for _, owed := range [2]bool{true, false} { // a colour the cost owes first
			for col := range kop.NumManaKinds {
				if mask>>col&1 != 0 && (cost.Pips[col] != 0) == owed && s.tapFitOnce(k, e, cost, hidden, anyColor, vic, src, col) {
					return true
				}
			}
		}
	}
	return s.tapFitOnce(k, e, cost, hidden, anyColor, vic, src, -1)
}

// tapFitOnce makes one such payment: vic (NoSlot: none) taps for col, unless that is -1, and is sacrificed to src. On false s is
// unchanged.
func (s *State) tapFitOnce(k *prep, e *stackEntry, cost *kop.ManaCost, hidden slotMask, anyColor bool, vic, src Slot, col int) bool {
	p := e.ctrl
	si := SeatIx(p)
	t := s.fork()
	defer s.unfork()
	off := t.ctrlM[si].and(hidden) // the planner reads the control mask: an announced tap makes no mana
	t.ctrlM[si] = t.ctrlM[si].andNot(hidden)
	if vic != NoSlot {
		if col >= 0 && !t.tapFitTap(p, vic, col) {
			return false
		}
		t.sacFloat(k, p, src, vic)
		if hidden.any() && !t.tapPaysEntry(k, e) { // (what gave the spell convoke is gone)
			return false
		}
	}
	tries := tapFitTries
	if !t.tapFitPlan(k, e, cost, anyColor, &tries) || t.g.stalled != s.g.stalled {
		return false
	}
	t.ctrlM[si] = t.ctrlM[si].or(off)
	s.CopyFrom(t)
	return true
}

// tapFitTries bounds the plans tapFitPlan makes for one payment.
const tapFitTries = 60

// tapFitPlan taps the sources for cost. The planner uses a permanent once, but an Eldrazi Spawn under Path of Annihilation taps for
// any colour and is then sacrificed for {C} (CR 605.3a): where it finds no plan, such permanents are tapped first, one at a time,
// for a colour the cost owes or else for any. On false s is changed.
func (s *State) tapFitPlan(k *prep, e *stackEntry, cost *kop.ManaCost, anyColor bool, tries *int) bool {
	p := e.ctrl
	if s.poolPays(p, cost) || s.tapFitPlanned(k, e, cost, anyColor) {
		return true
	}
	for m := s.tapsThenSacs(k, p); m.any(); m = m.rest() {
		sl, generic := m.first(), false
		for _, owed := range [2]bool{true, false} {
			for col := range kop.NumManaKinds {
				if (cost.Pips[col] != 0) != owed || generic || *tries == 0 {
					continue
				}
				*tries--
				t := s.fork()
				ok := t.tapFitTap(p, sl, col)
				generic = ok && !owed // any other colour pays no more
				ok = ok && t.tapFitPlan(k, e, cost, anyColor, tries)
				if ok {
					s.CopyFrom(t)
				}
				s.unfork()
				if ok {
					return true
				}
			}
		}
	}
	return false
}

// tapFitPlanned is the planner's own plan, unless it sacrifices for mana what the cost still asks for: beside four Swamps and Solar
// Transformer the one Eldrazi Spawn taps through Path of Annihilation for Arbiter of Woe and is then the creature its additional
// cost takes (CR 601.2h). On false s is unchanged.
func (s *State) tapFitPlanned(k *prep, e *stackEntry, cost *kop.ManaCost, anyColor bool) bool {
	if DebugPlanTakesOwed || !s.owesSacrifice(k) || !s.ownSacrificePayableWithout(k, e.ctrl, NoSlot) {
		return s.tapForTry(k, e.ctrl, cost, int(e.x), e.obj, anyColor)
	}
	t := s.fork()
	defer s.unfork()
	if !t.tapForTry(k, e.ctrl, cost, int(e.x), e.obj, anyColor) || !t.ownSacrificePayableWithout(k, e.ctrl, NoSlot) {
		return false
	}
	s.CopyFrom(t)
	return true
}

// DebugPlanTakesOwed keeps such a plan (mutation tests).
var DebugPlanTakesOwed bool

// tapFitTap taps p's permanent at sl for one kind of mana during a payment, false when it can't or more happens than that.
func (s *State) tapFitTap(p uint8, sl Slot, col int) bool {
	ctl, prio, passes := s.ctl, s.prio, s.passes
	s.ctl, s.prio = ctlPriority, p // (TapForMana is written for a player at priority)
	m, ok := s.TapForMana(p, s.perms[sl].obj, col)
	s.ctl, s.prio, s.passes = ctl, prio, passes
	return ok && m.Plain && !m.Sac
}

// tapsThenSacs is p's untapped permanents that have a granted {T} mana ability beside a sacrifice of their own that needs no {T}.
func (s *State) tapsThenSacs(k *prep, p uint8) (out slotMask) {
	if !k.sacMana || k.gen == nil || !k.gen.anyContGrant {
		return out
	}
	for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
		sl := m.first()
		if s.perms[sl].flags&pfTapped == 0 && s.grantMay(k, sl) && s.grantIdx(k, sl) >= 0 && s.canSacOnlyNowAt(k, sl) && s.grantTapNow(k, sl) {
			out.set(sl)
		}
	}
	return out
}

// tapFitFace reports whether a face of the hybrid pip being announced leaves cost payable with a permanent sacrificed for mana, on a
// cast that taps permanents for its cost.
func (s *State) tapFitFace(k *prep, e *stackEntry, cost *kop.ManaCost) bool {
	if !s.planFees() || DebugNoTapFit || e.kind != seSpell || !k.tapMana || k.gen == nil || !k.gen.anyConvoke || !s.tapPaysEntry(k, e) {
		return false
	}
	hidden := s.convokeHidden()
	s.pcMemoHold() // an unmarked in-place write (mana_pcmemo.go)
	ctrl := s.ctrlM[SeatIx(e.ctrl)]
	s.ctrlM[SeatIx(e.ctrl)] = ctrl.andNot(hidden) // (they stay on the battlefield: hideTaps)
	ok := s.tapFitSourcesPay(k, e.ctrl, e.card, e.obj, cost, hidden.any())
	s.ctrlM[SeatIx(e.ctrl)] = ctrl
	s.pcMemoRelease()
	return ok
}
