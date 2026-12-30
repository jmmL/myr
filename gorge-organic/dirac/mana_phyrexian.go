package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Phyrexian mana (CR 107.4f, 601.2b): a printed {W/P} pip is
// paid with its colour or two life. kgen encodes the pips as twobrid's
// (kop.ManaCost.Tb, Hyb[0] HybTwobrid) with Hyb[1] HybPhyrexian, so the
// twobrid announcement, offer and resolution paths carry them
// (mana_twobrid.go): the caster announces each pip's face (gorge
// pay.ManaAsk: pay_<colour>, then pay_life, each offered when a complete
// assignment stays feasible), the life face costs no mana (ResolveTb) and
// at most the payer's life (affordsTb, avail.life), and it counts one
// toward the mana value. gorge's planner prices only the cost's mana half
// (pay.PlanManaHalf) and plans again for the cost the pips settled
// (rearmAutoPay); the manual window pays when no plan exists (manaStep). The
// two life per life face are paid with the rest of the cost
// (payPhyrexianLife).

// phyrexianLife is the announcement mode of a Phyrexian pip paid with two
// life (gorge pay_life; the oracle's canonical mode 7).
const phyrexianLife = 7

// phyLifeAnnounced is the number of the build's announced pips paid with
// life (answerPipTb's bits).
func (s *State) phyLifeAnnounced(k *prep) int {
	if s.hybLifeBuild(k) {
		n := 0
		for i := uint8(0); i < s.bld().pipN; i++ {
			if s.bld().pipCol(i) == phyrexianLife {
				n++
			}
		}
		return n
	}
	n := min(int(s.bld().pipN), 8)
	return bits.OnesCount8(s.bld().pipC[0] & uint8(1<<n-1))
}

// phyBuild reports whether the spell or activation being built carries
// Phyrexian pips (an activated ability's cost:).
func (s *State) phyBuild(k *prep) bool {
	return s.bld().e.kind != seTrigger && s.buildCost0(k).Phyrexian()
}

// hybLifeBuild reports whether the spell or activation being built has hybrid
// pips whose {B} faces its controller may pay with life (kop.HybBlackLife).
func (s *State) hybLifeBuild(k *prep) bool {
	return k.phyMana && s.bld().e.kind != seTrigger && s.buildCost0(k).BlackLife()
}

// phyAllLife reports whether every announced pip of a Phyrexian spell was
// paid with life (the planned witness then pays the mana half).
//
//go:noinline
func (s *State) phyAllLife(k *prep) bool {
	return s.phyBuild(k) && s.phyLifeAnnounced(k) == int(s.bld().pipN)
}

// payPhyrexianLife pays two life per Phyrexian pip announced as life.
//
//go:noinline
func (s *State) payPhyrexianLife(k *prep) {
	if !s.phyBuild(k) && !s.hybLifeBuild(k) {
		return
	}
	if n := s.phyLifeAnnounced(k); n > 0 && !DebugNoPhyrexianLife {
		s.loseLife(k, s.bld().e.ctrl, 2*n)
	}
}

// phyCastPlanSettles reports whether gorge's plan pays a Phyrexian cast's settled
// cost. The seat's plan prices the mana half, none at all for a cost of pips alone,
// and gorge plans again once the pips are answered (rearmAutoPay).
func (s *State) phyCastPlanSettles(k *prep, e *stackEntry, half, settled kop.ManaCost) bool {
	if k.gen != nil && len(k.gen.grantPC) != 0 && !DebugPhyPlanGranted {
		// gorge's plan census has no granted source (an Eldrazi Spawn's {T}
		// under Path of Annihilation beside its own sacrifice)
		var ug avail
		s.availUngranted(k, e.ctrl, &ug)
		if !ug.affords(&settled, pipMaskOf(&settled), int(e.x)) {
			return false
		}
	}
	var chk planner
	chk.dry = true
	s.tapForPK(k, e.ctrl, &half, 0, NoObj, false, false, &chk)
	if chk.needT != 0 && !chk.found {
		return false
	}
	chk = planner{dry: true}
	s.tapForPK(k, e.ctrl, &settled, int(e.x), NoObj, false, false, &chk)
	return chk.found || chk.needT == 0
}

