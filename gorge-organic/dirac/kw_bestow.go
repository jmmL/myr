package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Bestow (CR 702.103; gorge rules/bestow.go): the hand offers a
// card printed with K:Bestow a second cast, AkBestow (gorge's "bestowed"
// cast option), for its bestow cost (CardDef.BestowCost). The spell is an
// Aura with enchant creature (CardDef.BestowTgt) and resolves attached to
// its target; if the target is illegal as it begins resolving, it ceases
// to be bestowed and resolves as a creature spell (CR 702.103e). On the
// battlefield the card is an Aura and not a creature while it is attached
// (gorge state.Object.BestowedAttached: attached and printed with bestow,
// whatever way it got attached), and when its host is gone, is not a
// creature or is protected from it, it detaches and stays, a creature
// again (CR 702.103f; gorge attachmentSBAs' bestowed arm).
//
// The extension, all behind genState.anyBestow:
//   - the cast is its own action kind (AkBestow, as AkSneak / AkCastCasualty):
//     every AkCast mode bit 0x01..0x80 is taken, and a separate kind keeps
//     the plain cast's mode byte untouched. Its build is a plain hand cast
//     (beginCast with castFace, which keeps it out of the plain cast's
//     lowering) whose stack entry carries modeBestowed;
//   - stackEntry.mode bit 3 (modeBestowed) on a permanent spell (ab 255,
//     not face down): the modal bits 0..3 are a spell ability's, and a
//     permanent spell has none. buildCost0 prices BestowCost for it and
//     tspecE returns BestowTgt as its slot 0;
//   - from payment on (gorge's pay-time FlagBestowed) the spell's object
//     carries slot slotBestowSpell, as a face-down spell carries
//     slotFaceDownSpell, so a card filter reads it as an Aura and not a
//     creature without a stack walk (matchCardOne: SpellCast triggers,
//     "target creature spell");
//   - typesGen switches Creature to Aura for an attached bestow permanent
//     (bestowTy), and refreshTy keeps those slots on ovGenTy, so typesAt
//     (combat, SBA, filters) reads the switch;
//   - the SBA's Aura arm detaches a bestowed Aura instead of putting it into
//     the graveyard (sbaBestowDetach).

// modeBestowed: stackEntry.mode on a bestowed permanent spell.
const modeBestowed = 1 << 3

// slotBestowSpell is object.slot of a bestowed spell on the stack after
// payment (a stack object's slot is otherwise NoSlot or slotFaceDownSpell).
// placeFrom, unpushSpell and enterNF replace it.
const slotBestowSpell Slot = NoSlot - 2

// bestowedEntry reports whether e is a bestowed permanent spell.
func (e *stackEntry) bestowedEntry() bool {
	return e.ab == 255 && e.kind == seSpell && e.mode&(seFaceDown|modeBestowed) == modeBestowed
}

// tspecE is tspec for stack entry e: a bestowed spell's one target is its
// enchant creature (BestowTgt).
func tspecE(k *prep, e *stackEntry, i int) *kop.TargetSpec {
	if e.mode&(seFaceDown|modeBestowed) == modeBestowed && e.ab == 255 && e.kind == seSpell {
		if i == 0 {
			return &k.t.Cards[e.card].BestowTgt
		}
		return nil
	}
	if e.mode&(seFaceDown|modeMutated) == modeMutated && e.ab == 255 && e.kind == seSpell {
		// a mutating spell's one target is the synthesized mutate target,
		// the kernel read of gorge's hand-built mutateTargetSA (kw_mutate.go)
		if i == 0 {
			return &k.t.Cards[e.card].MutateTgt
		}
		return nil
	}
	if e.kind == seSpell && e.ab < 255 {
		if a := &k.t.Cards[e.card].Abilities[e.ab]; i >= int(a.NTargets) && a.Repeats() {
			// an extra instance of a repeated mode takes its mode's spec (kop/repeat.go)
			if t, ok := a.SlotOwner(e.mode, i); ok {
				return &a.Targets[t]
			}
			return nil
		}
	}
	return tspec(k, e.card, e.ab, i)
}

