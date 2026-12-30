package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Evoke, emerge, overload, bestow and a card's own alternative cost (the Flare
// cycle's sacrifice) on a card cast from somewhere other than the hand (CR
// 118.9a, 601.2b, 702.74a, 702.119a, 702.96a, 702.103a; gorge rules
// altcast_elsewhere.go, mayPlayCastAlts): through a may-play permission that
// waives no mana cost, evoke and emerge also with retrace (bestow with retrace:
// kw_retracealt.go). All are alternative costs, so a permission that waives the
// cost or sets its own offers none.
//
// The evoked cast is AkCast with castEvokeTgt in the target byte, its mode the
// base cast's (castMayPlay, or 2 for retrace). The emerge cast is AkMayFlash
// with emergeMayPlay or emergeRetrace in its mode. The overloaded cast is AkCast
// with castOverloadTgt, the card's own alternative one with castAltTgt, both in
// mode castMayPlay; the bestowed cast is AkBestow in mode castMayPlay. The permission's riders cover the alternative
// cost as they do the printed one (CR 609.4b).

// emergeMayPlay is the AkMayFlash mode bit of an emerge cast through a may-play
// permission, beside emergeGrantAct.
const emergeMayPlay = 2

// emergeRetrace is the AkMayFlash mode bit of an emerge cast with retrace.
const emergeRetrace = 4

// DebugAltElsewhereOff leaves out these casts from elsewhere than the hand (mutation testing only: the lockstep must catch it).
var DebugAltElsewhereOff bool

// riderCost is cost as a cast under the may-play riders pays it.
func (s *State) riderCost(k *prep, p uint8, cost kop.ManaCost, anyMana, anyColor bool) kop.ManaCost {
	if anyMana {
		cost = s.anyTypeLife(k, p, cost)
	}
	if anyMana || anyColor {
		cost = planUnderRider(cost, anyMana, anyColor)
	}
	return cost
}

// mayPlayAmbiguous reports whether gorge offers p's casts of o through more than
// one permission (Muldrotha's creature and enchantment ones for a Nyxborn
// Hydra). Two plays alike but for the permission are "ambiguous" to its planner,
// which then prices neither: only the floating pool offers them.
func (s *State) mayPlayAmbiguous(k *prep, p uint8, o Obj) bool {
	return s.unpricedOn(p) && !s.offerAll(p) && s.mayPlayOffers(k, p, o) >= 2
}

// buildRider is riderCost under the riders of the permission the cast being
// built has spent.
func (s *State) buildRider(k *prep, cost kop.ManaCost) kop.ManaCost {
	return s.riderCost(k, s.bld().e.ctrl, cost, s.bld().e.flags&sfAnyMana != 0, s.bld().bfl&bflAnyColor != 0)
}

// FeatEvokeCard reports whether o's card has evoke: a mode-2 or may-play cast
// marked castEvokeTgt is then its evoked cast (canon/translate.go).
func (s *State) FeatEvokeCard(o Obj) bool { return s.k().t.Cards[s.objs[o].card].HasEvoke }

// offerCostAltPlay offers o's casts for its other costs through the permission
// offerPlay has admitted for its printed cost.
func (s *State) offerCostAltPlay(k *prep, d *Decision, p uint8, o Obj, anyMana, anyColor bool, av *avail) {
	c := s.objs[o].card
	if k.gen == nil || DebugAltElsewhereOff || s.castHeldOut(o) {
		return
	}
	if k.gen.anyEvoke && k.t.Cards[c].HasEvoke {
		s.offerEvokeElsewhere(k, d, p, o, castMayPlay, anyMana, anyColor, av)
	}
	if k.gen.uses.has(useEmerge) && k.t.Cards[c].HasEmerge || k.gen.uses.has(useEmergeGrant) {
		s.offerEmerge(k, d, p, o, c, av, emergeMayPlay, anyMana, anyColor)
	}
	if k.gen.anyOverload && k.t.Cards[c].HasOverload {
		s.offerOverloadPlay(k, d, p, o, c, anyMana, anyColor, av)
	}
	if k.gen.anyBestow && k.t.Cards[c].HasBestow && !(k.t.Cards[c].BestowGrave && s.objs[o].zone == kop.ZoneGraveyard && s.objs[o].owner() == p) { // (one the card grants itself: offerBestowGrave)
		s.offerBestowPlay(k, d, p, o, c, anyMana, anyColor, av)
	}
	if k.gen.altFree != nil && k.gen.altFree[c] != 0 {
		s.offerOwnAltPlay(k, d, p, o, c, anyMana, anyColor, av)
	}
}