// phyPay taps the sources of a Phyrexian cost no plan settles: the planned
// witness when every pip was paid with life, else gorge's manual CR 601.2g
// window over the resolved cost.
//
// phyPlanHalf is gorge pay.PlanManaHalf (payment_plan.go): the cost without
// its Phyrexian pips. A pip's colour face and its two-life face are both
// answered afterwards by the CR 601.2b pip ask, so the cast planner prices
// this half alone and the offer gate reads affordable when it alone is
// payable.
func phyPlanHalf(cost kop.ManaCost) kop.ManaCost {
	half := cost
	half.Tb, half.Hyb = 0, [len(kop.ManaCost{}.Hyb)]kop.ColorMask{}
	return half
}

// phyOwedPips is half, the planner's price of p's cast of o without its
// Phyrexian pips, with the pips p's life can't pay owed in their colour (CR
// 107.4f, 119.4): beside K'rrik at 2 life, Phyrexian Arena's {1}{B}{B} is at
// least {1}{B}. The prefix search has to find that mana before the cast.
func (s *State) phyOwedPips(k *prep, p uint8, o Obj, mode uint8, half kop.ManaCost) kop.ManaCost {
	c := k.cards[s.objs[o].card].cost
	if mode&2 != 0 {
		c = s.flashbackCostOf(k, o)
	}
	if !c.Phyrexian() || half.Hyb[0] != 0 {
		return half
	}
	pips := kop.ManaCost{Tb: c.Tb, Hyb: c.Hyb}
	for n, l := c.TbN(), max(s.payLife(k, p)/2, 0); n > 0; n, l = n-1, l-1 {
		pips = pips.ResolveTb(l > 0)
	}
	return addCost(half, pips)
}

// phyWitnessCost is what a lowered cast's witness taps for a Phyrexian cost:
// the mana half, as the pips are announced after it (CR 601.2b). Pips the
// life total cannot pay (CR 119.4) are taken in their colour, the fewest that
// leave a payable cost first (gorge potentialPhyrexianPlan).
func (s *State) phyWitnessCost(k *prep, p uint8, av *avail, cost kop.ManaCost) kop.ManaCost {
	return av.phyWitnessAt(cost, s.payLife(k, p))
}

// phyWindowPays reports whether the window that asks cost's Phyrexian pips can
// fund the ones p's life total cannot pay (gorge castPlanPipsOutcome): by an
// energy ability (Solar Transformer's, which the pip ask prices), by a filter
// activated there (CR 601.2g: Fetid Heath's {B}{B} over a Gate's {W}, for Vault
// Skirge's pip), or by a tap-another source (Saruli Caretaker), which gorge
// counts by amount alone and only when the source has no mana ability it does
// price: Phyrexian Tower's {B}{B}, a sacrifice, is left to the player on every
// planned payment. The pips take life for as many as it can pay, fewest
// last. av is the census without those sources: beside no source to add, its amount alone pays no pip's colour (Mountain, the
// Tower's {C} and Cephalid Coliseum's {U} for Dismember at 1 life).
func (s *State) phyWindowPays(k *prep, p uint8, av *avail, cost kop.ManaCost) bool {
	n := cost.TbN()
	afford := min(max(s.payLife(k, p)/2, 0), n)
	var tx avail
	if tapX := s.tapXCensusGap(k, p); tapX.any() {
		tx = *av
		added := DebugPhyAmountAlone || s.scriptGaps(k, p).any() // (Bloom Tender: gorge counts what it can make by amount too)
		for b := tapX; b.any(); b = b.rest() {
			if !DebugPhyGapPricedTwice && s.windowCanTap(k, b.first()) {
				continue // Phyrexian Tower: av holds its {C}, and a tapped source pays no second {T} (CR 118.3)
			}
			if ab := k.tapXAbOf(s.cardAt(b.first())); ab != nil {
				addTapXUnits(&tx, ab)
				added = true
			}
		}
		c := cost
		for i := 0; i < n; i++ {
			c = c.ResolveTb(i < afford)
		}
		if added && tx.affordsAnyColor(&c, 0) {
			return true
		}
	}
	for l := afford; l >= 0; l-- {
		c := cost
		for i := 0; i < n; i++ {
			c = c.ResolveTb(i < l)
		}
		if s.energyUnitPays(k, p, &c) ||
			k.gen != nil && k.gen.anyFilt && s.faceReachFilters(k, p, av, &c, 0, NoSlot) {
			return true
		}
	}
	return false
}