// offerBestowHand offers hand card o's bestowed cast (gorge
// legal_walk_hand.go: offerCastable at the bestow cost and
// castTargetsAvailable over the synthesized enchant creature SA, with the
// potential play's planner verdict beside them: bestowSacWitness). The
// caller has checked the card's timing, its prohibition and the plain
// cast's gates.
//
//go:noinline
func (s *State) offerBestowHand(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail) {
	if DebugNoBestow {
		return
	}
	cd := &k.t.Cards[c]
	if cd.BestowEvidence != 0 && s.graveTotalMV(k, p) < int(cd.BestowEvidence) {
		return
	}
	bc := s.adjustCostBestow(k, p, c, o, cd.BestowCost) // the reduction applies to an alternative cost too (CR 601.2f)
	og := s.restrOriginOfObj(o)
	og.bestowed = true // an Aura spell: creature-spell-only mana can't pay it (CR 702.103b, 106.6)
	if len(k.gen.grantPC) != 0 && (s.g.availX&availWalk != 0 || k.gen.anyGrantRestr()) {
		// gorge's potential walk counts a restricted mana ability only for a
		// payment its restriction admits (potentialRestrictionAdmits): a
		// hand-barred grant puts no cast on the walk grantCap reads, and no
		// bestowed cast on the offer either (grantCap prices plain casts only;
		// Battery Bearer's {C} beside a nonartifact bestow cost, CR 106.6)
		var ha avail
		s.walkHandAvail(k, p, payDesc{class: pdSpell, card: c, src: NoSlot, og: og}, &ha)
		av = &ha
	}
	tapped := s.altTapsPayBestow(k, p, c, o, og, bc, false, false, av)
	if !tapped && !av.affords(&bc, pipMaskOf(&bc), 0) && (!s.rbAny(p) && !k.restrSrc || !s.restrFallback(k, p, c, og, &bc, av)) {
		return
	}
	if s.castHeldOut(o) {
		return
	}
	if !tapped && s.bestowCreditDeclines(k, p, c, o, &bc) {
		return
	}
	var buf [MaxOptions]TCode
	if k.gen != nil && s.g.probe.kind == 0 {
		// the spell's colours decide what it may enchant: a monocolored Hydra cannot
		// enchant a creature with protection from monocolored (CR 702.16b)
		s.g.probe = probe{kind: probeSpell, src: NoSlot, card: c, ctrl: p}
		defer func() { s.g.probe = probe{} }()
	}
	if !tapped && !s.bestowSacWitness(k, p, c, o, &bc) || s.targetCands(k, &cd.BestowTgt, p, NoSlot, o, &buf) == 0 {
		return
	}
	d.add(MakeAction(AkBestow, TCode(o), 0, 0))
}

// bestowCreditDeclines: a bestowed cast that a convoke, improvise or delve
// credit could help pay (Archway of Innovation's granted improvise) is planned
// by gorge's potential planner WITHOUT the credit, and when that plan is
// insufficient the verdict is "cost:credit", which takes no census fallback
// or prefix search (potentialModeCastPlan, potentialCensusNeeded): the cast
// is offered only when the planner's own census -- no deferred source, such
// as Solar Transformer's energy ability -- or the floating pool pays it.
// A seat that is offered every play is not held to that: the credit is one way
// to pay, never the only one (CR 702.126a), and screenAdded tries the cast.
func (s *State) bestowCreditDeclines(k *prep, p uint8, c CardID, o Obj, bc *kop.ManaCost) bool {
	if s.cfg&(cfgGorgeAutopay|cfgGorgeLowering) == 0 || s.g.availX&availWalk != 0 || s.offerAll(p) && !DebugBestowCreditDeclined {
		return false
	}
	if !s.isImprovise(k, p, c, o, true) && !s.hasConvoke(k, p, c, o, true) && !s.hasCastDelve(k, p, c, o, true) {
		return false
	}
	if s.poolPays(p, bc) {
		return false
	}
	return !s.affordsUngrantedFor(k, p, bc, NoSlot, payDesc{class: pdSpell, card: c, src: NoSlot, og: s.restrOriginOfObj(o)})
}

// DebugBestowCreditDeclined declines it on every menu (mutation tests).
var DebugBestowCreditDeclined bool