// offerOverloadPlay is offerOverloadHand through a may-play permission.
func (s *State) offerOverloadPlay(k *prep, d *Decision, p uint8, o Obj, c CardID, anyMana, anyColor bool, av *avail) {
	oc := s.adjustCost(k, p, c, o, k.t.Cards[c].OverloadCost)
	tapped := s.altTapsPay(k, p, c, o, s.restrOriginOfObj(o), oc, anyMana, anyColor, av)
	oc = s.riderCost(k, p, oc, anyMana, anyColor)
	if !tapped && (!s.castAffordsR(k, p, c, s.restrOriginOfObj(o), &oc, av) && !s.convCOffers(k, p, c, o, &oc) ||
		s.mayPlayAmbiguous(k, p, o) && !s.windowPoolPays(p, &oc, false) ||
		k.sacMana && !s.overloadWitness(k, p, c, o, &oc)) || !s.spellCostsFeasible(k, c, p, o) {
		return
	}
	if act := MakeAction(AkCast, TCode(o), castOverloadTgt, castMayPlay); !hasOption(d, act) {
		d.add(act)
	}
}

// offerBestowPlay is offerBestowHand through a may-play permission.
func (s *State) offerBestowPlay(k *prep, d *Decision, p uint8, o Obj, c CardID, anyMana, anyColor bool, av *avail) {
	cd := &k.t.Cards[c]
	if DebugNoBestow {
		return
	}
	if cd.BestowEvidence != 0 {
		mv := s.graveTotalMV(k, p)
		if s.objs[o].zone == kop.ZoneGraveyard && s.objs[o].owner() == p {
			mv -= s.graveMV(k, o) // CR 601.2a: the card itself is on the stack
		}
		if mv < int(cd.BestowEvidence) {
			return
		}
	}
	slot := s.markBestow(o)
	lets, anyMana := s.bestowPlayLets(k, p, o, anyMana)
	ambiguous := s.mayPlayAmbiguous(k, p, o)
	s.objs[o].slot = slot
	if !lets {
		return
	}
	bc := s.adjustCostBestow(k, p, c, o, cd.BestowCost)
	og := s.restrOriginOfObj(o)
	og.bestowed = true // an Aura spell (CR 702.103b, 106.6)
	tapped := s.altTapsPayBestow(k, p, c, o, og, bc, anyMana, anyColor, av)
	bc = s.riderCost(k, p, bc, anyMana, anyColor)
	pays := tapped || s.castAffordsR(k, p, c, og, &bc, av) || s.convAnyPoolPays(k, p, o, &bc)
	if !pays {
		_, pays = s.convCFitAs(k, p, c, o, og, bc)
	}
	if !tapped && (!pays ||
		ambiguous && !s.windowPoolPays(p, &bc, false) ||
		s.bestowCreditDeclines(k, p, c, o, &bc) || !s.bestowSacWitness(k, p, c, o, &bc)) {
		return
	}
	var buf [MaxOptions]TCode
	if s.g.probe.kind == 0 {
		s.g.probe = probe{kind: probeSpell, src: NoSlot, card: c, ctrl: p} // its colours decide what it may enchant
		defer func() { s.g.probe = probe{} }()
	}
	if act := MakeAction(AkBestow, TCode(o), 0, castMayPlay); s.targetCands(k, &cd.BestowTgt, p, NoSlot, o, &buf) != 0 && !hasOption(d, act) {
		d.add(act)
	}
}

// bestowPlayLets reports whether a permission covers o's bestowed cast, and whether
// it lets mana of any type be spent. o wears the bestowed spell's mark: only an
// Aura spell's characteristics count (CR 702.103d), so Eladamri's permission to
// cast creature spells does not. A permission recorded for the card itself names
// no type. anyMana is the creature cast's.
func (s *State) bestowPlayLets(k *prep, p uint8, o Obj, anyMana bool) (lets, any bool) {
	parts, _ := s.mayPlayParts(k, p, o)
	if parts.free {
		return false, false
	}
	for i := 0; i < int(s.g.nmay); i++ {
		if r := *s.mayAt(i); r.obj == o && s.mayRecordOfferable(r, p) {
			return true, anyMana && s.mayPlayAnyType(k, p, o)
		}
	}
	return parts.grant, parts.anyMana
}

// bestowRiderCost is mayPlayRiderCost for o's bestowed cast.
func (s *State) bestowRiderCost(k *prep, p uint8, o Obj, cost kop.ManaCost) kop.ManaCost {
	slot := s.markBestow(o)
	cost = s.mayPlayRiderCost(k, p, o, cost)
	s.objs[o].slot = slot
	return cost
}