// DebugPhyAmountAlone counts av's amount whatever its colours, with no tap-another source to add (mutation tests).
var DebugPhyAmountAlone bool

// phyWitnessNow is phyWitnessCost over the census as it stands, for a hybrid
// resolution whose {B} pips turned Phyrexian (kop.HybBlackLife); any other
// cost is unchanged.
func (s *State) phyWitnessNow(k *prep, p uint8, cost kop.ManaCost) kop.ManaCost {
	if cost.Hyb[0] == 0 {
		return cost
	}
	var av avail
	s.availFor(k, p, &av)
	return s.phyWitnessCost(k, p, &av, cost)
}

// phyWitness is phyWitnessNow over a and its life.
func (a *avail) phyWitness(cost kop.ManaCost) kop.ManaCost {
	if cost.Hyb[0] == 0 {
		return cost
	}
	return a.phyWitnessAt(cost, int(a.life))
}

func (a *avail) phyWitnessAt(cost kop.ManaCost, life int) kop.ManaCost {
	n := cost.TbN()
	afford := max(life/2, 0)
	if afford >= n {
		return phyPlanHalf(cost)
	}
	var c kop.ManaCost
	for l := afford; l >= 0; l-- {
		c = cost
		for i := 0; i < n; i++ {
			c = c.ResolveTb(i < l)
		}
		if a.affordsPlain(&c, pipMaskOf(&c), 0) {
			break
		}
	}
	return c
}

// phyCastGateAffords is the offer gate's affordability read for p's cast of
// card c at cost over cav: the printed cost when its own is affordable, else
// — for a Phyrexian cost — the cost again over the cast window's census
// (availCastWindowFor, availWinCol) when the pip-free mana half, gorge
// pay.PlanManaHalf, is affordable at all (CR 601.2b: each pip's face is
// announced afterwards, so the offer prices the whole cost with the
// assignment the announcement will find).
//
// CR 107.4f / CR 119.4 bound a two-life face by the payer's life (the
// affordsTb guard), so at 1 life every pip must be paid with its colour. A
// colour face is still payable from a damage-painful source the offer
// census holds out at 1 life — paying the pain is legal, if lethal — and the
// window's census counts it (dr-mbc-baab pair 141, Porcelain Legionnaire at
// 1 life). The pip-free half alone is not enough: a cost whose pips need
// colour units the census does not have withholds the cast even when its
// generic half is affordable (phyact seed 510, Moltensteel Dragon's two
// {R/P} at 1 life from three Mountains and an Island).
func (s *State) phyCastGateAffords(k *prep, p uint8, cav *avail, cost *kop.ManaCost) bool {
	if cav.affords(cost, pipMaskOf(cost), 0) {
		return true
	}
	if !cost.Phyrexian() {
		return false
	}
	h := phyPlanHalf(*cost)
	if !cav.affords(&h, pipMaskOf(&h), 0) {
		return false
	}
	if !k.painMana {
		return false // no damage-painful source the offer census dropped
	}
	if s.oneLife() {
		return false // what cav leaves out is damage that would take the last life, and no plan does that (mana.go)
	}
	// cav counts every payment whose damage leaves the life its pips take, so
	// here each pip takes its colour (CR 119.4, 601.2g-h).
	c := *cost
	if !DebugPhyPainApart {
		for n := c.TbN(); n > 0; n-- {
			c = c.ResolveTb(false)
		}
	}
	var w avail
	s.availCastWindowFor(k, p, &w)
	return w.affords(&c, pipMaskOf(&c), 0)
}