// bestowSacWitness mirrors gorge's planner's witness stage for the bestowed
// cast (potential_plan.go's witness check over potentialModeCastPlan's plan):
// a plan whose mana activations sacrifice a source must still leave the
// bestowed spell's enchant-creature target available -- gorge executes the
// witness on a clone and asks whether the play is then offered
// (potentialWitnessReaches), so sacrificing the only enchantable creature is
// not a way to pay -- and a sacrifice that stacks more than the wait budget's
// triggers is not one either (potential_script.go's wait budget). The
// floating pool alone paying the cost is gorge's walk offer
// (legal_walk_hand.go offerCastable), which runs before the planner prices
// the play and runs no witness; kickWitness (mana_sacsource.go) is the
// kicked cast's mirror.
func (s *State) bestowSacWitness(k *prep, p uint8, c CardID, o Obj, cost *kop.ManaCost) bool {
	if s.poolPays(p, cost) || !s.anySacSource(k, p) || (s.offerAll(p) || s.planFees() && !DebugBestowWitnessNarrow) && s.g.availX == 0 {
		return true // (each play is tried where bots and people play: screenAdded, screenNarrow)
	}
	if ok, paid := s.bestowXWitness(k, p, c, o, cost); paid && s.cfg&(cfgGorgeLowering|cfgGorgeAutopay) != 0 {
		return ok
	}
	tmp := s.fork()
	defer s.unfork()
	n0 := tmp.npend
	var pk planner
	pk.try = true
	tmp.tapForPK(k, p, cost, 0, NoObj, false, false, &pk)
	if !pk.found {
		return true
	}
	if plannerConsumesSac(&pk) {
		tmp.settleFreedHosts(k, p)
		var buf [MaxOptions]TCode
		if tmp.targetCands(k, &k.t.Cards[c].BestowTgt, p, NoSlot, o, &buf) == 0 {
			// the witness ate the bestowed spell's only target; a seat with
			// Config.OfferAll sacrifices it first when that frees another (targetFreedPrefix)
			var own [MaxOptions]TCode
			n := s.targetCands(k, &k.t.Cards[c].BestowTgt, p, NoSlot, o, &own)
			_, ok := s.ownSacFrees(k, p, o, &k.t.Cards[c].BestowTgt, cost, own[:n])
			return ok && s.offerAll(p) && s.objs[o].zone == kop.ZoneHand
		}
		if !k.cards[c].instant && !tmp.castFlash(k, p, c) && tmp.counterPayEatsPool(k, n0, pk.needT) {
			// The eat only ends the play gorge takes the script route for:
			// a cost the planner's own census prices (no granted source, a
			// granted ability is no census source; the pool and the printed
			// sources are) is offered with the witness replay searching the
			// trigger's may answer, which declines it and keeps the pool
			// what the plan predicts (witnessReachesMode's answer search). A
			// cost only a granted source completes is priced by the prefix
			// script's completion probe, which lowers with the botpolicy's
			// answers (the may is played as a do) and never reaches the cast.
			var ug avail
			s.availUngranted(k, p, &ug)
			if !ug.affords(cost, pipMaskOf(cost), 0) {
				return false
			}
		}
	}
	return !s.subs[kop.TrigSacrificed].any() || !tmp.witnessOverWaits(k, p, c, o, int(tmp.npend)-int(n0), &pk)
}

// DebugBestowWitnessNarrow is the mutation switch: a narrow menu leaves out a bestow whose first plan sacrifices the only creature it can enchant.
var DebugBestowWitnessNarrow bool

// settleFreedHosts runs the state-based checks on a witness fork whose
// sacrifices took the host of a bestowed Aura or a reconfigured Equipment: it
// comes off and is a creature again (CR 702.103f, 702.151b, 704.5m-n) before
// the play is offered, so it is a target the replayed offer has (Trickster's
// Elk bestowed onto a Nyxborn Hydra that enchanted the Eldrazi Spawn sacrificed
// for the mana, or onto a Rabbit Battery it wore). Not for a caster p whose own
// payment runs no such check either (sbaAfterManaSacrifice).
//
//go:noinline
func (s *State) settleFreedHosts(k *prep, p uint8) {
	if k.gen == nil || !k.gen.anyBestow && !k.gen.anyReconfigure || DebugFreedHostUnsettled || s.payTriggersWait(p) {
		return
	}
	for m := s.g.lingerM; m.any(); m = m.rest() {
		if c := &k.t.Cards[s.cardAt(m.first())]; c.HasBestow || c.HasReconfigure {
			s.sba(k)
			return
		}
	}
}

