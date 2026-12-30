package dirac

import (
	"math/bits"
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// witnessKeepsTargets is the plain cast's keep-targets guard: gorge offers the
// cast only while some way to pay it leaves the spell a legal target on the
// battlefield. gorge's payment planner prices a plan its census pays outright
// and runs no such check on the payment action (payment_plan.go
// paymentActionsForPriority), so the guard holds only when the census cannot
// pay the cost without the sources whose acquisition consumes a permanent —
// the planner's deferred fee abilities (the Cave of Temptation case below) —
// and the potential planner prices the play only through its witness or a
// scripted prefix, each replayed before it is offered (potential_plan.go
// potentialWitnessReaches, potential_script.go priced).
//
// The census mirror: the census that prices the offer (its script gaps
// included, offerSourcesAfford's gaps read) must pay the composed cost with a
// proper subset of the targets consumed — some plan that leaves a target
// standing to be targeted (CR 601.2c, gorge potential_script.go targetsGone
// at the priced node). Consuming a target buys its sacrifice-bought units —
// the tap-and-sacrifice unit (a Treasure's "{T}, Sacrifice: Add {C}", CR
// 605.1a) and the sacrifice-only one (Tinder Wall's "Sacrifice this: Add
// {R}{R}") — so the test per target t prices the census with t's whole
// production held out and only its non-consuming units put back (a tap-made
// one, or a life-only one: paying life does not leave the battlefield, CR
// 601.2c): the weakest test,
// the plan that consumes every target but t and taps the rest. A target the
// census cannot pay without is stranded by every plan: gorge's
// "unsupported: census_incomplete" verdict for the Stealth Mission cast at
// tail-76 pair 9, whose {2}{U} is paid only by Tinder Wall's sacrifice beside
// Cave of Temptation's "{1}, {T}: Add one mana of any color" (CR 605.3a: the
// ability's own fee is paid from floating mana during spell payment), the
// Wall being the spell's only Creature.YouCtrl target.
//
// The read leaves nothing in the game that later offers read: past its first
// census it runs on a fork (face_castface.go faceWitnessReaches). The tier-1
// census runs in the planner's plain mode (script_gen.go plainOptions) —
// gorge's payment planner prices a plan its own census pays.
//
// planned is true when the offer is the cast's own planned payment
// (FeatPlannedCast): the build announces its targets before bsPay (cast.go
// buildProgram), so a lone source gorge's payment plan uses may sacrifice the
// target already announced (CR 601.2c-h) and the census must price that victim
// (fodderOnlySources). A kicked, surged or potential-line read passes false and
// keeps every hold-out.
func (s *State) witnessKeepsTargets(k *prep, p uint8, c CardID, o Obj, cost *kop.ManaCost, planned bool) bool {
	return s.witnessKeepsSpec(k, p, c, o, tspec(k, c, spellAb(k, c), 0), cost, planned)
}

// witnessKeepsKickedTargets is the guard for the kicked cast: a root the kicked
// cast takes no target for (Expel the Unworthy's mana value 3 or less) strands
// nothing, and the slot it owes instead is the one to keep (CR 601.2b, 601.2c).
func (s *State) witnessKeepsKickedTargets(k *prep, p uint8, c CardID, o Obj, cost *kop.ManaCost) bool {
	ab := spellAb(k, c)
	sp := tspec(k, c, ab, 0)
	if sp != nil && int(ab) < len(k.t.Cards[c].Abilities) && k.t.Cards[c].Abilities[ab].NModes == 0 && sp.TFlags&kop.TgfKickedRange != 0 && sp.MinKicked == 0 && !DebugKickedRootKept {
		a := &k.t.Cards[c].Abilities[ab]
		sp = nil
		for i := 1; i < int(a.NTargets) && sp == nil; i++ {
			t := &a.Targets[i]
			owes := staticSlotMin(t) > 0
			if t.TFlags&kop.TgfKickedRange != 0 {
				owes = t.MinKicked > 0
			}
			if owes && !t.UpTo && t.TFlags&kop.TgfAtResolution == 0 {
				sp = t
			}
		}
	}
	return s.witnessKeepsSpec(k, p, c, o, sp, cost, false)
}

// DebugKickedRootKept judges the kicked cast by its unkicked root (mutation test only).
var DebugKickedRootKept bool

func (s *State) witnessKeepsSpec(k *prep, p uint8, c CardID, o Obj, sp *kop.TargetSpec, cost *kop.ManaCost, planned bool) bool {
	if sp == nil {
		return true // no targets: no plan can strand one
	}
	if cost == nil {
		return true
	}
	var t1 avail
	m := s.g.availX
	// a hybrid cost is "cost:hybrid" to the cast planner: the potential
	// planner prices it and replays its witness, so a plan that sacrifices
	// the only target is no way to pay it even when the census pays
	// outright (Strength of the Harvest whose one creature is the Eldrazi
	// Spawn that pays; potentialWitnessReaches, "witness_unreachable")
	hybPot := !planned && cost.Hyb[0] != 0 && cost.Hyb[0] != kop.HybTwobrid && !cost.Phyrexian()
	if !hybPot {
		// nine reads in ten end here, so this census runs without a fork. What it may leave in
		// the game is put back: a stall it ran into and the filter check's remembered answer.
		fbp, stalled, over, win, ctl := s.g.fbp, s.g.stalled, s.over, s.win, s.ctl
		s.g.availX = availPlain
		s.availFor(k, p, &t1)
		s.g.availX = m
		s.g.fbp, s.g.stalled, s.over, s.win, s.ctl = fbp, stalled, over, win, ctl
		if t1.affords(cost, pipMaskOf(cost), 0) {
			return true // the tier-1 census pays: gorge's payment planner prices the cast outright
		}
	}
	f := s.fork()
	defer s.unfork()
	if !hybPot {
		f.g.availX = availPlain
		if f.otherSacCensusPlans(k, p, o, cost, &t1) {
			f.g.availX = m
			return true // as above, one source's sacrifice counted
		}
	}
	f.g.availX = m | availGaps // the offer's own affordability census (legal.go offerSourcesAfford)
	var c0 avail
	f.availFor(k, p, &c0)
	if !c0.affords(cost, pipMaskOf(cost), 0) {
		// the census does not pay the cast at all: its offer, if any comes,
		// is the script routes', and gorge's search strands or funds its own
		// lines. The guard stays out of them, as the plain walk's offer did.
		f.g.availX = m
		return true
	}
	ok := f.specKeepsTarget(k, p, o, sp, cost, planned)
	// A charm's other modes' targets are as good: gorge's castTargetsAvailable
	// takes the cast while any mode keeps a legal target (CR 700.2, 601.2c), so
	// Vandalize's land mode stands when the plan consumes every artifact it
	// could destroy.
	if ab := spellAb(k, c); !ok && ab != 255 {
		a := &k.t.Cards[c].Abilities[ab]
		for j := 1; a.NModes > 1 && j < int(a.NTargets) && !ok; j++ {
			if a.TgtModes[j]&a.TgtModes[0] == 0 {
				ok = f.specKeepsTarget(k, p, o, &a.Targets[j], cost, planned)
			}
		}
		// A mode no target slot covers announces no targets at all (CR 700.2,
		// 601.2c): the payment strands nothing of its requirement, so it keeps
		// the cast announceable the way a standing candidate does -- Destructive
		// Tampering's can't-block mode beside a plan that consumes the Treasure
		// its destroy-artifact mode would target (dr-mbc-aabb pair 116).
		if !ok && a.NModes > 1 {
			var covered uint8
			for i := 0; i < int(a.NTargets); i++ {
				if tm := a.TgtModes[i]; tm == 0 {
					covered = 0xff // a slot without a mode bound announces targets in every mode
				} else {
					covered |= tm
				}
			}
			for mm := 0; mm < int(a.NModes) && !ok; mm++ {
				if covered&(1<<mm) == 0 && !(k.gen != nil && k.gen.anyCharmPick && s.charmPickBarred(a, o, mm)) {
					ok = true
				}
			}
		}
	}
	f.g.availX = m
	return ok
}

// specKeepsTarget is witnessKeepsTargets' per-spec read over the offer's
// census (availX holds availGaps): true when sp has no legal target, a target
// no mana activation takes, or one candidate whose whole production the plan
// can do without. planned passes through to availSansObj.
func (s *State) specKeepsTarget(k *prep, p uint8, o Obj, sp *kop.TargetSpec, cost *kop.ManaCost, planned bool) bool {
	var buf [MaxOptions]TCode
	n, kept := s.specKeeps(k, p, o, sp, cost, planned, &buf)
	return kept || !planned && s.sacFreesTarget(k, p, o, sp, cost, buf[:n])
}

// specKeeps is specKeepsTarget over the board as it stands: the target candidates (buf[:n])
// and whether one of them is kept.
func (s *State) specKeeps(k *prep, p uint8, o Obj, sp *kop.TargetSpec, cost *kop.ManaCost, planned bool, buf *[MaxOptions]TCode) (n int, kept bool) {
	n = s.targetCands(k, sp, p, NoSlot, o, buf)
	if n == 0 {
		return n, true // a cast with no legal target (an X-resolves-to-zero announcement) is cast without one
	}
	if sp.TFlags&kop.TgfBoundsV == 0 && sp.Min > 1 {
		return n, s.minTargetsKept(k, p, o, sp, cost)
	}
	for i := 0; i < n; i++ {
		tc := buf[i]
		if isPlayerOrNone(tc) {
			return n, true // a player target is never on the battlefield to lose
		}
		tobj := Obj(tc)
		if tobj >= MaxObj || s.objs[tobj].zone != kop.ZoneBattlefield {
			return n, true // a stack, graveyard or exile target: no mana activation takes it
		}
		var c1 avail
		if hs, ok := s.consumedAuraHost(k, p, tobj); ok {
			// an Aura target falls off a source the plan sacrifices (CR 704.5m): hold the host out too
			held := s.ctrlM[p]
			s.ctrlM[p] = held.andNot(slotMask{}.with(hs))
			s.availSansObj(k, p, tobj, &c1, planned)
			s.ctrlM[p] = held
		} else {
			s.availSansObj(k, p, tobj, &c1, planned)
		}
		if c1.affords(cost, pipMaskOf(cost), 0) && s.keepsWithFilters(k, p, o, tobj, cost, planned) && s.keepsWithFodder(k, p, tobj, cost, planned) {
			return n, true
		}
	}
	return n, false
}

// ownSacFrees is sacFreesTarget's case where the victim is the source itself: an Eldrazi
// Spawn sacrificed for {C} before the cast (CR 605.3a). It returns that activation.
func (s *State) ownSacFrees(k *prep, p uint8, o Obj, sp *kop.TargetSpec, cost *kop.ManaCost, tcs []TCode) (st freedStep, ok bool) {
	if DebugOwnSacFreesNone {
		return st, false
	}
	var nb [MaxOptions]TCode
	for b := s.anyFreedHostOf(p, k, false); b.any(); b = b.rest() {
		v := b.first()
		if !slices.Contains(tcs, TCode(s.perms[v].obj)) {
			continue
		}
		pc := s.manaPCAt(k, v)
		for m := s.srcMaskAt(pc, v); m != 0; m &= m - 1 {
			st = freedStep{sl: v, gi: -1, sacCol: uint8(bits.TrailingZeros8(m))}
			f := s.fork()
			f.emergeFreedDo(k, p, st)
			ok = f.targetCands(k, sp, p, NoSlot, o, &nb) > 0
			if ok {
				var av avail
				f.availFor(k, p, &av)
				ok = av.affords(cost, pipMaskOf(cost), 0)
				if ok { // and without the freed target: Phyrexian Tower would take it
					f.g.availX |= availGaps
					_, ok = f.specKeeps(k, p, o, sp, cost, false, &nb)
				}
			}
			s.unfork()
			if ok {
				return st, true
			}
		}
	}
	return st, false
}

// targetFreedPrefix makes that activation before the cast a (from hand, bestowed, or by
// flashback) which needs it: paid inside the cast, the Spawn would be the target announced
// (CR 601.2c) and the cast be taken back. A seat without Config.OfferAll has the whole
// payment floated before the cast already.
//
//go:noinline
func (s *State) targetFreedPrefix(k *prep, a Action, p uint8) (ran bool) {
	if !s.offerAll(p) || DebugTargetFreedLate || !s.anyFreedHostOf(p, k, false).any() {
		return false
	}
	o := Obj(a.Source())
	c, zone := s.objs[o].card, s.objs[o].zone
	sp := tspec(k, c, spellAb(k, c), 0)
	var cost kop.ManaCost
	switch {
	case a.Kind() == AkBestow && zone == kop.ZoneHand:
		sp = &k.t.Cards[c].BestowTgt
		cost = s.adjustCostBestow(k, p, c, o, k.t.Cards[c].BestowCost)
	case a.Kind() == AkCast && a.Mode() == 0 && zone == kop.ZoneHand:
		cost = s.featCost(k, p, c, o, k.cards[c].cost)
	case a.Kind() == AkCast && a.Mode() == 2 && zone == kop.ZoneGraveyard:
		cost = s.featCost(k, p, c, o, s.flashbackCostOf(k, o))
	default:
		return false
	}
	if sp == nil {
		return false
	}
	if a.Kind() == AkCast && !DebugTargetFreedCredit {
		// what convoke, improvise and delve pay needs no Spawn (CR 702.51a, 702.66a, 702.126a)
		cost = s.delveOfferCredit(k, p, c, o, zone == kop.ZoneHand, s.convokeCredit(k, p, c, o, cost))
	}
	var buf [MaxOptions]TCode
	for sp0, held := s.sp, s.payHeld(); ; ran = true {
		f := s.fork()
		f.g.availX |= availGaps
		n, kept := f.specKeeps(k, p, o, sp, &cost, false, &buf)
		var st freedStep
		ok := false
		if !kept {
			st, ok = f.ownSacFrees(k, p, o, sp, &cost, buf[:n])
		}
		s.unfork()
		if !ok {
			return ran
		}
		s.emergeFreedDo(k, p, st)
		if s.npend != 0 && held {
			// made before the cast, not while it is paid: its triggers don't wait
			s.pool.payHold = nil
			s.resolvePrefixPlay(k, a, p, sp0, !k.cards[c].instant && !s.castFlash(k, p, c))
			s.pool.payHold = s
		}
	}
}

// DebugTargetFreedCredit leaves the taps' credit out of targetFreedPrefix's price (mutation test only).
var DebugTargetFreedCredit bool

// DebugTargetFreedLate leaves the Spawn to the payment (mutation test only).
var DebugTargetFreedLate bool

// keepsWithFilters reports whether the census that affords cost with the target t kept still
// does when each filter makes its mana in place of its source's own. The gaps census counts
// both (availFilt, a bound for the search), so Arena of Glory's {R}, {T}: Add {R}{R} read as
// a third mana beside one Forest: Strength of the Harvest was offered on the one Eldrazi
// Spawn that had to pay for it, and always taken back. Mana that only the spell o may be
// paid with counts too (CR 106.6): White Lotus Hideout's {T} for a Lesson beside its {1}, {T}.
func (s *State) keepsWithFilters(k *prep, p uint8, o, t Obj, cost *kop.ManaCost, planned bool) bool {
	if DebugKeepsFiltersFree || k.gen == nil || !k.gen.anyFilt || s.g.availX&availNoFilt != 0 || !s.scriptFilt(k, p).any() ||
		k.gen.anyMultiR && s.scriptWide(k, p).any() { // (no census counts two restricted mana of any colours)
		return true
	}
	m := s.g.availX
	s.g.availX = m | availNoFilt
	var a avail
	s.availSansObj(k, p, t, &a, planned)
	s.g.availX = m
	return s.faceReachable(k, p, &a, cost, 0) ||
		(k.restrSrc || s.rbAny(p)) && s.restrFallback(k, p, s.objs[o].card, s.restrOriginOfObj(o), cost, &a)
}

// DebugKeepsFiltersFree counts a filter beside its source's own mana (mutation test only).
var DebugKeepsFiltersFree bool

// keepsWithFodder reports whether the census that affords cost with the target t kept still
// does when Phyrexian Tower's victim makes no mana of its own. The census counts the Tower's
// {B}{B} beside the {C} of each Eldrazi Spawn, but sacrificed to the Tower a Spawn is gone
// (CR 601.2h, 701.21a): Glasswing Grace's five mana from two Spawns, the Tower and two lands
// leaves no creature to enchant. It is asked only where every other victim is such a plain
// source and one Tower stands; any other board keeps the census's answer.
func (s *State) keepsWithFodder(k *prep, p uint8, t Obj, cost *kop.ManaCost, planned bool) bool {
	if DebugKeepsFodderTwice {
		return true
	}
	var cs [MaxPerm]Slot
	tower, nc := NoSlot, 0
	for b := s.scriptTapXModelled(k, p); b.any(); b = b.rest() {
		if sl := b.first(); k.tapXAbOf(s.cardAt(sl)).Cost.Flags&kop.CostSac != 0 {
			if tower != NoSlot || !k.tapXSecond(s.cardAt(sl)) {
				return true
			}
			tower = sl
		}
	}
	if tower == NoSlot || tower == s.objs[t].slot || !s.canTapForManaPC(k, tower, &k.cards[s.cardAt(tower)]) {
		return true
	}
	nc = s.tapXCands(k, p, tower, &cs)
	n := 0
	for _, v := range cs[:nc] {
		if v == s.objs[t].slot {
			continue
		}
		if pc := s.manaPCAt(k, v); !pc.manaSacOnly && !pc.manaSac || s.ownSacGrantTap(k, v) != nil || s.bestowedOn(k, v) || s.fodderTriggers(k, p, tower, v) {
			return true
		}
		cs[n] = v
		n++
	}
	if n == 0 {
		return true // (fodderSecondSources has held the {B}{B} out)
	}
	pays := func(s *State, plain bool) bool {
		var a avail
		s.availSansObj(k, p, t, &a, planned)
		if pc := &k.cards[s.cardAt(tower)]; plain {
			a.addUnits(s.srcMaskAt(pc, tower), s.srcYieldAt(k, tower, pc))
		}
		return a.affords(cost, pipMaskOf(cost), 0)
	}
	held := s.ctrlM[p]
	s.ctrlM[p] = held.andNot(slotMask{}.with(tower))
	ok := pays(s, true)
	s.ctrlM[p] = held
	for i := 0; i < n && !ok; i++ {
		f := s.fork()
		f.tapXDo(k, p, tapXStep{sl: tower, cand: cs[i], cand2: NoSlot, col: uint8(bits.TrailingZeros8(uint8(k.tapXAbOf(s.cardAt(tower)).ManaColors))), kind: tapXAct})
		ok = pays(f, false)
		s.unfork()
	}
	return ok
}

// DebugKeepsFodderTwice counts the Tower's victim beside its own mana (mutation test only).
var DebugKeepsFodderTwice bool

// sacFreesTarget: some sacrifice-another source can take a target candidate
// before the cast and that itself leaves the spell a legal target and the rest
// of the mana: the bestowed Aura on the victim is a creature again (Trickster's
// Elk on the only creature, Phyrexian Tower; CR 702.103f, 605.3a).
func (s *State) sacFreesTarget(k *prep, p uint8, o Obj, sp *kop.TargetSpec, cost *kop.ManaCost, tcs []TCode) bool {
	if DebugSacFreesNone {
		return false
	}
	var cs [MaxPerm]Slot
	var nb [MaxOptions]TCode
	if _, ok := s.ownSacFrees(k, p, o, sp, cost, tcs); ok {
		return true
	}
	for b := s.scriptTapXModelled(k, p); b.any(); b = b.rest() {
		sl := b.first()
		if k.tapXAbOf(s.cardAt(sl)).Cost.Flags&kop.CostSac == 0 {
			continue
		}
		for i, n := 0, s.tapXCands(k, p, sl, &cs); i < n; i++ {
			v := cs[i]
			if v == sl || !slices.Contains(tcs, TCode(s.perms[v].obj)) || !s.bestowedOn(k, v) {
				continue
			}
			f := s.fork()
			f.tapXDo(k, p, tapXStep{sl: sl, cand: v, cand2: NoSlot, col: uint8(bits.TrailingZeros8(uint8(k.tapXAbOf(s.cardAt(sl)).ManaColors))), kind: tapXAct})
			ok := f.targetCands(k, sp, p, NoSlot, o, &nb) > 0
			if ok {
				var av avail
				f.availFor(k, p, &av)
				ok = av.affords(cost, pipMaskOf(cost), 0)
			}
			s.unfork()
			if ok {
				return true
			}
		}
	}
	return false
}

// bestowedOn: a creature card stands attached to v as an Aura.
func (s *State) bestowedOn(k *prep, v Slot) bool {
	for b := s.occ; b.any(); b = b.rest() {
		sl := b.first()
		if s.perms[sl].attached == v && k.t.Cards[s.cardAt(sl)].Types&kop.TCreature != 0 && s.typesGen(k, sl)&kop.TAura != 0 {
			return true
		}
	}
	return false
}

// DebugOwnSacFreesNone hides the Aura freed by a mana source's own sacrifice (mutation test only).
var DebugOwnSacFreesNone bool

// DebugSacFreesNone hides the freed Aura (mutation test only).
var DebugSacFreesNone bool

// availSansObj is the walk's census with battlefield object o's whole
// production held out and its non-consuming units put back: the object is out
// only as the sacrifice that acquires its mana (CR 601.2c — the target is
// chosen before the costs are paid; only the sacrifice takes it), and a plan
// may tap it for mana, or pay its life, without consuming it. The census
// counts the slot's production once (availForMode's loop), so holding the
// slot out takes its sacrifice-bought unit with it; the gap units the script
// walk adds beside it (availScript's helpers read the board's masks, not the
// loop's exclusions) stay, as do the units of the targets the plan keeps.
//
// A life-only source ("Pay 3 life: Add {R}", mana_pain.go's prepSoleLifeMana)
// is such a kept unit: it is not tapped and never leaves the battlefield, so
// the guard must price it even when it is the spell's own target. Restoring it
// only when painTight left the units alone keeps the budget model's count
// exact (a binding summed life guard is still the conservative answer).
//
// A sacrifice-another source with no other fodder is held out too
// (fodderOnlySources, which planned narrows).
func (s *State) availSansObj(k *prep, p uint8, o Obj, a *avail, planned bool) {
	sl := s.objs[o].slot
	if fm := s.fodderOnlySources(k, p, sl, planned); fm.any() {
		// a sacrifice-another source whose one fodder is the target has no
		// unit once the plan takes the target for its own cost (CR 601.2c)
		held := s.ctrlM[p]
		s.ctrlM[p] = held.andNot(fm)
		defer func() { s.ctrlM[p] = held }()
	}
	census := func(ex slotMask) { s.availForMode(k, p, a, ex, false) }
	if sm := s.fodderSecondSources(k, p, sl); sm.any() {
		// Phyrexian Tower's {B}{B} with the target its one fodder: its plain
		// {T}: Add {C} is all it makes for a plan that keeps the target
		held := s.ctrlM[p]
		s.ctrlM[p] = held.andNot(sm)
		defer func() { s.ctrlM[p] = held }()
		census = func(ex slotMask) {
			s.availForMode(k, p, a, ex, false)
			for b := sm; b.any(); b = b.rest() {
				t := b.first()
				pc := &k.cards[s.cardAt(t)]
				a.addUnits(s.srcMaskAt(pc, t), s.srcYieldAt(k, t, pc))
			}
		}
	}
	census(slotMask{}.with(sl))
	m := s.g.availX
	s.g.availX = availPlain
	pc := s.manaPCGen(k, sl)
	s.g.availX = m
	if lifeOnlyPain(pc) && !a.pain.on && !pc.manaSac && !pc.manaSacOnly {
		s.addPainAvail(k, sl, pc, p, a, nil, true)
		return
	}
	if g := s.ownSacGrantTap(k, sl); pc.manaSacOnly && g != nil && !s.tapStrands(k, sl) {
		// an Eldrazi Spawn under Path of Annihilation, tapped for the granted
		// mana instead of sacrificed, is still there to be the target
		a.addUnits(s.srcMaskAt(g, sl), srcYield(g))
		return
	}
	if u, ok := s.keptTapGrant(k, sl, pc); ok && !s.tapStrands(k, sl) {
		// Snapping Voidcraw's own {T}: Add {C}{C} or the any-colour {T} that Path of
		// Annihilation gives it: one tap, either ability, and it is still there
		s.addGrantUnit(a, u)
		return
	}
	if pc.manaTap && !pc.manaSac && !pc.manaSacOnly && s.canTapForManaPC(k, sl, pc) && !s.tapStrands(k, sl) {
		if k.painMana && pc.painCol != 0 && pc.painOnly {
			// a kept pain-only source stands as the loop counts it, its
			// TapExtra included and under the summed life guard
			census(slotMask{})
			return
		}
		if k.painMana && pc.painCol != 0 && !pc.painOnly && !a.pain.on {
			// the census unit of a kept pain-tap source is the merged mask
			// its faces make (a Talisman of Unity's "{T}: Add {C}" beside its
			// "{T}: Add {W} or {G}, deals 1 damage" alternative): a plan may
			// tap it for either face without consuming the target (CR
			// 601.2c), so the put-back is the one the availForMode loop
			// counted for the kept source, addPainAvail's merged unit -- not
			// the plain {C} face alone, which would strand a target the
			// coloured face funds
			s.addPainAvail(k, sl, pc, p, a, nil, true)
			return
		}
		a.addUnits(s.srcMaskAt(pc, sl), s.srcYieldAt(k, sl, pc))
	}
}

// keptTapGrant is the unit of a source sl that stays on the battlefield when it has a
// granted {T} mana ability (CR 601.2c, 605.1a): its own {T} ability's face (pc) joined
// with the granted ones', as availGrantJoin joins them for the offer's census. What
// sacrifices the source is left out, and so is a grant whose mana only some spells may
// spend. ok is false when no such grant can be activated now, or when the source's own
// ability costs life (addPainAvail's unit).
//
//go:noinline
func (s *State) keptTapGrant(k *prep, sl Slot, pc *pcard) (u grantUnit, ok bool) {
	if DebugKeptGrantUnread || k.gen == nil || !k.gen.anyContGrant || s.g.noGrant && s.g.availX&availPlain != 0 ||
		pc.painCol != 0 || !s.grantTapNow(k, sl) {
		return u, false
	}
	var gi [maxGrants]int16
	var gu grantUnit
	for i, ng := 0, s.grantIdxs(k, sl, &gi); i < ng; i++ {
		gv := s.grantView(k.gen, gi[i], sl)
		if k.gen.grantRestr[gi[i]] == 0 && gv.manaTap && !gv.manaSac && !gv.grantSac && gv.painCol == 0 && !gv.painLife && s.canTapForManaPC(k, sl, gv) {
			gu.add(s.srcMaskAt(gv, sl), gv.manaN, gv.manaOne)
		}
	}
	if gu.mask == 0 {
		return u, false
	}
	var own grantUnit
	if s.ownManaUsable(k, sl) && pc.manaTap && !pc.manaSac && !pc.manaSacOnly && s.canTapForManaPC(k, sl, pc) {
		own = grantUnit{mask: s.srcMaskAt(pc, sl), n: s.srcYieldAt(k, sl, pc), one: pc.manaOne || dynPairOne(pc)}
	}
	return mergeGrantFace(own, gu), true
}

// DebugKeptGrantUnread leaves the granted {T} ability of a kept target out (mutation test only).
var DebugKeptGrantUnread bool

// tapStrands reports whether tapping the permanent at sl removes it from the
// battlefield by the state-based actions: Castle Raptors's "As long as it is
// untapped, it gets +0/+2" falls to a toughness the marked damage already
// covers, so tapping it for Paradise Mantle's granted "{T}: Add one mana of
// any color" kills it. A target the plan taps for mana is kept only when it
// survives that tap: gorge's prefix search plays the tap and asks the cast
// for a legal target (potential_script.go targetsGone, castTargetsAvailable),
// and the target is then gone. Mirrors mana_grantequip.go's hostGone for the
// play's own Equipment, whose host dies to the same tap.
func (s *State) tapStrands(k *prep, sl Slot) bool {
	if sl == NoSlot || sl >= MaxPerm || s.perms[sl].flags&pfTapped != 0 {
		return false
	}
	c := s.fork()
	c.touchSl(sl) // the fork sets pfTapped directly: the scan's clean-board cache must see the tap
	c.perms[sl].flags |= pfTapped
	c.sba(k)
	gone := !c.occ.has(sl)
	s.unfork()
	return gone
}

// minTargetsKept is specKeepsTarget for a slot that announces at least
// sp.Min targets ("six target nonland permanents", Aether Gale), read the way
// gorge reads it: not by asking whether some plan keeps Min candidates but by
// the plan its search prices. Gorge's prefix search (potential_script.go
// priced) plays the script's taps, asks the planner for the payment of what
// is left, and refuses the play when that plan consumes permanents
// (witnessReachesMode) unless the cast still offers at the end or announces
// before paying and the candidates the plan did not consume still make a legal
// declaration (witnessAnnouncesBeforePaying, survivorsCanTarget, CR 601.2c-h);
// a keep-sources plan (potentialWitnessKeeping) is the remaining way. The mirror
// plays the same script on a fork (scriptPrefix), plans the payment on a second
// (tapForPK, try), and counts the candidates the plan left standing
// (targetsKept). A plan that is not found, or consumes nothing, strands no
// candidate.
func (s *State) minTargetsKept(k *prep, p uint8, o Obj, sp *kop.TargetSpec, cost *kop.ManaCost) bool {
	// potentialWitnessKeeping, and the search's own deeper nodes: a plan that
	// keeps every sacrificing source pays the cost with the gaps' mana (the
	// offer's census, availGaps), so no consumption strands a candidate
	held := s.sacSourcesHeld(k, p)
	var av avail
	s.availFor(k, p, &av)
	s.ctrlM[p] = s.ctrlM[p].or(held)
	if av.affords(cost, pipMaskOf(cost), 0) {
		return true
	}
	c := s.objs[o].card
	r := s.fork()
	defer s.unfork()
	r.g.availX = availPlain // the planner prices the printed sources (script_gen.go plainOptions)
	if a := MakeAction(AkCast, TCode(o), 0, 0); !s.tkPrefixOn() && r.scriptAny(k) {
		// gorge never nests its prefix search: a node's options are the plain
		// priority list and potentialPlayVerdict, neither of which searches
		// (potential_script.go childOffers, priced). The search's own plain
		// probe (scriptPrefix's plainOptions) lists the may-play cast again
		// and reads this guard again; that nested read prices the planner's
		// plan where it stands, as gorge's plain list does, instead of
		// replaying the same prefix without end (Lzeutschler/commander_ai
		// issue #5: a fatal stack overflow).
		r.setTkPrefix(true)
		r.scriptPrefix(k, a, p)
		r.setTkPrefix(false)
		if r.npend != 0 {
			r.flushPrefixTriggers(k)
		}
	}
	t := r.fork()
	defer r.unfork()
	n0 := t.npend
	var pk planner
	pk.try = true
	t.tapForPK(k, p, cost, 0, o, false, false, &pk)
	if !pk.found || !plannerConsumesSac(&pk) {
		return true
	}
	return t.spellTargetsFeasible(k, c, p) || r.targetsKept(k, p, sp, t, o) || t.witnessEndsGameWon(k, p, c, n0, &pk)
}

// coldTkPrefix is one flag, set while minTargetsKept plays gorge's prefix
// search on its fork, so a nested keep-targets read prices the plan where it
// stands. A may-play cast with a kind rider is the only offer that reaches the
// read from inside the search's plain probe (its rider-folded cost passes the
// plain census the printed cost fails), so only such a table lays it out. It
// is false whenever the transition loop is at rest.
var coldTkPrefix = newCold[bool]("tkPrefix", func(g *genPrep) int {
	if g.anyMayKind {
		return 1
	}
	return 0
})

func (s *State) tkPrefixOn() bool {
	f := coldTkPrefix.of(s)
	return len(f) != 0 && f[0]
}

func (s *State) setTkPrefix(on bool) {
	if f := coldTkPrefix.of(s); len(f) != 0 {
		f[0] = on
	}
}

// fodderOnlySources: the sacrifice-another mana sources of p's script walk
// (Diamond Kaleidoscope's "Sacrifice a Prism token: Add one mana of any
// color") whose only sacrifice candidate is the permanent at slot t. A cast
// that targets t cannot also fund its cost by sacrificing t, so gorge's prefix
// search (potential_script.go targetsGone) finds no script through them.
//
// A planned read releases a lone source gorge's payment plan uses
// (planOtherSacSource, a plain creature victim): that plan pays after the
// targets are announced, so it may take the announced one (CR 601.2c-h). Two or
// more such sources over the one victim stay held: gorge's search can spend two
// of them, names no distinct victims and offers nothing (pay.AssignPlanVictims;
// two Ashnod's Altars beside Captivating Gyre's only target). Every other
// sacrifice source (the Kaleidoscope's Prism token) stays held.
func (s *State) fodderOnlySources(k *prep, p uint8, t Slot, planned bool) slotMask {
	var fm, byPlan slotMask
	nByPlan := 0
	var cs [MaxPerm]Slot
	for b := s.scriptTapXModelled(k, p); b.any(); b = b.rest() {
		sl := b.first()
		// a source with a plain mana ability beside its sacrifice (Phyrexian
		// Tower's {T}: Add {C}) still has a unit without the target: masking
		// it whole would withhold a cast gorge's search funds through it
		// (fodderSecondSources holds its sacrifice alone)
		if sl == t || k.tapXAbOf(s.cardAt(sl)).Cost.Flags&kop.CostSac == 0 || k.tapXSecond(s.cardAt(sl)) {
			continue
		}
		if s.tapXCands(k, p, sl, &cs) == 1 && cs[0] == t {
			fm = fm.with(sl)
			if planned && s.planOtherSacSource(k, sl) {
				byPlan = byPlan.with(sl)
				nByPlan++
			}
		}
	}
	if nByPlan == 1 {
		fm = fm.andNot(byPlan)
	}
	return fm
}

// fodderSecondSources: the untapped plain-and-sacrifice sources (Phyrexian
// Tower) of p's script walk whose only sacrifice candidate is the permanent at
// slot t.
func (s *State) fodderSecondSources(k *prep, p uint8, t Slot) slotMask {
	var fm slotMask
	if DebugFodderSecondKept {
		return fm
	}
	var cs [MaxPerm]Slot
	for b := s.scriptTapXModelled(k, p); b.any(); b = b.rest() {
		sl := b.first()
		if sl != t && k.tapXSecond(s.cardAt(sl)) && k.tapXAbOf(s.cardAt(sl)).Cost.Flags&kop.CostSac != 0 &&
			s.canTapForManaPC(k, sl, &k.cards[s.cardAt(sl)]) && s.tapXCands(k, p, sl, &cs) == 1 && cs[0] == t && !s.fodderTriggers(k, p, sl, t) {
			fm = fm.with(sl)
		}
	}
	return fm
}

// fodderTriggers: sacrificing t to the mana source at sl sets off a trigger.
// gorge's search lets it resolve before the cast, and it may make another
// target (Indebted Spirit's afterlife token), so the source stays counted.
func (s *State) fodderTriggers(k *prep, p uint8, sl, t Slot) bool {
	f := s.fork()
	defer s.unfork()
	n := f.npend
	f.tapXDo(k, p, tapXStep{sl: sl, cand: t, cand2: NoSlot, col: uint8(bits.TrailingZeros8(uint8(k.tapXAbOf(s.cardAt(sl)).ManaColors))), kind: tapXAct})
	return f.npend != n || f.sp != s.sp
}

// DebugFodderSecondKept counts Phyrexian Tower's {B}{B} for a cast whose only
// target is the one creature it could eat (mutation test only).
var DebugFodderSecondKept bool

// plainCensusPays reports whether p's tier-1 census (availPlain: the pool and
// the printed sources, no gaps and no grants) pays cost outright. gorge's
// payment planner then prices the cast and attaches its planned payment
// (payment_plan.go paymentActionsForPriority), which runs no witness replay:
// the oracle plays that plan at payment (CR 601.2g-h), after the targets, and
// no prefix search runs. A plan that sacrifices more sources than the replay's
// wait budget lets resolve (Pain Distributor's trigger for each of five
// Treasures, witnessWaits) is still the planned payment, whatever a granted
// source (Rishkar's {T}: Add {G}) could do first.
func (s *State) plainCensusPays(k *prep, p uint8, o Obj, cost *kop.ManaCost) bool {
	f := s.fork()
	defer s.unfork()
	m := f.g.availX
	f.g.availX = availPlain
	var av avail
	f.availFor(k, p, &av)
	ok := av.affords(cost, pipMaskOf(cost), 0) || f.otherSacCensusPlans(k, p, o, cost, &av)
	f.g.availX = m
	return ok
}