// phyHalfPlanned reports whether gorge's planner prices plain cast a's Phyrexian
// cost over the printed sources: it prices the cost's pip-free mana half alone
// (pay.PlanManaHalf; the pips are answered after it, CR 601.2b), so the autopay
// surface keeps a cast whose half the printed sources pay even when the whole
// cost needs a census gap's unit (a Saruli Caretaker's relaxed any-colour unit
// for the fifth mana of {4}{G/P}{G/P} at two life). The prefix search then
// decides the cast like any other potential play.
func (s *State) phyHalfPlanned(k *prep, p uint8, a Action) bool {
	o := Obj(a.Source())
	c := s.objs[o].card
	if !k.cards[c].cost.Phyrexian() {
		return false
	}
	// The half the cast planner funds is its COMPOSED cost without the pips
	// (plannedCastCost: the printed cost re-priced by every live cost static,
	// then the Phyrexian bits cleared), not the printed cost: Sphere of
	// Resistance's surcharge is part of the half, and pricing the printed
	// half let the autopay surface keep a cast gorge's planner calls
	// insufficient (Pith Driller's {5} half beside five net sources).
	half, ok := s.plannedCastCost(k, p, o, 0)
	if !ok {
		return false
	}
	saved := s.g.availX
	s.g.availX = availWalk
	var av avail
	s.availFor(k, p, &av)
	s.g.availX = saved
	if !DebugPhyWitnessWhole {
		// the pips the life total cannot pay are mana too (phyWitnessCost),
		// made by a printed source or in the window that settles them
		plain := half
		if pain := s.halfPain(k, p, &plain); pain > 0 {
			life := s.pl[SeatIx(p)].life
			s.pl[SeatIx(p)].life -= int16(pain) // gone before the pips are paid (gorge castPlanPipsOutcome)
			defer func() { s.pl[SeatIx(p)].life = life }()
		}
		half.Tb, half.Hyb = k.cards[c].cost.Tb, k.cards[c].cost.Hyb
		whole := half
		half = s.phyWitnessCost(k, p, &av, half)
		if av.affords(&plain, pipMaskOf(&plain), 0) && s.phyWindowPays(k, p, &av, whole) {
			return true
		}
	}
	return av.affords(&half, pipMaskOf(&half), 0)
}

// halfPain is the damage the planner's payment of a cast's pip-free half deals p while life is left after it.
func (s *State) halfPain(k *prep, p uint8, half *kop.ManaCost) int {
	if DebugPhyHalfFree || !k.painMana || int(s.pl[SeatIx(p)].life) > s.painOpen(k, p)+2*len(half.Hyb) {
		return 0 // the pips can take their life whatever the plan costs
	}
	if s.scriptGaps(k, p).any() {
		return 0 // a source the planner doesn't price (Bloom Tender) may make the pip that life no longer pays: gorge lets the cast stand
	}
	var pk planner
	pk.dry, pk.try, pk.noGrant = true, true, true
	c := *half
	s.tapNeed(&pk, p, &c, 0, false)
	if pk.needT == 0 {
		return 0
	}
	s.planTiered(k, p, &pk, NoObj)
	if n := pk.bestPain(); pk.found && n < int(s.pl[SeatIx(p)].life) {
		return n
	}
	return 0
}

// DebugPhyHalfFree leaves that damage out (mutation tests).
var DebugPhyHalfFree bool

// phyAbilityMana pays a Phyrexian activation: the plan for the cost its pips
// settled, armed on the mana half; the manual window when none exists
// (mana_phyrexian.go). It reports whether the payment settled. A cost the
// window cannot fund (a colour face whose only funder is a census gap the
// window skips, as at 1 life with no source of the pip's colour) is left to
// the caller to reverse, as gorge reverses an activation it cannot pay
// (CR 733.1): the pip ask offered the face, but the payment is not owed.
//
//go:noinline
func (s *State) phyAbilityMana(k *prep, e *stackEntry, cost *kop.ManaCost, saved *[len(build{}.picks)]uint8) bool {
	a := &k.t.Cards[e.card].Abilities[e.ab]
	half := s.abPlannedCost(k, a, s.srcSlot(), e.ctrl) // the offer's price: Etherium Pteramander's {6} less {1} an artifact
	half.Tb, half.Hyb = 0, [len(kop.ManaCost{}.Hyb)]kop.ColorMask{}
	if s.abilityPlanSettles(k, e, half, half, *cost, saved) {
		s.tapFor(k, e.ctrl, cost, int(e.x), NoObj)
		return true
	}
	return s.phyPay(k, e.ctrl, cost, int(e.x), NoObj)
}