// DebugFreedHostUnsettled is the mutation switch: a witness reads its targets
// with the lost host's Aura or Equipment still no creature.
var DebugFreedHostUnsettled bool

// counterPayEatsPool reports whether a trigger the witness stacked from n0
// asks an OpIfPaid mana may-pay when it resolves. gorge's lowering waits for
// the stacked trigger to resolve before the cast (payexec: the play waits for
// the stack), the botpolicy's answer plays the may as a do whenever the pool
// covers the cost, and the pool is then no longer what the plan predicts --
// payexec's pool check (ReasonPoolMismatch) ends the witness and the play is
// never offered (the planner's script dead-ends on its completion probe). A
// may whose cost the plan's production could not cover is declined and eats
// nothing: the pool stays what the plan predicts and the play completes.
func (s *State) counterPayEatsPool(k *prep, n0 uint16, needT int) bool {
	for i := int(n0); i < int(s.npend); i++ {
		pt := &s.pend[i]
		if int(pt.card) >= len(k.t.Cards) {
			continue
		}
		cd := &k.t.Cards[pt.card]
		if int(pt.ab) >= len(cd.Abilities) {
			continue
		}
		a := &cd.Abilities[pt.ab]
		if a.Kind != kop.AbTriggered || len(a.Prog) == 0 {
			continue
		}
		if p0 := a.Prog[0]; p0.Op == kop.OpIfPaid && p0.C&0xF == kop.PayMana && int(p0.A.N) <= needT {
			return true
		}
	}
	return false
}

// offerBestowIfPrinted is offerBestowHand for a card printed with bestow.
func (s *State) offerBestowIfPrinted(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail) {
	if k.gen != nil && k.gen.anyBestow && k.t.Cards[c].HasBestow {
		s.offerBestowHand(k, d, p, o, c, av)
	}
}

// offerBestowGrave offers casting p's cards from their graveyard bestowed, for
// a card whose own static grants it (CardDef.BestowGrave, Detective's
// Phoenix's MayPlay$ True ValidSA$ Spell.Bestow; gorge legal_walk_alt.go's
// mayPlaySpellWalk bestow half). The card itself is excluded from the
// CollectEvidence total (CR 601.2a: it is on the stack while costs are paid).
//
//go:noinline
func (s *State) offerBestowGrave(k *prep, d *Decision, p uint8, sorc bool, av *avail) {
	if DebugNoBestow {
		return
	}
	pl := &s.pl[SeatIx(p)]
	have := false
	for i := 0; i < int(pl.graveN); i++ {
		o := pl.grave[i]
		c := s.objs[o].card
		cd := &k.t.Cards[c]
		if !cd.HasBestow || !cd.BestowGrave {
			continue
		}
		if !k.cards[c].instant && !sorc && !s.castFlash(k, p, c) {
			continue // the card's normal timing (CR 601.2)
		}
		if k.gen.anyCantCast && s.castForbidden(k, p, c, o) {
			continue
		}
		if !have {
			s.availFor(k, p, av)
			have = true
		}
		s.offerBestowGraveCard(k, d, p, o, c, av, 0)
	}
}

