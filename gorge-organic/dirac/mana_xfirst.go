package dirac

import (
	"math/bits"
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// The value of X is chosen, and how each Phyrexian pip is paid, before any mana ability is activated for the spell (CR 601.2b,
// 601.2g), so its player taps what that X costs and no more, and no painful land whose damage takes the life a pip needs. The lockstep's oracle taps gorge's plan for the largest X as the cast begins (Config.GorgeLowering), and
// what a smaller X left over was lost.

// DebugXTapsFirst taps for the largest X before X is asked (mutation tests).
var DebugXTapsFirst bool

// DebugTargetTapsFirst taps for the printed cost before the target that changes it is chosen (mutation tests).
var DebugTargetTapsFirst bool

// xAskedFirst: the spell being cast has an {X}, a pip life can pay, a price that depends on its target (Luminous Rebuke taps two lands,
// not five, for a tapped creature: CR 601.2c, 601.2f), escalate (kw_escalate.go), or "pay X life" where lands take life too, and games are played, not compared with gorge (Config.PlanFees): nothing is
// tapped as the cast begins, and the planner pays once they are announced.
func (s *State) xAskedFirst(k *prep) bool {
	if !s.planFees() || DebugXTapsFirst || !s.buildLive() || s.bld().e.kind != seSpell {
		return false
	}
	if s.escalatesFromSources() {
		return true
	}
	cost := s.buildCost(k)
	if cost.X != 0 || cost.Phyrexian() || (s.kickTargetFirst(k, cost) || s.plainTargetFirst(k)) && s.lowerTakesTarget(k) || cost.Hyb[0] == 0 && !DebugTargetTapsFirst && s.spellTgtDep(k, s.bld().e.ctrl, s.bld().e.card, s.bld().e.obj) {
		return true
	}
	pc := s.buildPickCost(k)
	return k.painMana && pc != nil && pc.Flags&kop.CostPayLife != 0 && lifeCostOwed(pc) == 0 // "pay X life": what the lands' damage must leave
}

// DebugKickedTapsFirst makes a kicked cast's mana before its target is chosen (mutation tests).
var DebugKickedTapsFirst bool

// kickTargetFirst: the spell being cast is kicked and has a target, and the plan for its cost sacrifices something. The target is
// chosen first (CR 601.2c, 601.2g), so it may be the Eldrazi Spawn that then pays, for Expel the Unworthy.
func (s *State) kickTargetFirst(k *prep, cost kop.ManaCost) bool {
	e := &s.bld().e
	if !s.planFees() || DebugKickedTapsFirst || e.kind != seSpell || e.flags&sfKicked == 0 || !k.sacMana ||
		cost.X != 0 || cost.Hyb[0] != 0 || cost.Phyrexian() || !s.anySacSource(k, e.ctrl) || s.sacFirstLive() {
		return false
	}
	if ab := spellAb(k, e.card); ab == 255 || k.t.Cards[e.card].Abilities[ab].NTargets == 0 {
		return false
	}
	if k.t.Cards[e.card].HasMultikicker {
		cost = s.multikickWitnessCost(k, cost) // the count is asked later: one payment, as offered
	}
	pk := planner{dry: true, try: true}
	s.tapForPK(k, e.ctrl, &cost, 0, NoObj, false, false, &pk)
	return pk.found && plannerConsumesSac(&pk)
}

// plainTargetFirst is kickTargetFirst for a cast that is not kicked, whatever its plan: Expel the Unworthy from an Eldrazi Spawn
// alone, which Path of Annihilation taps for {W} and which is then sacrificed for {C}.
func (s *State) plainTargetFirst(k *prep) bool {
	e := &s.bld().e
	if DebugPlainTapsFirst || !k.sacMana || e.flags&sfKicked != 0 || !s.anySacSource(k, e.ctrl) || s.sacFirstLive() {
		return false
	}
	return tspec(k, e.card, spellAb(k, e.card), 0) != nil // (an Aura's enchant target too: Imprisoned in the Moon)
}

// DebugPlainTapsFirst makes a plain cast's mana before its target is chosen (mutation tests).
var DebugPlainTapsFirst bool

// lowerTakesTarget: making the mana as the cast begins sacrifices the last thing it could target. Elsewhere its target needn't
// wait, and mustn't: the payment made then may sacrifice an Eldrazi Spawn that only taps now.
func (s *State) lowerTakesTarget(k *prep) bool {
	p, c := s.bld().e.ctrl, s.bld().e.card
	f := s.fork()
	defer s.unfork()
	f.lowerWitnessNow(k, p)
	return !f.spellTargetsFeasible(k, c, p) && (s.bld().e.flags&sfKicked == 0 || !f.kickedWaivedFeasible(k, c, p))
}

// xLateAnswer: the question under way is one the taps of a cast wait for.
func (s *State) xLateAnswer() bool {
	return s.bld().xLate && (s.bld().stage == bsX|0x80 || s.bld().stage == bsPips || s.bld().stage == bsModes && s.escalatesFromSources())
}

// The planner that pays once X is known leaves out some sources the largest-X plan or the payment window takes (a Treasure for a
// colour, a source with a cost of its own). An X only they pay for is still offered, and choosing it makes the mana the old way.

// xLateOptions adds to the X on offer in d those that all the mana together would pay.
//
//go:noinline
func (s *State) xLateOptions(k *prep, d *Decision) {
	defer s.xLateMore(k, d)
	w := trialStates.Get().(*State)
	defer trialStates.Put(w)
	w.CopyFrom(s)
	w.cfg |= cfgNoElide
	w.xLateLower(k)
	var all Decision
	w.StepInto(&all)
	if all.Kind != DkChoose || all.Sub != ChX || all.Player != d.Player {
		return
	}
	var old Decision
	old, d.N = *d, 0
	for i, j := 0, 0; i < int(old.N) || j < int(all.N); {
		switch {
		case j == int(all.N) || i < int(old.N) && old.Options[i].Mode() < all.Options[j].Mode():
			d.add(old.Options[i])
			i++
		case i == int(old.N) || all.Options[j].Mode() < old.Options[i].Mode():
			d.add(all.Options[j])
			j++
		default:
			d.add(old.Options[i])
			i, j = i+1, j+1
		}
	}
}

// DebugXWithoutEach leaves Bloom Tender's mana out of the largest X (mutation tests).
var DebugXWithoutEach bool

// xLateMore adds to the X on offer in d the larger ones the planner pays, one after the other, up to the first it can't. The count
// that bounds X takes one mana ability from each permanent; an Eldrazi Spawn beside Path of Annihilation has two, and beside
// Phyrexian Tower a creature taps and is then sacrificed (CR 601.2g). It leaves out Bloom Tender, whose one mana of each colour among
// its controller's permanents depends on the board (scriptGaps).
func (s *State) xLateMore(k *prep, d *Decision) {
	if d.N == 0 || s.offerM&offerTrial != 0 || k.gen == nil || !(len(k.gen.grantPC) != 0 && s.grantsLive(k)) && !s.feeSacs(k, d.Player).any() && (DebugXWithoutEach || !s.scriptGaps(k, d.Player).any()) {
		return
	}
	w := trialStates.Get().(*State)
	most := s.xResourceCapHi(k, maxXAsk) // an X also paid in life or energy stops at what the player has (CR 119.4)
	for x := int(d.Options[d.N-1].Mode()) + 1; x <= most; x++ {
		a := MakeAction(AkChoose, 0, 0, uint8(x))
		if !s.finishes(&w, a, d.Player) {
			break
		}
		d.add(a)
	}
	trialStates.Put(w)
}

// xLateChosen: X, a pip or an escalate spell's mode is announced. Once all are, if the planner can't complete the cast, the mana is made now as for the largest X.
func (s *State) xLateChosen(k *prep) {
	if s.ctl != ctlBuild || s.phyBuild(k) && s.buildCost(k).Phyrexian() || s.modesUnsettled(k) {
		return // (or a pip or a mode is still to come)
	}
	s.bld().xLate = false
	for last := range 2 {
		ok, asked := s.xLateTry(last)
		if !ok {
			s.xLateLower(k)
			return
		}
		if !asked {
			return
		}
	}
}

func (s *State) xLateLower(k *prep) {
	s.bld().xLate = false
	s.bld().bfl |= bflLowered
	s.lowerWitnessNow(k, s.bld().e.ctrl)
}

// xLateTry completes the cast on a copy.
func (s *State) xLateTry(last int) (ok, asked bool) {
	w := trialStates.Get().(*State)
	defer func() {
		if recover() != nil {
			w, ok, asked = new(State), false, false // left half way through a step
		}
		trialStates.Put(w)
	}()
	w.CopyFrom(s)
	w.offerM |= offerTrial
	w.cfg |= cfgNoElide
	return w.runLine(s.bld().e.ctrl, 255, last, w.undos)
}

// xPlanPay pays an announced X from the planner's plan where games are played, not compared with gorge (Config.PlanFees), and
// reports whether there is one. The manual window that pays it in gorge takes the first useful source, one mana ability each: an
// Eldrazi Spawn beside Path of Annihilation taps or is sacrificed there, while the plan does both (CR 601.2g). A plan that
// sacrifices something is only for what that window can't pay: with a filter it may keep a Treasure (Three Tree Mascot).
func (s *State) xPlanPay(k *prep, e *stackEntry, cost *kop.ManaCost, anyColor bool) bool {
	if !s.planFees() || DebugXTapsFirst || DebugWindowSpendsLife {
		return false
	}
	short := s.restrAdmShortCost(k, e, *cost)
	pk := planner{dry: true, try: true}
	s.tapForPK(k, e.ctrl, &short, int(e.x), e.obj, false, anyColor, &pk)
	if pk.needT != 0 && !pk.found || plannerConsumesSac(&pk) && s.xWindowTry(e, cost) {
		return false
	}
	return s.tapForTry(k, e.ctrl, &short, int(e.x), e.obj, anyColor)
}

// tgtLateMana makes the mana of a cast whose lands waited for its target, once the target has settled its cost, where a source
// can make it more than one way or more than one at a time (the planner counts one printed ability a source). Three ways are tried on copies, and the one that completes the cast with the
// fewest permanents gone, the least mana left over and the fewest taps is taken (CR 601.2g).
func (s *State) tgtLateMana(k *prep, e *stackEntry, cost kop.ManaCost) {
	b := s.bld()
	if !b.xLate || b.tgtPaid || s.sacFirstLive() || k.gen == nil || b.bfl&(bflLowered|bflManaStep|bflMsDone) != 0 || cost.X != 0 || cost.Hyb[0] != 0 || cost.Phyrexian() {
		return
	}
	b.tgtPaid = true
	if len(k.gen.grantPC) == 0 && !k.restrSrc && !k.multiMana {
		pk := planner{dry: true, try: true, rd: s.payDescNow(NoObj), rdSet: true}
		s.tapForPK(k, e.ctrl, &cost, 0, e.obj, false, false, &pk)
		if pk.needT == 0 || pk.found {
			return // one mana a source: any plan is as good
		}
	}
	best, way := [3]int{}, -1
	w := trialStates.Get().(*State)
	for i := range tgtLateWays {
		if got, ok := s.tgtLateTry(&w, i, cost); ok && (way < 0 || slices.Compare(got[:], best[:]) < 0) {
			best, way = got, i
		}
	}
	trialStates.Put(w)
	s.tgtLateWay(k, max(way, 0), cost)
}

// tgtLateCands is affordableTargets for a cast whose lands wait for its target: the targets the planner's sources can pay for, and
// those that the lands tapped beforehand would leave payable (tgtLateLower). dropDeadEnds then takes out the ones no line of play pays
// for, such as an own creature that counts as tapped only because its mana was made first.
func (s *State) tgtLateCands(k *prep, buf *[MaxOptions]TCode, n int) int {
	if s.sacFirstLive() {
		return n // dropDeadEnds tries each: its price may need the sacrifice (mana_sacself.go)
	}
	all := *buf
	m := s.affordableTargetsNow(k, buf, n)
	if m == n {
		return n
	}
	w := trialStates.Get().(*State)
	defer trialStates.Put(w)
	w.CopyFrom(s)
	w.xLateLower(k)
	more := all
	nm := w.affordableTargetsNow(k, &more, n)
	if w.g.stalled != 0 || nm == 0 {
		return m
	}
	own, j := *buf, 0
	for _, c := range all[:n] {
		if slices.Contains(own[:m], c) || slices.Contains(more[:nm], c) {
			buf[j] = c
			j++
		}
	}
	return j
}

// The ways of tgtLateMana.
const (
	tgtLatePlan  = iota // the planner, then the payment window
	tgtLateGrant        // the search that makes granted mana for other casts before they begin: both mana of a Plains under New Horizons
	tgtLateLower        // the taps of a cast that needn't wait, at the cost now known: Tablet of Discovery's mana for instants and sorceries
	tgtLateWays
)

func (s *State) tgtLateWay(k *prep, way int, cost kop.ManaCost) {
	switch way {
	case tgtLateGrant:
		if len(k.gen.grantPC) == 0 || !s.grantsLive(k) {
			return
		}
		var need [kop.NumManaKinds]bool
		for c := range need {
			need[c] = cost.Pips[c] != 0
		}
		var g grantSrch
		if p := s.bld().e.ctrl; s.grantSearch(k, p, &cost, NoSlot, s.payDescNow(NoObj), need, &g) && g.np != 0 {
			s.grantApply(k, &g)
		}
	case tgtLateLower:
		s.xLateLower(k)
	}
}

// tgtLateTry completes the cast one way on a copy: what is gone, floats and is tapped after it.
func (s *State) tgtLateTry(w **State, way int, cost kop.ManaCost) (got [3]int, ok bool) {
	defer func() {
		if recover() != nil {
			*w, ok = new(State), false // left half way through a step
		}
	}()
	t := *w
	t.CopyFrom(s)
	t.offerM |= offerTrial
	t.cfg |= cfgNoElide
	p := s.bld().e.ctrl
	t.tgtLateWay(t.k(), way, cost)
	if ok, _ = t.runLine(p, 255, 0, s.undos); !ok {
		return got, false
	}
	q := SeatIx(p)
	got[0] = s.ctrlM[q].count() - t.ctrlM[q].count()
	got[1] = poolTotal(&t.pl[q])
	for i := range t.rb[q] {
		for _, n := range t.rb[q][i].n {
			got[1] += int(n)
		}
	}
	for m := t.ctrlM[q]; m.any(); m = m.rest() {
		if t.perms[m.first()].flags&pfTapped != 0 {
			got[2]++
		}
	}
	return got, true
}

// xWindowTry reports, on a copy, whether the manual window pays the announced X and its caster lives.
func (s *State) xWindowTry(e *stackEntry, cost *kop.ManaCost) (ok bool) {
	w := trialStates.Get().(*State)
	defer func() {
		if recover() != nil {
			w, ok = new(State), false // left half way through a payment
		}
		trialStates.Put(w)
	}()
	w.CopyFrom(s)
	entry, owed := *e, *cost
	return w.xWindowPay(w.k(), &entry, &owed) && w.pl[SeatIx(e.ctrl)].life > 0
}

// xPlansWithoutPrefix: the cast a has an {X} or escalate, and the planner pays it at X = 0, with one mode, with nothing tapped before. The search that taps for a
// play only granted mana pays then stays away: it takes one mana ability from each source to make a colour, before X or the modes are chosen.
func (s *State) xPlansWithoutPrefix(k *prep, a Action, p uint8) bool {
	if !s.planFees() || DebugXTapsFirst || a.Kind() != AkCast && a.Kind() != AkBestow {
		return false
	}
	esc := k.t.Cards[s.objs[Obj(a.Source())].card].HasEscalate && !DebugEscalatePoolOnly
	if !esc && !s.playCostHasX(k, a) {
		return false
	}
	cost, _, _, ok := s.grantPlayCost(k, p, a, true)
	if !ok || cost.X == 0 && !esc || cost.Phyrexian() || cost.Hyb[0] != 0 {
		return false
	}
	pk := planner{dry: true, try: true, rd: s.grantPayDesc(k, a), rdSet: true}
	s.tapForPK(k, p, &cost, 0, NoObj, false, false, &pk)
	return pk.needT == 0 || pk.found
}

// xDeadlyTaps is the sources left out of the taps for the largest X because their damage would take p's last life (Cephalid Coliseum at
// 1 life): a larger X isn't worth that (rules potentialModeCastPlan's search). As few as that takes, the later ones first; other ones
// when the cost needs those: at 2 life Goblin Negotiation's {R}{R} from Mountain and Barbarian Ring leaves Cephalid Coliseum
// untapped. Nothing, when the cost can't be paid without them.
func (s *State) xDeadlyTaps(k *prep, p uint8, cost *kop.ManaCost) (held slotMask) {
	if !k.painMana {
		return held
	}
	var hurt [deadlyTapsTried]Slot
	n, total := 0, 0
	left := int(s.pl[SeatIx(p)].life) - 1
	for m := s.ctrlM[SeatIx(p)]; m.any(); m = m.rest() {
		sl := m.first()
		pc := s.manaPCAt(k, sl)
		if pc.painCol == 0 || !pc.painOnly || pc.painLife || !s.canTapForManaPC(k, sl, pc) {
			continue
		}
		if n == len(hurt) {
			held.set(sl) // more than are tried: this one stays untapped
			continue
		}
		hurt[n] = sl
		n++
		total += int(pc.painN)
	}
	if total <= left {
		return slotMask{}
	}
	all, more := s.ctrlM[SeatIx(p)], held
	defer func() { s.ctrlM[SeatIx(p)] = all }()
	for out := 1; out <= n; out++ {
		for set := 1<<n - 1; set > 0; set-- { // (the later sources are the higher bits)
			if bits.OnesCount(uint(set)) != out {
				continue
			}
			held = more
			pain := 0
			for i, sl := range hurt[:n] {
				if set>>i&1 != 0 {
					held.set(sl)
				} else {
					pain += int(s.manaPCAt(k, sl).painN)
				}
			}
			if pain > left {
				continue
			}
			s.ctrlM[SeatIx(p)] = all.andNot(held)
			var a avail
			s.availFor(k, p, &a)
			if a.affords(cost, pipMaskOf(cost), 0) || s.restrictedAffords(k, p, cost, &a) {
				return held
			}
			if DebugLastLifePlain {
				return slotMask{}
			}
		}
	}
	return slotMask{}
}

// deadlyTapsTried bounds the painful sources xDeadlyTaps tries in every combination.
const deadlyTapsTried = 5

// restrictedAffords: a and the restricted mana the spell being cast may spend (Sage of the Unknowable's {C} for Kozilek's Command),
// floating or still to be tapped for, pay cost (CR 106.6).
func (s *State) restrictedAffords(k *prep, p uint8, cost *kop.ManaCost, a *avail) bool {
	if !k.restrSrc || !s.buildLive() || s.bld().e.kind != seSpell || DebugLastLifePlain {
		return false
	}
	e := &s.bld().e
	og := s.restrOriginOfEntry(e)
	og.xCost = og.xCost || cost.X > 0
	b := *a
	if s.restrAvail(k, p, e.card, og, &b) && b.affords(cost, pipMaskOf(cost), 0) {
		return true
	}
	d := s.payDescNow(NoObj)
	if restrSrcNone(k.gen.rs, &d, cost, &b, 0) {
		return false
	}
	all, multi, nm := s.restrSrcAvailD(k, p, d, &b, NoSlot, false, cost, 0) // (restrSrcAffords, which may stop the game, is no probe)
	return all.affordsMulti(cost, 0, multi[:nm])
}

// DebugLastLifePlain leaves restricted mana out where a payment is looked for that keeps the last life (mutation tests).
var DebugLastLifePlain bool