// phyPay pays a Phyrexian cost through the manual window and reports whether
// the cost is settled: a window that ran out of useful sources leaves the
// payment owed (an activation's caller reverses it, keeping the window's taps
// and floating mana, CR 733.1).
func (s *State) phyPay(k *prep, p uint8, cost *kop.ManaCost, x int, exclude Obj) bool {
	if s.phyAllLife(k) || s.oneLife() && s.phyPlanned(k, p, cost, x, exclude) {
		s.tapFor(k, p, cost, x, exclude)
		return true
	}
	if s.planFees() && s.phyPayEnergy(k, p, cost, x, exclude) {
		return true
	}
	return s.phyPayWindow(k, p, cost)
}

// phyPayWindow is phyPay's window.
func (s *State) phyPayWindow(k *prep, p uint8, cost *kop.ManaCost) bool {
	if !s.phyWindowReach(k, p, cost) && !s.phyFilterReach(k, p, cost) {
		return false // a face only a filter could make: gorge's window never opens, it reverses
	}
	// The window's pick is the first useful source in battlefield order and
	// its owed colour (or the restricted ability that makes it), as gorge's
	// manual window answers. The clamp is the window's offer gate: a source
	// that makes no colour the cost still owes does not tap for nothing.
	ok, held := s.windowTapRiderUseful(k, p, cost, cost, true, false)
	for c := range held {
		s.pl[p].pool[c] += held[c]
	}
	if s.winPaused() {
		return true // a tap-another pick is pending: the payment runs on when it answers
	}
	return ok && s.windowSpellSettled(k, p, cost, false)
}

// phyPayEnergy pays a Phyrexian cost with a source whose mana costs energy or counters, where neither the planner nor the window
// does: Dismember's {1}{B}{B} from Swamp, Solar Transformer for an energy and any other land. The window takes each source's first
// ability, so it tapped Solar Transformer for {C} and the cast was taken back, though the player may activate the other (CR 601.2g,
// 605.3a). A payment that leaves the player alive is looked for first.
//
//go:noinline
func (s *State) phyPayEnergy(k *prep, p uint8, cost *kop.ManaCost, x int, exclude Obj) bool {
	if DebugPhyNoEnergy || !k.ctrMana || !s.scriptCtr(k, p).any() || s.phyPlanned(k, p, cost, x, exclude) {
		return false
	}
	t := s.fork()
	defer s.unfork()
	if t.phyPayWindow(k, p, cost) || t.winPaused() {
		return false
	}
	owed := s.buildLifeOwed(k, p)
	fs := feeSearch{k: k, p: p, cost: cost.AtX(x), stalled: s.g.stalled}
	for _, fs.least = range [2]int16{int16(owed + 1), int16(owed)} { // (0 life still pays, if nothing else does: CR 119.4, 704.3)
		fs.nodes = spareNodes
		if t.CopyFrom(s); fs.counters(t, 0, feeCounters) {
			s.CopyFrom(t)
			return true
		}
	}
	return false
}

// DebugPhyNoEnergy leaves such a cost to the window (mutation tests).
var DebugPhyNoEnergy bool

// phyPlanned: the planner pays cost, the life its pips take kept. The window
// would tap a painful land first and deal that life in damage.
func (s *State) phyPlanned(k *prep, p uint8, cost *kop.ManaCost, x int, exclude Obj) bool {
	pk := planner{dry: true, try: true}
	c := *cost
	s.tapForPK(k, p, &c, x, exclude, false, false, &pk)
	return pk.found
}

// phyFilterReach: some filter (Bog Initiate's "{1}: Add {B}.", Selesnya
// Signet's "{1}, {T}: Add {W}{G}.") makes the potential pool pay cost, so
// gorge's stranded check lets the window open (its PotentialMana fixpoint
// prices the filter's own production, potential_repeat_fee.go) though the
// printed sources do not reach it. The window then lists no filter that cannot help (windowFeeStalls)
// and the cast is reversed when it ends short (CR 733.1; phyFilterStranded).
func (s *State) phyFilterReach(k *prep, p uint8, cost *kop.ManaCost) bool {
	if k.gen == nil || !k.gen.anyFilt {
		return false
	}
	var av avail
	s.availPotential(k, p, &av)
	return av.affords(cost, pipMaskOf(cost), 0)
}

// phyFilterStranded: the Phyrexian cost is reachable only through a repeatable
// filter (phyFilterReach), so a window that leaves it unpaid reverses the cast,
// as gorge's does when the player is done (CR 733.1).
func (s *State) phyFilterStranded(k *prep, p uint8, cost *kop.ManaCost) bool {
	return !s.phyAllLife(k) && !s.phyWindowReach(k, p, cost) && s.phyFilterReach(k, p, cost)
}