// offerBestowGraveCard offers graveyard card o's bestowed cast, tgt naming the
// permission: 0 the card's own, retraceTgt retrace (kw_retracealt.go).
//
//go:noinline
func (s *State) offerBestowGraveCard(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail, tgt TCode) {
	cd := &k.t.Cards[c]
	if cd.BestowEvidence != 0 && s.graveTotalMV(k, p)-s.graveMV(k, o) < int(cd.BestowEvidence) {
		return // CR 601.2a: the card itself cannot pay its own evidence cost
	}
	bc := s.adjustCostBestow(k, p, c, o, cd.BestowCost)
	og := s.restrOriginOfObj(o)
	og.bestowed = true
	useAv := av
	if len(k.gen.grantPC) != 0 && (s.g.availX&availWalk != 0 || k.gen.anyGrantRestr()) {
		var ha avail
		s.walkHandAvail(k, p, payDesc{class: pdSpell, card: c, src: NoSlot, og: og}, &ha)
		useAv = &ha
	}
	tapped := s.altTapsPayBestow(k, p, c, o, og, bc, false, false, useAv)
	if !tapped && !useAv.affords(&bc, pipMaskOf(&bc), 0) && (!s.rbAny(p) && !k.restrSrc || !s.restrFallback(k, p, c, og, &bc, useAv)) {
		return
	}
	if s.castHeldOut(o) || !tapped && s.bestowCreditDeclines(k, p, c, o, &bc) {
		return
	}
	if !tapped && !s.bestowSacWitness(k, p, c, o, &bc) {
		return
	}
	var buf [MaxOptions]TCode
	var n int
	if k.gen != nil && s.g.probe.kind == 0 {
		s.g.probe = probe{kind: probeSpell, src: NoSlot, card: c, ctrl: p}
		n = s.targetCands(k, &cd.BestowTgt, p, NoSlot, o, &buf)
		s.g.probe = probe{}
	} else {
		n = s.targetCands(k, &cd.BestowTgt, p, NoSlot, o, &buf)
	}
	if n == 0 {
		return
	}
	d.add(MakeAction(AkBestow, TCode(o), tgt, 0))
}

// beginBestow casts hand card o bestowed, or graveyard card o through retrace
// (kw_retracealt.go), or a card outside the hand through a may-play permission
// (mode castMayPlay; kw_altelsewhere.go). gorge prices the bestowed cast as
// a potential play (altBestow potential) unless the floating pool alone pays
// it, so the oracle lowers it then: the witness's sources (the largest X
// they pay) are tapped first. A cast the pool pays is an ordinary option.
//
//go:noinline
func (s *State) beginBestow(k *prep, o Obj, mode uint8, retrace bool) {
	slot := s.markBestow(o) // the permission it spends and its riders are an Aura spell's (CR 702.103d)
	s.beginCast(k, o, castFace|mode, 0)
	s.objs[o].slot = slot
	if retrace {
		s.bld().e.trigPl = trigPlRetrace // the discard beside the bestow cost (kw_retracealt.go)
	}
	s.bld().e.mode |= modeBestowed
	if s.altTapsBuild(k, s.prio, s.bld().e.card, o) {
		return // the convoke or improvise taps come first (kw_convoke.go)
	}
	if s.bld().convC && s.convCOpen(k, s.prio, o) {
		return // {C} is tapped to be spent as other colours: the payment does it (convCPays, cast_mayconvc.go)
	}
	cost := s.buildCost(k)
	// gorge's planner prices the granted delve's credit (offerPlay's choke
	// point), so the pool gate prices the credited cost too; a twobrid cost
	// is leaf-credited by the gate's avail (gateDelveCredit)
	cost = s.gateDelveCredit(k, s.prio, s.bld().e.card, o, false, cost)
	if s.sneakPoolPays(k, s.prio, s.bld().e.card, o, &cost) || s.bld().convC && s.convCPoolPays(k, s.prio, o, &cost) {
		return
	}
	s.bld().bfl |= bflLowered
	s.lowerWitness(k, s.prio)
}

// bestowPaid marks a bestowed spell's object once its costs are paid
// (gorge's pay-time FlagBestowed): from then on a card filter reads it as
// an Aura spell, not a creature spell (CR 702.103b).
func (s *State) bestowPaid(e *stackEntry) {
	if ob := &s.objs[e.obj]; ob.zone == kop.ZoneStack {
		s.touch(e.obj)
		ob.slot = slotBestowSpell
	}
}

// bestowSpellObj reports whether o is a bestowed spell on the stack, or a
// card being priced as one (adjustCostBestow).
func (s *State) bestowSpellObj(o Obj) bool {
	return s.objs[o].slot == slotBestowSpell
}

// adjustCostBestow is adjustCost for card o's bestowed cast (CR 702.103a):
// the cost statics see the Aura spell it will be, not a creature spell (CR
// 601.2f, 702.103b), so Urza's Incubator takes nothing off it and Charitable
// Levy adds to it. The card wears the bestowed spell's mark for the call; its
// zone stays, for a static that reads where the spell is cast from.
func (s *State) adjustCostBestow(k *prep, p uint8, c CardID, o Obj, cost kop.ManaCost) kop.ManaCost {
	slot := s.markBestow(o)
	cost = s.adjustCost(k, p, c, o, cost)
	s.objs[o].slot = slot
	return cost
}

