package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Kicker on a cast that is not the ordinary one from hand (CR 118.8, 118.9d,
// 702.33a; gorge engine/rules/kicked_route.go): through a permission (exile,
// graveyard, the library's top), for free, for an alternative cost that a
// permission offers, with flashback or with retrace.
//
// The action is the base cast's AkCast with mode bit 0 set. Its target byte is
// the base cast's own marker; a card with the two-alternative Kicker (CR
// 702.33b) adds the alternatives paid (kickRouteTgt). beginCast takes the two
// apart again, sets sfKicked and builds the base cast, so the permission, its
// riders and its once-per-turn mark are the base cast's, and the build adds the
// kicker to whatever that cast costs (addKickerPayments).

// Entwine (CR 702.42a) and replicate (CR 702.56a) are optional additional costs
// too and go the same way, entwine as the kicker it is stored as
// (kw_entwine.go), replicate at one payment, its count asked for as from hand
// (kw_squadreplicate.go).

// StallKickRoute: gorge offers a kicked cast here that the kernel does not
// model. The game stalls loudly rather than leave it out.
const StallKickRoute = 169

func init() { stallNames[StallKickRoute] = "kickroute" }

// DebugKickPlayOff leaves out every kicked cast that is not from hand at the
// printed cost (mutation testing only: the lockstep must catch it).
var DebugKickPlayOff bool

// The target bytes of a base marker beside a two-alternative selection (bits
// 0..1). A small marker (the retrace mark, a pay-life index) sits in bits 2..5.
const (
	kickSelSmall    = 0x80
	kickSelZeroAlt  = 0xf0
	kickSelEmbAlt   = 0xf4
	kickSelZeroFree = 0xf8
)

// kickRouteTgt is the target byte of a kicked cast over the base cast marked
// tgt, with the two-alternative Kicker's selection sel (0: a single Kicker).
func kickRouteTgt(tgt, sel uint8) TCode {
	if sel == 0 {
		return TCode(tgt) // code-ok: a cast marker, not an object
	}
	if mayAltIndexed(tgt) {
		return TCode(tgt | sel) // code-ok: a cast marker, not an object
	}
	switch tgt {
	case 0:
		return kickAltTgtOf(sel)
	case zeroAltTgt:
		return TCode(kickSelZeroAlt | sel) // code-ok: a cast marker, not an object
	case embAltTgt:
		return TCode(kickSelEmbAlt | sel) // code-ok: a cast marker, not an object
	case zeroAltFreeTgt:
		return TCode(kickSelZeroFree | sel) // code-ok: a cast marker, not an object
	}
	return TCode(kickSelSmall | tgt<<2 | sel) // code-ok: a cast marker, not an object
}

// kickRouteSplit takes kickRouteTgt's byte apart for a card with (two) or
// without the two-alternative Kicker.
func kickRouteSplit(t uint8, two bool) (tgt, sel uint8) {
	switch {
	case !two:
		return t, 0
	case kickAltSelOf(t) != 0:
		return 0, kickAltSelOf(t)
	case t < kickSelSmall:
		return t, 0
	case t < 0xc0:
		return t >> 2 & 0xf, t & 3
	case mayAltIndexed(t):
		return t &^ 3, t & 3
	}
	switch t &^ 3 {
	case kickSelZeroAlt:
		return zeroAltTgt, t & 3
	case kickSelEmbAlt:
		return embAltTgt, t & 3
	case kickSelZeroFree:
		return zeroAltFreeTgt, t & 3
	}
	return t, 0
}

// kickRouteModes are the cast-mode bits a kicked cast's base may carry.
const kickRouteModes = 2 | castMayPlay | castFree

// kickAddable reports whether card c has a cost this file adds to other ways of
// casting: a kicker, entwine or replicate.
func kickAddable(k *prep, c CardID) bool {
	cd := &k.t.Cards[c]
	return k.cards[c].kw&kop.KwKicker != 0 || cd.Entwine || cd.RepeatedKind == kop.RepeatReplicate
}

// kickPlayPayment is the mana of one payment of cd's added cost, sel being the
// two-alternative Kicker's selection.
func kickPlayPayment(cd *kop.CardDef, sel uint8) kop.ManaCost {
	if sel == 0 {
		return kickerPayment(cd)
	}
	return kickSelPayment(cd, sel)
}

// kickRoute reports whether an AkCast of card c in mode is a kicked cast over
// another way of casting: not the kicked cast from hand, whose mode is 1.
func kickRoute(k *prep, c CardID, mode uint8) bool {
	return mode&1 != 0 && mode&kickRouteModes != 0 && mode&^(1|kickRouteModes) == 0 && kickAddable(k, c) // seat-ok: a cast-mode bit
}

// kickRouteBase is the base cast's action of the kicked cast a and its
// two-alternative selection; ok is false for every other action.
func (s *State) kickRouteBase(k *prep, a Action) (base Action, sel uint8, ok bool) {
	if a.Kind() != AkCast || a.Mode()&1 == 0 || int(a.Source()) >= len(s.objs) { // seat-ok: a cast-mode bit
		return a, 0, false
	}
	c := s.objs[Obj(a.Source())].card
	if !kickRoute(k, c, a.Mode()) {
		return a, 0, false
	}
	tgt, sel := kickRouteSplit(uint8(a.Target()), hasKicker2(&k.t.Cards[c]))  // code-ok: a cast marker, not an object
	return MakeAction(AkCast, a.Source(), TCode(tgt), a.Mode()&^1), sel, true // code-ok: a cast marker, not an object
}

// FeatKickRoute is kickRouteBase for the oracle and the seats: the base cast a
// kicked action pays its kicker on top of.
func (s *State) FeatKickRoute(a Action) (base Action, sel uint8, ok bool) {
	k := s.k()
	if k == nil {
		return a, 0, false
	}
	if sel, kicked := emergeKickSel(a.Mode()); kicked && a.Kind() == AkMayFlash {
		return MakeAction(AkMayFlash, a.Source(), a.Target(), a.Mode()&emergeBaseBits), sel, true // kw_emerge.go
	}
	return s.kickRouteBase(k, a)
}

// FeatKickRoutePoolPays is FeatPoolPaysPlus for the kicked cast a over another
// way of casting, which charges what its base cast does plus the kicker.
func (s *State) FeatKickRoutePoolPays(p uint8, a Action, extra *[6]int32) bool {
	k := s.k()
	if k == nil {
		return false
	}
	o := Obj(a.Source())
	if _, kicked := emergeKickSel(a.Mode()); kicked && a.Kind() == AkMayFlash {
		cost, ok := s.emergeWitnessCost(k, p, s.objs[o].card, o, a.Mode())
		return ok && s.kickPoolPays(k, p, o, &cost, extra, false)
	}
	base, sel, ok := s.kickRouteBase(k, a)
	if !ok {
		return false
	}
	cost := s.kickRouteCost(k, p, o, base.Mode(), uint8(base.Target()), sel) // code-ok: a cast marker, not an object
	return s.kickPoolPays(k, p, o, &cost, extra, false)
}

// FeatPlayKickAsk reports whether the pending count ask is the kicker of a cast
// an effect makes (bsKick), not a multikicker, replicate or squad count.
func (s *State) FeatPlayKickAsk() bool { return s.buildLive() && s.bld().stage == bsKick }

// kickRouteCost is the total mana cost of o's kicked cast over the base mode and
// marker, before a payment credit or a rider on the mana spent.
func (s *State) kickRouteCost(k *prep, p uint8, o Obj, mode, tgt, sel uint8) kop.ManaCost {
	c := s.objs[o].card
	base := k.cards[c].cost
	switch {
	case mode&castFree != 0:
		base = kop.ManaCost{}
	case mode&2 != 0 && tgt == retraceTgt:
		base = k.t.Cards[c].Cost
	case mode&2 != 0:
		base = s.flashbackCostOf(k, o)
	}
	return s.adjustCost(k, p, c, o, addCost(base, kickPlayPayment(&k.t.Cards[c], sel))) // CR 601.2f: the reductions come off the total
}

// kickPoolPays: p's floating mana, plus extra, pays cost for the cast of o, with the units
// restricted to spells like it (CR 106.6).
func (s *State) kickPoolPays(k *prep, p uint8, o Obj, cost *kop.ManaCost, extra *[6]int32, anyColor bool) bool {
	a := s.poolAvailPlus(p, extra)
	if s.rbAny(p) {
		s.restrAvail(k, SeatIx(p), s.objs[o].card, s.restrOriginOfObj(o), &a)
	}
	if anyColor {
		return a.affordsAnyColor(cost, 0)
	}
	return a.affords(cost, pipMaskOf(cost), 0) || s.convAnyPoolPays(k, p, o, cost)
}

// offerKickedPlay offers the kicked casts of o over the cast that mode and tgt
// name, whether or not that cast itself can be paid or has a target: the kicked
// one may (Expel the Unworthy's "instead choose target creature"). The caller
// has checked the timing and the permission. anyMana and anyColor are the
// permission's riders: they cover the kicker too, a part of the total cost (CR
// 601.2f, 609.4b). unpriced is a cast gorge's planner prices no plan for, two
// permissions allowing it (offerPlay): only the pool pays it there.
func (s *State) offerKickedPlay(k *prep, d *Decision, p uint8, o Obj, mode, tgt uint8, anyMana, anyColor, unpriced bool, av *avail) {
	c := s.objs[o].card
	cd := &k.t.Cards[c]
	if !kickAddable(k, c) || DebugKickPlayOff || s.castHeldOut(o) {
		return
	}
	if cd.HasAltAdd || cd.HasModeCost || mode&2 != 0 && hasKickPickCost(cd) {
		s.capFull(StallKickRoute) // a kicker beside another additional cost, or not of mana, on a cast this file does not price
		return
	}
	if !(s.spellTargetsFeasibleFrom(k, c, p, o) || s.kickedWaivedFeasible(k, c, p)) || !s.kickedChainFeasible(k, c, p) || !s.entwineTargetsFeasible(k, c, p, o) || !s.spellCostsFeasible(k, c, p, o) {
		return
	}
	if n := energyKickOwed(cd); k.energyKickPair && n > 0 && !DebugEnergyKickNoHold {
		// the energy the cost pays is not there for the mana sources (cost_energypair.go)
		have := s.g.energy[SeatIx(p)]
		if have < n {
			return
		}
		s.g.energy[SeatIx(p)] = have - n
		defer func() { s.g.energy[SeatIx(p)] = have }()
		eav := avail{dynSac: av.dynSac, delve: av.delve}
		s.availFor(k, p, &eav)
		av = &eav
	}
	if k.gen != nil && k.gen.anyKickCost && !s.kickerCostOffer(k, p, c, o) {
		return
	}
	anyMana = anyMana || s.convAnyType(k, p, o) // the caster's own conversion, which a free cast asks for only here (mana_convertcreature.go)
	if !hasKicker2(cd) {
		s.offerKickedPlaySel(k, d, p, o, mode, tgt, 0, anyMana, anyColor, unpriced, av)
		return
	}
	for sel := uint8(1); sel <= 3; sel++ {
		s.offerKickedPlaySel(k, d, p, o, mode, tgt, sel, anyMana, anyColor, unpriced, av)
	}
}

// kickOracle reports the settings under which gorge offers a kicked cast by its
// planner alone, not the ones bots and people play with.
func (s *State) kickOracle(p uint8) bool {
	return s.cfg&(cfgGorgeAutopay|cfgGorgeLowering) != 0 && !s.offerAll(p) && !s.planFees()
}

// offerKickedPlaySel is one kicked offer of offerKickedPlay.
func (s *State) offerKickedPlaySel(k *prep, d *Decision, p uint8, o Obj, mode, tgt, sel uint8, anyMana, anyColor, unpriced bool, av *avail) {
	c := s.objs[o].card
	act := MakeAction(AkCast, TCode(o), kickRouteTgt(tgt, sel), mode|1)
	cost := s.kickRouteCost(k, p, o, mode, tgt, sel)
	if k.gen != nil && k.gen.anyCantCast && s.castForbiddenCost(k, p, c, o, &cost, av) {
		return
	}
	fromHand := s.objs[o].zone == kop.ZoneHand
	credit := s.contribPays(k, p, c, o, fromHand)
	bare := cost
	if credit {
		if s.tapPays(k, p, c, o, fromHand) {
			cost = s.convokeCredit(k, p, c, o, cost)
		}
		cost = s.delveOfferCredit(k, p, c, o, fromHand, cost)
	}
	fits := credit && s.tapFitOffer(k, p, c, o, s.kickRouteCost(k, p, o, mode, tgt, sel), anyMana, anyColor)
	printed := cost
	if anyMana {
		cost = s.anyTypeLife(k, p, cost)
	}
	pool := s.kickPoolPays(k, p, o, &cost, nil, anyColor)
	if !pool {
		if fit, ok := s.convCFit(k, p, c, o, cost); ok {
			cost, pool = fit, true // {C} tapped to be spent as other colours (cast_mayconvc.go)
		}
	}
	oracle := s.kickOracle(p) && s.g.availX&availWalk == 0
	if !pool && oracle && (mode&2 != 0 && tgt == retraceTgt || unpriced && (s.g.availX&(availAny|availGaps) == 0 || !anyMana && !anyColor)) {
		return // gorge's planner prices no kicked retrace cast and none two permissions allow: only the pool pays them
	}
	if !pool && oracle && mode&2 == 0 && s.objs[o].zone != kop.ZoneHand && s.unpricedOn(p) && s.mayPlayOffers(k, p, o) >= 2 {
		// Two permissions give gorge two kicked casts of o that its planner
		// cannot tell apart ("ambiguous", mayPlayOffers), so it lists them only
		// once the pool pays (Burst Lightning on the library's top under Johann
		// and Madame Web). The plain cast has a payment builder of its own there,
		// and from hand each free permission is an alternative cost with a number.
		return
	}
	if !pool && mode == castMayPlay && s.mayPlayAmbiguous(k, p, o) {
		return // (kw_altelsewhere.go)
	}
	if !pool && oracle && credit {
		if !kickedNoCredit(&k.t.Cards[c]) {
			return // an entwined or replicated one it leaves to the pool (Gravedig exiled by Party Thrasher)
		}
		// gorge's planner plans a kicked cast with a live credit for its mana alone
		cost, printed = bare, bare
		if anyMana {
			cost = s.anyTypeLife(k, p, cost)
		}
	}
	if !pool && !fits {
		aff := s.castAffordsR(k, p, c, s.restrOriginOfObj(o), &cost, av)
		if anyColor {
			aff = av.affordsAnyColor(&cost, 0)
			cost = planUnderRider(cost, false, true)
			if aff && oracle && av.affords(&cost, pipMaskOf(&cost), 0) {
				aff = s.anyColorWitness(k, p, o, printed, cost, av)
			}
			if !aff {
				return
			}
		}
		if !s.kickedPriced(k, p, c, o, &cost, &cost, aff, false, act) {
			return
		}
	}
	if !fits && (k.sacMana && !s.kickWitness(k, p, c, o, &cost) || s.dhWithholdsCast(k, p, o, &cost) || !s.witnessKeepsKickedTargets(k, p, c, o, &cost)) {
		return
	}
	d.add(act)
}

// lowerKickedPlay taps the kicked cast's witness as it begins, like the
// permission or flashback cast it rides (beginCast): gorge lowers a kicked cast
// by floating its plan's mana first. A pool that pays the total needs none, and
// outside that comparison a cast with a convoke or delve credit is paid as its
// picks are made.
func (s *State) lowerKickedPlay(k *prep, p uint8, c CardID, o Obj) {
	if (!s.kickOracle(p) || !kickedNoCredit(&k.t.Cards[c])) && s.contribPays(k, p, c, o, s.objs[o].zone == kop.ZoneHand) {
		return // (gorge's planner plans no replicated or entwined cast with a credit, so it taps nothing for one either)
	}
	if e := &s.bld().e; k.t.Cards[c].HasMultikicker {
		// the count is asked after the cast action: one payment, as offered
		s.setMultikick(e, 1)
		defer s.setMultikick(e, 0)
	}
	cost := s.buildCost(k)
	pool := s.kickPoolPays(k, p, o, &cost, nil, s.bld().bfl&bflAnyColor != 0)
	if pool && s.bld().convC {
		return // the payment's own route spends {C} as any colour (convCRoute)
	}
	s.bld().bfl |= bflLowered
	if !pool && !DebugKickTapsLowered && s.kickTapsPay(k, p, c, o) {
		s.bld().bfl |= bflTapsOffer
		return
	}
	if !pool {
		s.lowerWitness(k, p)
	}
}

// kickTapsPay reports whether the floating mana pays cost once every creature, artifact and graveyard card that convoke, improvise
// and delve can use has paid its part. gorge then offers the kicked cast as it is and plans no mana for it: nothing is tapped as
// the cast begins, whatever the lands could pay (Burst Lightning exiled by Party Thrasher), and with too few taps announced the
// cast is reversed before its target is asked (Expel the Unworthy, every land tapped; convokeTargetAbort).
func (s *State) kickTapsPay(k *prep, p uint8, c CardID, o Obj) bool {
	fromHand := s.objs[o].zone == kop.ZoneHand
	if !s.contribPays(k, p, c, o, fromHand) {
		return false
	}
	cost := s.convokeCost(k) // the taps pay the printed symbols, and what is left may be paid with mana of any type
	cost = s.delveOfferCredit(k, p, c, o, fromHand, s.convokeCredit(k, p, c, o, cost))
	if s.bld().e.flags&sfAnyMana != 0 {
		cost = s.anyTypeLife(k, p, cost)
	}
	return s.kickPoolPays(k, p, o, &cost, nil, s.bld().bfl&bflAnyColor != 0)
}

// DebugKickTapsLowered is the mutation switch: a kicked cast that the announced taps can pay still taps its lands first.
var DebugKickTapsLowered bool

// markAltCast gives the free casts of o that d holds from n0 on the marker tgt
// of the alternative cost they are (cast_mayzeroalt.go, cast_embaltcost.go), the
// kicked ones included.
func (s *State) markAltCast(k *prep, d *Decision, n0 int, o Obj, tgt uint8) {
	for i := n0; i < int(d.N); i++ {
		a := d.Options[i]
		if a.Kind() != AkCast || a.Source() != TCode(o) || a.Mode()&^1 != castMayPlay|castFree {
			continue
		}
		if a.Mode()&1 == 0 { // seat-ok: a cast-mode bit
			if a.Target() == 0 {
				d.Options[i] = MakeAction(AkCast, TCode(o), TCode(tgt), a.Mode()) // code-ok: a cast marker, not an object
			}
		} else if base, sel, ok := s.kickRouteBase(k, a); ok && base.Target() == 0 {
			d.Options[i] = MakeAction(AkCast, TCode(o), kickRouteTgt(tgt, sel), a.Mode())
		}
	}
}

// stallKickedAlt stalls where p could also cast o kicked for ac, an alternative
// cost of its own or a granted one (Fist of Suns): gorge offers that cast and the
// kernel doesn't model it.
func (s *State) stallKickedAlt(k *prep, p uint8, c CardID, o Obj, ac *kop.Cost, av *avail) {
	if !kickAddable(k, c) || DebugKickPlayOff || altPickCost(ac) && !s.pickCostPayable(k, p, ac, o) {
		return
	}
	cd := &k.t.Cards[c]
	first := uint8(0)
	if hasKicker2(cd) {
		first = 1
	}
	for sel := first; sel <= 2*first; sel++ { // either part of the two-alternative Kicker, or the single one
		cost := s.adjustCost(k, p, c, o, addCost(altXMana(k, c, ac.Mana), kickPlayPayment(cd, sel)))
		if s.castAffordsR(k, p, c, s.restrOriginOfObj(o), &cost, av) {
			s.capFull(StallKickRoute)
			return
		}
	}
}

// playKickOptions asks for the kicker of a cast an effect makes (gorge
// playKickAsk): cascade, discover, Etali, Amped Raptor. Mode 0 declines; the
// others are the kicked versions that can be paid, 1 for a single Kicker and the
// selection for the two-alternative one. Entwine is asked for the same way. false: there is none to choose. It
// leaves kickAsk set: a search copies the position and poses the ask again.
//
//go:noinline
func (s *State) playKickOptions(k *prep, d *Decision) bool {
	e := &s.bld().e
	cd := &k.t.Cards[e.card]
	if e.kind != seSpell || !kickAddable(k, e.card) || DebugKickPlayOff {
		return false
	}
	if cd.RepeatedKind == kop.RepeatReplicate {
		// asked for by its count question, which declines at none (repeatCountOptions)
		if e.flags |= sfKicked; s.multikickMax(k) == 0 {
			e.flags &^= sfKicked
		}
		return false
	}
	if cd.HasMultikicker || !s.entwineTargetsFeasible(k, e.card, e.ctrl, e.obj) ||
		!(s.spellTargetsFeasibleFrom(k, e.card, e.ctrl, e.obj) || s.kickedWaivedFeasible(k, e.card, e.ctrl)) || !s.kickedChainFeasible(k, e.card, e.ctrl) {
		return false
	}
	last := uint8(1)
	if hasKicker2(cd) {
		last = 3
	}
	plain := s.spellTargetsFeasibleFrom(k, e.card, e.ctrl, e.obj)
	if plain {
		d.add(MakeAction(AkChoose, 0, 0, 0))
	}
	for n := uint8(1); n <= last; n++ {
		if s.playKickPayable(k, n) {
			d.add(MakeAction(AkChoose, 0, 0, n))
		}
	}
	if d.N > 1 {
		d.Kind, d.Sub, d.Player = DkChoose, ChMultikick, e.ctrl
		return true
	}
	if !plain && d.N == 1 {
		s.bld().kickAsk = false
		s.setPlayKick(k, uint8(d.Options[0].Mode())) // the one legal way to cast it (CR 601.2c)
	}
	d.N = 0
	return false
}

// playKickedOnly reports whether ctrl can cast o by an effect only kicked: the
// plain spell has no legal target, and the kicked one has and can be paid for
// (CR 601.2b, 601.2c; gorge kickedPlayOnly). how is the play's register bits
// (freePaid, freeEnergyMV).
//
//go:noinline
func (s *State) playKickedOnly(k *prep, o Obj, ctrl uint8, how uint16) bool {
	c := s.objs[o].card
	if k.cards[c].kw&kop.KwKicker == 0 || k.t.Cards[c].HasMultikicker || DebugKickPlayOff ||
		!s.kickedWaivedFeasible(k, c, ctrl) || !s.kickedChainFeasible(k, c, ctrl) || !s.spellCostsFeasible(k, c, ctrl, o) {
		return false
	}
	mv := payLifeOwed(k, c)
	if how&freeEnergyMV != 0 && mv > int(s.g.energy[ctrl]) {
		return false
	}
	tmp := s.fork()
	defer s.unfork()
	mode := castFree
	if how&(freePaid|freeEnergyMV) == freePaid {
		mode = 0
	}
	tmp.prio = ctrl
	tmp.beginCast(k, o, mode, 0)
	if how&freeEnergyMV != 0 && tmp.buildLive() {
		tmp.bld().payEnergy = uint8(mv) // cast_freeface.go beginFreeCast
	}
	if !tmp.buildLive() || tmp.over {
		return false
	}
	for n := uint8(1); n <= 1 || n <= 3 && hasKicker2(&k.t.Cards[c]); n++ {
		if tmp.playKickPayable(k, n) {
			return true
		}
	}
	return false
}

// setPlayKick makes the build the kicked cast of answer n, or the plain one (0).
func (s *State) setPlayKick(k *prep, n uint8) {
	e := &s.bld().e
	e.flags &^= sfKicked
	if n != 0 {
		e.flags |= sfKicked
	}
	if hasKicker2(&k.t.Cards[e.card]) {
		s.setKickAlt(e.obj, n)
	}
}

// playKickPayable: the caster can pay the kicked version n on top of the cast
// being built, the mana from the pool or from what the window can still activate
// (CR 601.2g; playKickPays).
func (s *State) playKickPayable(k *prep, n uint8) bool {
	b := s.bld()
	e := &b.e
	if kc := &k.t.Cards[e.card].KickerCost; kc.Flags != 0 && !s.pickCostPayable(k, e.ctrl, kc, e.obj) {
		return false
	}
	fixed := b.fixed
	s.setPlayKick(k, n)
	c := s.buildCost(k)
	ok := s.playKickPays(k, &c)
	s.setPlayKick(k, 0)
	b.fixed = fixed
	return ok
}

// answerPlayKick settles the ask: the build is the chosen version from here on.
func (s *State) answerPlayKick(k *prep, n uint8) {
	s.bld().kickAsk = false
	s.setPlayKick(k, n)
	s.nextStage(k)
}