// phyWindowReach reports whether the payment's own pool, the untapped printed
// sources, the deferred sources the window can tap (a TriggersWhenSpent$ mana
// ability the planner's census omits, mana_deferred.go), the restricted mana it
// may spend and the restricted sources whose mana it admits reach cost. The
// check is the window's opening condition, not
// the offer's: a colour face only a paid filter could make (pair 11's
// Souleater beside School of the Unseen) leaves gorge's window unopened, so
// the activation reverses with no taps; the filter never pays a pip the
// planner did not plan.
func (s *State) phyWindowReach(k *prep, p uint8, cost *kop.ManaCost) bool {
	var av avail
	s.availFor(k, p, &av)
	// the planner's census omits a deferred source (Gilanra's {G}), but the
	// window can tap it, and the pip ask that announced the face counted it
	// (mana_deferred.go)
	s.addDeferredUnits(k, p, &av)
	s.addPipTapsDefer(k, &s.bld().e, &av) // a Taps-deferred source too (mana_pipstapsdefer.go)
	if !DebugPhyWindowPlainReach {
		s.widenPipCtrSecond(k, p, &av) // and an energy ability's colours (Solar Transformer), as the ask did
	}
	// a Combo Any source (Axebane Guardian) is no planner unit, but the window
	// taps it for its amount of any colour (windowComboTap, mana_comboany.go)
	if k.gen != nil && k.gen.anyComboAny && s.g.availX&3 == 0 {
		s.availCA(k, p, &av)
	}
	if av.affords(cost, pipMaskOf(cost), 0) {
		return true
	}
	if s.rbAny(p) {
		d := s.payDescNow(NoObj)
		if m := s.restrFloatAdmits(k, p, &d); m != 0 {
			s.restrAvailAdd(p, m, &av)
		}
	}
	if av.affords(cost, pipMaskOf(cost), 0) {
		return true
	}
	// an untapped restricted source (Gwenna's creature-only {R}) is the
	// clamped window's pick: the pending payment admits its mana (CR 106.6),
	// whether a plain restricted source or a wide any-colour one.
	if k.restrSrc && s.restrFaceAffords(k, p, cost, &av, 0) {
		return true
	}
	return k.gen != nil && k.gen.anyMultiR && s.wideFaceAffords(k, p, cost, &av, 0)
}

// Mutation-test switches (dirac/oracle TestMH3PaymentMutations): each restores
// the reading before Dismember joined the MH3 pool.
var (
	// DebugPhyPoolNoLife prices the floating pool without the two-life faces.
	DebugPhyPoolNoLife bool
	// DebugPhyWindowPlainReach leaves an energy ability's colours out of the
	// window's opening check.
	DebugPhyWindowPlainReach bool
	// DebugPhyWitnessWhole taps a lowered cast's witness for its pips' colours
	// too (Coram, the Undertaker's Dismember from the graveyard).
	DebugPhyWitnessWhole bool
	// DebugPhyGapPricedTwice adds Phyrexian Tower's {B}{B} to its {C} when the
	// autopay surface prices a pip the life total cannot pay (K'rrik at 1 life).
	DebugPhyGapPricedTwice bool
	// DebugPhyImproviseWindow pays a cast whose improvise was declined
	// through the manual window, whatever its pips settled.
	DebugPhyImproviseWindow bool
)

// DebugNoPhyrexianLife drops the two-life payment (the phy mutation test).
var DebugNoPhyrexianLife bool