// markBestow makes card o read as the Aura spell its bestowed cast is (CR
// 702.103d) and returns the slot the caller puts back when it is done.
func (s *State) markBestow(o Obj) Slot {
	slot := s.objs[o].slot
	s.objs[o].slot = slotBestowSpell
	return slot
}

// bestowPricing marks the spell being built as bestowed while its cost is
// determined: the mark itself comes only once the costs are paid
// (bestowPaid). It reports whether it set it, for the caller to clear.
func (s *State) bestowPricing(o Obj) bool {
	if o == NoObj || !s.buildLive() || s.bld().e.obj != o || !s.bld().e.bestowedEntry() || s.objs[o].slot != NoSlot {
		return false
	}
	s.objs[o].slot = slotBestowSpell
	return true
}

// DebugBestowOutlivesFlicker keeps a bestowed card an Aura after its host has returned (mutation tests).
var DebugBestowOutlivesFlicker bool

// bestowAttached reports whether the permanent at sl is an attached bestow
// card: attached, or its host left since the last state-based check (gorge
// keeps AttachedTo until the attachment SBA publishes the detach; lingerM) and
// has not returned: a creature exiled and returned by one ability is a new
// object the card is not attached to, so it is a creature by then (CR 400.7,
// 702.103f; lingerHost).
func (s *State) bestowAttached(k *prep, sl Slot) bool {
	return k.t.Cards[s.cardAt(sl)].HasBestow && (s.perms[sl].attached != NoSlot ||
		s.g.lingerM.has(sl) && (DebugBestowOutlivesFlicker || s.lingerHost(sl) != NoObj) ||
		s.g.bestowEnt && s.g.entrySelf == uint8(sl)+1)
}

// bestowTy is CR 702.103b's type switch over the derived types t of sl.
func (s *State) bestowTy(k *prep, sl Slot, t kop.TypeMask) kop.TypeMask {
	if s.bestowAttached(k, sl) {
		return t&^kop.TCreature | kop.TAura
	}
	return t
}

// bestowSubs is bestowTy over a derived subtype mask: an attached bestow
// permanent is an Aura, so it gains the Aura subtype and loses the creature
// subtypes that went with the Creature card type the switch took away (CR
// 205.1a, 702.103b). A card that is not attached, or has ceased to be
// bestowed, keeps its mask and marker unchanged. The phasing projection
// (oracle/projchars.go) calls it too: the switch is derived live state, not a
// continuous effect, so it stands while the permanent is phased out.
func (s *State) bestowSubs(k *prep, sl Slot, subs kop.SubMask, all bool) (kop.SubMask, bool) {
	if !s.bestowAttached(k, sl) {
		return subs, all
	}
	if !DebugBestowKeepsSubtypes {
		subs = subs.AndNot(k.gen.creatSub)
		all = false
		if k.gen.auraSub >= 0 {
			subs = subs.With(int(k.gen.auraSub))
		}
	}
	return subs, all
}

// DebugBestowKeepsSubtypes restores the pre-switch subtype handling: a
// bestowed permanent keeps the subtype set it had before the bestow switch,
// with neither the Aura subtype added nor the creature subtypes removed
// (TestBestowedAuraSubtypesMutation).
var DebugBestowKeepsSubtypes bool

// bestowSlots is the battlefield's attached bestow permanents (refreshTy
// keeps their ovGenTy types).
//
//go:noinline
func (s *State) bestowSlots(k *prep) (m slotMask) {
	for o := s.occ; o.any(); o = o.rest() {
		if sl := o.first(); s.bestowAttached(k, sl) {
			m = m.with(sl)
		}
	}
	return m
}

// bestowResolve begins a bestowed spell's resolution (CR 702.103e, gorge
// stack.go before the fizzle check): an illegal target ends the bestow, and
// the spell resolves as a creature spell with no target.
//
//go:noinline
func (s *State) bestowResolve(k *prep, e *stackEntry) {
	if s.targetStillLegal(k, e, 0) {
		return
	}
	e.mode &^= modeBestowed
	e.nt = 0
	e.tgt[0] = TCode(NoTarget)
	s.res.e = *e
	s.stack[s.sp-1].mode, s.stack[s.sp-1].nt, s.stack[s.sp-1].tgt[0] = e.mode, 0, TCode(NoTarget)
	if ob := &s.objs[e.obj]; ob.slot == slotBestowSpell {
		s.touch(e.obj)
		ob.slot = NoSlot
	}
}