// offerOwnAltPlay is offerAltFreeHand through a may-play permission: gorge lists
// the card's own alternative cost after the permissions' own (mayPlayCastAlts), and
// only for a permission that names no type. One that does names permanent types
// (Muldrotha), so an instant or sorcery is cast through one that names none, a
// limited one included (Johann, Apprentice Sorcerer). Like every AltCostIndex option its
// planner prices none, so off the full menu the floating pool must pay it.
func (s *State) offerOwnAltPlay(k *prep, d *Decision, p uint8, o Obj, c CardID, anyMana, anyColor bool, av *avail) {
	a := &k.t.Cards[c].Abilities[k.gen.altFree[c]-1]
	if a.Static.Zone == kop.ZoneGraveyard || announceHandXCost(&a.Cost) || !s.FeatMayPlayUntyped(p, o) && k.cards[c].types&(kop.TInstant|kop.TSorcery) == 0 ||
		a.Static.Cond2 != 0 && !s.condEval(k, a.Static.Cond2, evalCtx{src: o, srcSl: NoSlot, ctrl: p}) {
		return
	}
	if !s.spellTargetsFeasibleFrom(k, c, p, o) || !s.spellCostsFeasible(k, c, p, o) {
		return
	}
	s.stallKickedAlt(k, p, c, o, &a.Cost, av) // kw_kickplay.go
	ac := s.adjustCost(k, p, c, o, a.Cost.Mana)
	tapped := !tapsPermanents(&a.Cost) && s.altTapsPay(k, p, c, o, s.restrOriginOfObj(o), ac, anyMana, anyColor, av)
	ac = s.riderCost(k, p, ac, anyMana, anyColor)
	if altPickCost(&a.Cost) && !s.pickCostPayable(k, p, &a.Cost, o) || !tapped && (!av.affords(&ac, pipMaskOf(&ac), 0) || !s.offerAll(p) && !s.windowPoolPays(p, &ac, false)) {
		return
	}
	if k.gen.anyZeroAlt {
		if n, _ := s.zeroAlts(k, p, o); n > 0 {
			s.capFull(StallZeroAltShared) // a permission's alternative takes the index first
			return
		}
	}
	if act := MakeAction(AkCast, TCode(o), castAltTgt, castMayPlay); !hasOption(d, act) {
		d.add(act)
	}
}

// offerEvokeElsewhere is offerEvokeHand for a card outside the hand, cast in
// mode (castMayPlay, or 2 with retrace).
func (s *State) offerEvokeElsewhere(k *prep, d *Decision, p uint8, o Obj, mode uint8, anyMana, anyColor bool, av *avail) {
	c := s.objs[o].card
	cd := &k.t.Cards[c]
	ec := s.adjustCost(k, p, c, o, cd.EvokeCost)
	tapped := s.altTapsPay(k, p, c, o, s.restrOriginOfObj(o), ec, anyMana, anyColor, av)
	ec = s.riderCost(k, p, ec, anyMana, anyColor)
	if !tapped && !s.castAffordsR(k, p, c, s.restrOriginOfObj(o), &ec, av) && !s.convCOffers(k, p, c, o, &ec) {
		return
	}
	if !tapped && mode == castMayPlay && s.mayPlayAmbiguous(k, p, o) && !s.windowPoolPays(p, &ec, false) {
		return
	}
	if !s.spellTargetsFeasibleFrom(k, c, p, o) || !s.spellCostsFeasible(k, c, p, o) ||
		cd.EvokePick.Flags != 0 && !s.pickCostPayable(k, p, &cd.EvokePick, o) {
		return
	}
	if act := MakeAction(AkCast, TCode(o), castEvokeTgt, mode); !hasOption(d, act) {
		d.add(act)
	}
}

// offerCostAltRetrace offers graveyard card o's evoked and emerge casts with
// retrace, when no may-play permission offers them without the discard.
func (s *State) offerCostAltRetrace(k *prep, d *Decision, p uint8, o Obj, av *avail) {
	c := s.objs[o].card
	cd := &k.t.Cards[c]
	evoke := k.gen != nil && k.gen.anyEvoke && cd.HasEvoke
	emerge := k.gen != nil && (k.gen.uses.has(useEmerge) && cd.HasEmerge || k.gen.uses.has(useEmergeGrant))
	if !evoke && !emerge || DebugAltElsewhereOff || s.castHeldOut(o) {
		return
	}
	if rest, _ := s.mayPlayParts(k, p, o); rest.grant && !rest.free {
		return
	}
	if emerge {
		s.offerEmerge(k, d, p, o, c, av, emergeRetrace, false, false)
	}
	if evoke {
		s.offerEvokeElsewhere(k, d, p, o, 2, false, false, av)
	}
}

// retraceDiscardDone reports that e owes no retrace discard still to be asked:
// gorge asks it before an evoke cost that exiles a card.
func (s *State) retraceDiscardDone(k *prep, e *stackEntry) bool {
	if !retraceEntry(e) {
		return true
	}
	rc := s.retraceCost(k, e)
	return rc == nil || pickKind(rc.Flags)&^s.bld().donePicks == 0
}