// phyActAffords is a Phyrexian activation's offer gate (CR
// 107.4f, CR 119.4): offered when some assignment of its pips, each paid
// with its colour or two life, is payable: the life faces at most the
// activator's life (two each; a player can pay life only up to their life
// total) and the resolved mana cost affordable from av. gorge (from
// cr-phyrexian-activation-low-life, 81fb97473) plans the cost with its first
// k pips as life for each affordable k; every corpus activation's pips share
// one colour, where that is the same set of assignments. gorge's witness
// prices the mana half with its planner, which reaches a census-gap source's
// unit through the script route (Hall of Tagsin's "{1}, {T}: Add one mana of
// any color"), so the gate counts what av carries, gap units included.
//
// A storage battery (Subterranean Hangar) is a census gap, but its live
// counters are real mana and the planner prices them (mana_countercost.go
// storeGap): the real offer's gate reads them beside the plain units, or a
// second activation its counters pay is withheld (pair 149). The plain
// probes (availPlain: plainOptions and the other probe walks, which model
// gorge's planner) read without them — the planner reaches a battery only
// through the script route, so a play its probes list runs unscripted and
// the battery is never activated (pair 149).
//
//go:noinline
func (s *State) phyActAffords(k *prep, sl Slot, a *kop.Ability, p uint8, c kop.ManaCost, av *avail) bool {
	if k.gen != nil && s.g.availX&availPlain == 0 {
		var store avail
		store = *av
		if s.phyStoreUnits(k, p, &store) {
			av = &store
		}
	}
	n := min(c.TbN(), 5)
	life := s.payLife(k, p)
	base := c
	base.Tb, base.Hyb = 0, [len(kop.ManaCost{}.Hyb)]kop.ColorMask{}
	for m := 0; m < 1<<n; m++ { // bit i set: pip i paid with two life
		// no two-life face pays 0 life, payable at any life total, zero or
		// negative included (Platinum Angel; CR 119.4)
		l := 2 * bits.OnesCount8(uint8(m))
		if l > 0 && s.oneLife() && a.Cost.Flags&kop.CostPayLife != 0 {
			l += lifeCostOwed(&a.Cost) // the cost's own life beside the pips' (cost_lifeonce.go)
		}
		if l > 0 && l > life {
			continue
		}
		r := base
		for i := 0; i < n; i++ {
			if m&(1<<i) == 0 {
				r.Pips[c.TbCol(i)]++
			}
		}
		av := av
		if s.oneLife() {
			var u avail
			av = av.besidePips(l, &u)
		}
		if s.abilityAffords(k, sl, a, &r, av) {
			return true
		}
	}
	return false
}

// DebugPhyGraveShared prices a graveyard ability's Phyrexian pips and a
// source's pain from one life total (mutation tests).
var DebugPhyGraveShared bool

// phyGraveAffords is phyActAffords for an ability activated from the graveyard
// or exile: a life payment and a source's own pain are priced apart, as on the
// battlefield.
func (s *State) phyGraveAffords(k *prep, p uint8, c *kop.ManaCost, av *avail) bool {
	if DebugPhyGraveShared || !k.phyMana || !c.Phyrexian() {
		return false
	}
	n := min(c.TbN(), 5)
	life := s.payLife(k, p)
	base := *c
	base.Tb, base.Hyb = 0, [len(kop.ManaCost{}.Hyb)]kop.ColorMask{}
	for m := 0; m < 1<<n; m++ {
		if l := 2 * bits.OnesCount8(uint8(m)); l > 0 && l > life {
			continue // CR 119.4
		}
		r := base
		for i := 0; i < n; i++ {
			if m&(1<<i) == 0 {
				r.Pips[c.TbCol(i)]++
			}
		}
		if av.affords(&r, pipMaskOf(&r), 0) {
			return true
		}
	}
	return false
}

// phyStoreUnits adds p's untapped storage batteries' live counters to a: each
// removes any number of its counters for that many mana of its colour, and its
// announced X is the counters it holds (mana_countercost.go storeGap). It
// reports whether it added any.
func (s *State) phyStoreUnits(k *prep, p uint8, a *avail) bool {
	added := false
	for b := s.scriptCtr(k, p); b.any(); b = b.rest() {
		sl := b.first()
		ab := k.ctrAbOf(s.cardAt(sl))
		if ab == nil || !kop.StoreManaAb(ab) {
			continue
		}
		if n := min(s.perms[sl].ctrN(s, int(ab.Cost.Ctr)), 255); n > 0 {
			a.addUnits(uint8(ab.ManaColors)&0x3f, uint8(n))
			added = true
		}
	}
	return added
}

// DebugPhyLoweredPlan pays a lowered Phyrexian cast by a new plan instead of
// the manual window (mutation tests).
var DebugPhyLoweredPlan bool

// DebugPhyPlanGranted settles a Phyrexian cast's plan over granted mana
// abilities too (mutation tests).
var DebugPhyPlanGranted bool