// enterAttached puts an Aura spell e onto the battlefield attached to its
// target. The enters check sees the attachment (CR 603.6a; gorge
// moveResolvedOffStack enters it attached): an Aura that removes abilities
// silences the host's own "whenever an enchantment enters".
//
//go:noinline
func (s *State) enterAttached(k *prep, e *stackEntry) Slot {
	savedBE := s.g.bestowEnt
	s.g.bestowEnt = e.mode&modeBestowed != 0 && e.bestowedEntry() && !isPlayerTarget(e.tgt[0])
	sl := s.enterNF(k, e.obj, e.ctrl, false, kop.ZoneStack, 0)
	s.g.bestowEnt = savedBE
	if isPlayerTarget(e.tgt[0]) {
		// an Enchant:Player spell (the curses): the target is the player
		// code, not an object (gorge auraEntry's toPlayer settle, the
		// "attach to player" fold)
		s.attachPlayer(k, sl, CodeSeat(e.tgt[0]))
	} else {
		s.attachTo(k, sl, s.objs[e.tgt[0]].slot)
	}
	s.touchSl(sl)
	if k.gen != nil {
		s.refreshTy(k)
	}
	if s.anyETB(k) {
		s.fireObj(k, kop.TrigETB, sl, e.obj, e.ctrl, 0)
	}
	s.storyGrant(k) // the emit-tail grant, after the entry's triggers (kw_storied.go)
	return sl
}

// sbaBestowDetach is the attachment SBA's bestowed arm (CR 702.103f, gorge
// attachmentSBAs) for the Aura at sl, unattached or illegally attached: a
// bestow card detaches and stays, a creature again (true); any other Aura
// is the caller's (false).
//
//go:noinline
func (s *State) sbaBestowDetach(k *prep, sl Slot) bool {
	if k.gen == nil || !k.gen.anyBestow || !k.t.Cards[s.cardAt(sl)].HasBestow {
		return false
	}
	p := &s.perms[sl]
	if p.attached != NoSlot {
		s.touchSl(p.attached)
		if k.gen != nil && k.gen.anyUnattach {
			// gorge's bestowed arm (CR 702.114b, attachmentSBAs' "bestowed
			// attachment ended"): the detach publishes an Unattached with
			// the bearer, any attachment kind
			s.fireUnattached(k, sl, p.attached)
		}
	}
	p.attached = NoSlot
	s.g.lingerM.clr(sl)
	s.touchSl(sl)
	return true
}

// bestowDetachHeld: a bestowed Aura whose host is gone stays an Aura while this
// pass has a legend ask to pose, since the state-based actions of one check
// happen together, after the choice (CR 704.3; gorge parks the batch with the
// ask).
//
//go:noinline
func (s *State) bestowDetachHeld(k *prep, sl Slot) bool {
	return k.gen != nil && k.gen.anyBestow && k.t.Cards[s.cardAt(sl)].HasBestow && !DebugBestowDetachEarly && s.legendOwed(k)
}

// DebugBestowDetachEarly is the mutation switch: the bestowed Aura is a creature
// again before the legend ask is answered (Trickster's Elk on a sacrificed
// Priest of Titania beside two Eladamri).
var DebugBestowDetachEarly bool

// bestowRefresh re-derives the types once a bestow card stopped being
// attached since its types were last derived; it reports whether one did.
//
//go:noinline
func (s *State) bestowRefresh(k *prep) bool {
	for m := s.g.tyM; m.any(); m = m.rest() {
		sl := m.first()
		if s.perms[sl].ovr.flags&ovGenTy != 0 && s.perms[sl].gty&kop.TAura != 0 && k.t.Cards[s.cardAt(sl)].HasBestow && !s.bestowAttached(k, sl) {
			s.refreshTy(k)
			return true
		}
	}
	return false
}

// DebugNoBestow withholds the bestowed cast (the bestow mutation test
// proves the pool casts it).
var DebugNoBestow bool
