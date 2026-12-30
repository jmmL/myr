package dirac

import (
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Emerge (CR 702.119a, K:Emerge:<cost>), cold: reached only when the table
// has a card with the keyword (the useEmerge genPrep bit). Copied from gorge
// (rules/emerge.go, legal_walk_hand.go, cast_subcounter.go sacAsk), on the
// Offering cast's machinery (kw_offering.go):
//
//   - the hand offers the "emerged" cast under the plain cast's timing gate,
//     beside it, while some creature its caster controls leaves the emerge
//     cost payable once that creature's mana value comes off (offerEmerge).
//     The cast rides AkMayFlash (kgen refuses Emerge beside may-flash or
//     Offering) and its provenance trigPlMayFlash; the card's HasEmerge picks
//     the route.
//   - the sacrifice is posed through the casualty election stage (build.cas
//     = casEmergeWait), after a granted convoke or improvise is announced and
//     before the targets, as gorge's sacAsk poses a reducing
//     sacrifice: one DkChoose/ChCostSacrifice over the creatures whose own
//     reduced cost is payable (gorge emergeSacPayable), asked even with one
//     candidate. The pick is a pkSac pick, settled at payment.
//   - buildCost charges EmergeCost in place of the mana cost, less the
//     picked creature's mana value from the generic part only (gorge
//     reduceGeneric: coloured pips stay), before the cost statics (CR
//     601.2f).
//   - a paid emerge queues nothing (casualtyTrigger).
//
//   - under a gorge surface the cast is also one of gorge's potential plays
//     (potentialModeBaseCostEmerged, exp 281): offered when a witness pays
//     the largest candidate's reduced cost and leaves a creature to sacrifice
//     (emergePlanPays), and lowered by tapping that witness before the
//     sacrifice ask (lowerEmergeWitness). Before exp 281 gorge's planner had no "emerged"
//     arm and the option existed only when the floating pool paid it. A
//     source outside the planner's census (Solar Transformer's any colour for
//     {E}) pays it through gorge's prefix search, as it pays a plain cast
//     (script_gen.go; the walk's gap arm below).

// DebugEmergeNoReduce prices the emerge cast at the full emerge cost
// (mutation testing only: the lockstep must catch it).
var DebugEmergeNoReduce bool

// DebugEmergeSacNoDelve prices the sacrifice election without the announced
// delve picks (mutation testing only).
var DebugEmergeSacNoDelve bool

// casEmergeWait is build.cas between the emerge cast's start and its sacrifice
// election: gorge announces the tap payments (a granted convoke or improvise,
// CR 702.51a, 702.126a), X and delve first and asks for the creature after
// them, before the targets (cast_begin.go continueCast, reducesBySac). The
// election counts the cards announced for delve (gorge emergeSacPayable).
const casEmergeWait uint8 = 8

// emergeEntry reports whether e is a spell cast through its emerge cost.
func emergeEntry(k *prep, e *stackEntry) bool {
	return e.kind == seSpell && (emergeGrantedEntry(e) || e.trigPl == trigPlEmergeR || e.trigPl == trigPlMayFlash && k.t.Cards[e.card].HasEmerge)
}

// emergeGrantedEntry reports whether e pays a granted emerge cost.
func emergeGrantedEntry(e *stackEntry) bool {
	return e.trigPl == trigPlEmergeG || e.trigPl == trigPlEmergeGR
}

// emergeGrantAct is the mode of the AkMayFlash action that casts a card through
// a granted emerge (a StatStackKw StackKwEmerge static; Herigast, Erupting
// Nullkite's "Each creature spell you cast has emerge. The emerge cost is equal
// to its mana cost."): its cost is the card's mana cost and it sacrifices a
// creature, whatever emerge the card prints. Mode 0 is the printed one. The two
// are different alternative costs (CR 601.2b), each offered (gorge
// emergeGrantMode).
const emergeGrantAct = 1

// emergeViaBits is where the card is cast from (emergeMayPlay, emergeRetrace);
// emergeBaseBits is all of the mode but the kicker.
const (
	emergeViaBits  = emergeMayPlay | emergeRetrace
	emergeBaseBits = emergeGrantAct | emergeViaBits
)

// The mode bits above emergeBaseBits are the kicker of an emerge cast (CR
// 702.33a, 118.9d): 0 none, else 1 + the two-alternative Kicker's selection.
const emergeKickShift = 3

// emergeKickSel is the kicker selection of an emerge cast's mode.
func emergeKickSel(mode uint8) (sel uint8, kicked bool) {
	n := mode >> emergeKickShift
	return n - min(n, 1), n != 0
}

// emergeActs reports whether a is an emerge cast.
func emergeActs(k *prep, a Action, c CardID) bool {
	return a.Kind() == AkMayFlash && (a.Mode()&emergeBaseBits != 0 || k.t.Cards[c].HasEmerge)
}

// FeatEmergeGranted: a casts through a granted emerge.
func FeatEmergeGranted(a Action) bool { return a.Kind() == AkMayFlash && a.Mode()&emergeGrantAct != 0 }

// emergeFaceAct reports whether a is a granted emerge cast of a prototype card
// made prototyped: its target byte is the face, as a face cast's is. Prototyping
// is no alternative cost (CR 718.3), and the emerge cost, "its mana cost", is
// then the prototype one (CR 718.3b).
func emergeFaceAct(a Action) bool { return a.Kind() == AkMayFlash && a.Target() == 1 } // code-ok: the face's index

// FeatEmergeFace is emergeFaceAct for the oracle and the seats.
func FeatEmergeFace(a Action) bool { return emergeFaceAct(a) }

// DebugEmergeFaceOff leaves out the prototyped emerge cast (mutation testing only).
var DebugEmergeFaceOff bool

// offerEmergeFace offers hand card o's granted emerge cast made prototyped. The
// object shows that face for the offer, so its price and prohibitions are the
// face's.
//
//go:noinline
func (s *State) offerEmergeFace(k *prep, d *Decision, p uint8, o Obj, sorc bool) {
	was, ok := s.showCastFace(k, o)
	if !ok {
		return
	}
	c := s.objs[o].card
	if n0 := d.N; !DebugEmergeFaceOff && (k.cards[c].instant || sorc || k.cards[c].kw&kop.KwFlash != 0 || s.castFlash(k, p, c)) {
		var av avail
		s.availFor(k, p, &av)
		s.offerEmerge(k, d, p, o, c, &av, 0, false, false)
		if d.N != n0 && s.anyFreedHost(p, k).any() && !s.emergeOffered(k, p, o, c, d.Options[n0].Mode()) {
			d.N = n0 // paid only after a mana ability before the cast, which the face cast makes none of (kw_emergefreed.go)
		}
		for i := n0; i < d.N; i++ {
			d.Options[i] = MakeAction(AkMayFlash, TCode(o), 1, d.Options[i].Mode()) // code-ok: the face's index
		}
	}
	s.objs[o].card = was
}

// emergeGranted reports whether p casting card o of card c would have a
// granted emerge gorge offers: a live grant reaches the spell and its mana cost
// is one an emerge cost can be (gorge emergeCostFor: a card with a mana cost).
func (s *State) emergeGranted(k *prep, p uint8, c CardID, o Obj) bool {
	if !k.gen.uses.has(useEmergeGrant) {
		return false
	}
	cd := &k.t.Cards[c]
	if cd.NoManaCost {
		return false
	}
	if n, _ := s.stackKwN(k, kop.StackKwEmerge, c, o, p, true); n == 0 {
		return false
	}
	if emergeGrantConflict(cd) || emergeAddConflict(spellAddCost(k, c)) {
		s.capFull(StallStackKwGrant) // another election or cost route shares the emerge cast's stage
		return false
	}
	return true
}

// emergeGrantConflict is a printed keyword whose casting election shares the
// stage, the action or the sacrifice picks of the emerge cast, the combinations
// kgen refuses on a card that prints emerge.
func emergeGrantConflict(cd *kop.CardDef) bool {
	return cd.HasOffering || cd.HasMayFlash || cd.Casualty != 0 || cd.Bargain || cd.Teamwork != 0 || cd.HasAltAdd ||
		cd.SpellCost.Flags&^kop.CostSac != 0 // a tap or other cost beside the sacrifice: unmodelled
}

// emergeAddConflict is a printed additional cost the emerge cast cannot also
// pay: one that exiles permanents from the battlefield (it shares the
// sacrifice picks), or sacrifices a number not fixed by the card. A plain
// "as an additional cost, sacrifice a creature" (Arbiter of Woe under
// Herigast) is a second sacrifice, asked after the emerge one.
func emergeAddConflict(ac *kop.Cost) bool {
	return ac.Flags&kop.CostSac != 0 && (ac.ExileBf || ac.SacHalf || ac.N == 0)
}

// emergeLeavesAddSac reports whether, with the permanent at emerge given to the
// emerge cost, enough others remain for the spell's own sacrifice (CR 601.2b,
// 601.2h: one permanent pays one of them).
func (s *State) emergeLeavesAddSac(k *prep, p uint8, c CardID, emerge Slot) bool {
	ac := spellAddCost(k, c)
	if ac.Flags&kop.CostSac == 0 {
		return true
	}
	n := 0
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		if sl != emerge && !s.sacBlocked(k, sl) && !s.picked(s.perms[sl].obj) && s.matchPerm(k, ac.Filter, sl, p, NoSlot) {
			n++
		}
	}
	return n >= int(pickCount(ac, pkSac))
}

// emergeBase is the emerge cost before the reduction: the printed one, or the
// spell's mana cost for a granted one.
func emergeBase(cd *kop.CardDef, granted bool) kop.ManaCost {
	if granted {
		return cd.Cost
	}
	return cd.EmergeCost
}

// emergeActCost is emergeBase of the emerge cast in mode with its kicker: the
// reduction comes off that total (CR 601.2f, 702.119a).
func emergeActCost(cd *kop.CardDef, mode uint8) kop.ManaCost {
	c := emergeBase(cd, mode&emergeGrantAct != 0)
	if sel, kicked := emergeKickSel(mode); kicked {
		c = addCost(c, kickSelPayment(cd, sel))
	}
	return c
}

// emergeReduce takes n from c's generic part (gorge reduceGeneric). What that part
// leaves of n is kept in XRed: it comes off a raise (Sphere of Resistance) and an
// announced {X}, generic mana of the total cost too (CR 107.3a, 702.119a;
// settleGeneric).
func emergeReduce(c kop.ManaCost, n int) kop.ManaCost {
	if n >= int(c.Generic) {
		c.XRed = uint8(min(int(c.XRed)+n-int(c.Generic), 255))
		c.Generic = 0
	} else if n > 0 {
		c.Generic -= uint8(n)
	}
	return c
}

// emergeSacMV is permanent sl's mana value as gorge's o.Face().ManaValue()
// reads it: the printed cost offeringSacCost reads (a copy's copied cost,
// none face down).
func (s *State) emergeSacMV(k *prep, sl Slot) int {
	return s.offeringSacCost(k, sl).MV()
}

// emergeCand reports whether sl may be sacrificed for p's emerge cast of card
// c: a creature p controls, or an artifact for "emerge from artifact" (CR
// 702.119b), that can be sacrificed and is not already committed to another
// cost (gorge SacrificeCostCandidates over Sac<1/Creature>).
func (s *State) emergeCand(k *prep, p uint8, c CardID, sl Slot, granted bool) bool {
	if k.t.Cards[c].EmergeArtifact && !granted {
		if s.typesAt(k, sl)&kop.TArtifact == 0 {
			return false
		}
	} else if !s.isCreature(k, sl) {
		return false
	}
	return !s.sacBlocked(k, sl) && !s.picked(s.perms[sl].obj) && s.emergeLeavesAddSac(k, p, c, sl)
}

// offerEmerge offers card o's emerge cast (gorge offerEmerge): once, when
// some candidate leaves the reduced cost payable. via is emergeMayPlay for a
// cast through a permission, whose mana riders anyMana and anyColor are.
//
//go:noinline
func (s *State) offerEmerge(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail, via uint8, anyMana, anyColor bool) {
	if s.castHeldOut(o) || k.gen.anyCantCast && s.castForbidden(k, p, c, o) {
		return
	}
	if !s.spellTargetsFeasibleFrom(k, c, p, o) || !s.spellCostsFeasible(k, c, p, o) {
		return
	}
	if k.t.Cards[c].HasEmerge {
		s.offerEmergeModes(k, d, p, o, c, av, via, anyMana, anyColor)
	}
	if s.emergeGranted(k, p, c, o) {
		s.offerEmergeModes(k, d, p, o, c, av, via|emergeGrantAct, anyMana, anyColor)
	}
}

// offerEmergeModes is offerEmerge for the printed or the granted emerge cost
// mode names: the kicked casts, then the plain one (gorge offerKickedEmerge).
func (s *State) offerEmergeModes(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail, mode uint8, anyMana, anyColor bool) {
	cd := &k.t.Cards[c]
	if k.cards[c].kw&kop.KwKicker != 0 && !cd.HasMultikicker && !DebugKickPlayOff {
		switch {
		case cd.HasAltAdd || cd.HasModeCost || cd.KickerCost.Flags != 0 || k.energyKickPair && energyKickOwed(cd) > 0:
			s.capFull(StallKickRoute) // offerKickedPlay's shapes
		case !hasKicker2(cd):
			s.offerEmergeCost(k, d, p, o, c, av, mode|1<<emergeKickShift, anyMana, anyColor)
		default:
			for sel := uint8(1); sel <= 3; sel++ {
				s.offerEmergeCost(k, d, p, o, c, av, mode|(1+sel)<<emergeKickShift, anyMana, anyColor)
			}
		}
	}
	s.offerEmergeCost(k, d, p, o, c, av, mode, anyMana, anyColor)
}

// offerEmergeCost is offerEmerge for one mode: paid from this position, or
// after a source wearing a bestowed creature was sacrificed for mana.
func (s *State) offerEmergeCost(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail, mode uint8, anyMana, anyColor bool) {
	n := d.N
	s.offerEmergePaid(k, d, p, o, c, av, mode, anyMana, anyColor)
	if d.N == n && k.gen.anyBestow && s.g.availX&(availGaps|availAny|availWalk) == 0 && mode&emergeViaBits == 0 && s.objs[o].zone == kop.ZoneHand && s.anyFreedHost(p, k).any() {
		s.offerEmergeFreed(k, d, p, o, c, mode)
	}
}

// offerEmergePaid is offerEmergeCost from this position.
func (s *State) offerEmergePaid(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail, mode uint8, anyMana, anyColor bool) {
	base, granted := emergeActCost(&k.t.Cards[c], mode), mode&emergeGrantAct != 0
	if s.g.availX&(availGaps|availAny) != 0 && s.g.availX&availWalk == 0 {
		// a census-gap walk (script_gen.go scriptOffers): the best reduced price
		// against the gaps' mana. gorge's prefix search then taps the gap and
		// asks the planner below with its mana floating.
		cost, ok := s.emergeWitnessCost(k, p, c, o, mode)
		if cost = s.riderCost(k, p, cost, anyMana, anyColor); ok && s.castAffordsR(k, p, c, s.restrOriginOfObj(o), &cost, av) {
			d.add(MakeAction(AkMayFlash, TCode(o), 0, mode))
		}
		return
	}
	gorgeSurface := s.cfg&(cfgGorgeAutopay|cfgGorgeLowering) != 0 && !s.offerAll(p) && s.g.availX&availWalk == 0
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		if !s.emergeCand(k, p, c, sl, granted) {
			continue
		}
		cost := s.adjustCost(k, p, c, o, emergeReduce(base, s.emergeSacMV(k, sl))) // spellScope("emerged")
		if s.altTapsCredit(k, p, c, o, s.restrOriginOfObj(o), cost, anyMana, anyColor, av) {
			d.add(MakeAction(AkMayFlash, TCode(o), 0, mode))
			return
		}
		cost = s.riderCost(k, p, cost, anyMana, anyColor)
		if !s.emergeSacPays(k, p, c, o, s.restrOriginOfObj(o), sl, &cost, av) {
			continue
		}
		if gorgeSurface && !s.sneakPoolPays(k, p, c, o, &cost) && !s.convCOpen(k, p, o) {
			continue // the real walk's offer reads the floating pool; the planner's below
		}
		d.add(MakeAction(AkMayFlash, TCode(o), 0, mode))
		return
	}
	if gorgeSurface && s.emergePlanPays(k, p, c, o, av, mode, anyMana, anyColor) {
		// gorge's potential play (potentialModeBaseCostEmerged), lowered
		d.add(MakeAction(AkMayFlash, TCode(o), 0, mode))
	}
}

// emergeSacAffords reports whether av pays cost with the permanent at sl the
// emerge sacrifice: a source that makes its mana by being sacrificed (a
// Treasure, an Eldrazi Spawn) is spent on the one or the other, never both (CR
// 601.2h). A source that taps, by its own or a granted ability (a Spawn beside
// Path of Annihilation), may pay first and be sacrificed after: when leaving
// the source out does not settle it, a plan that only withholds its sacrifice
// does. Lockstep asks as gorge does: its offer and its choice read the floating
// pool, and its planned cast keeps the sacrifice (emergeWitnessKept).
func (s *State) emergeSacAffords(k *prep, p uint8, c CardID, og restrOrigin, sl Slot, cost *kop.ManaCost, av *avail) bool {
	if !s.castAffordsR(k, p, c, og, cost, av) {
		return false
	}
	if DebugEmergeSacTwice || !s.offerAll(p) && !(s.planFees() && s.buildLive()) {
		return true
	}
	if s.offerAll(p) && spellAddCost(k, c).Flags&kop.CostSac != 0 && s.anySacSource(k, p) {
		return s.emergeAddSacAffords(k, p, c, og, sl, cost)
	}
	if !s.sacSelfMana(k, sl) {
		return true
	}
	av2 := *av
	s.removeSrc(k, &av2, sl, s.manaPCAt(k, sl))
	if s.castAffordsR(k, p, c, og, cost, &av2) {
		return true
	}
	rd := payDesc{class: pdSpell, card: c, src: NoSlot, og: og, instant: k.cards[c].instant || s.castFlash(k, p, c)}
	pk := planner{dry: true, try: true, rd: rd, rdSet: true}
	pk.kept.set(sl)
	pc := *cost
	s.tapForPK(k, p, &pc, 0, NoObj, false, false, &pk)
	return pk.found
}

// emergeAddSacAffords is emergeSacAffords for a spell that also has a permanent
// to sacrifice of its own (Arbiter of Woe under Herigast): once the mana is
// made, the emerge sacrifice at sl and enough others must still be there (CR
// 601.2g before 601.2h). Blood Vassal alone beside Herigast makes the {B}{B} or
// is that other sacrifice, not both.
//
//go:noinline
func (s *State) emergeAddSacAffords(k *prep, p uint8, c CardID, og restrOrigin, sl Slot, cost *kop.ManaCost) bool {
	t := s.fork()
	defer s.unfork()
	o := s.perms[sl].obj
	pc := *cost
	if pc.Phyrexian() {
		var av avail
		s.availFor(k, p, &av)
		pc = s.phyWitnessCost(k, p, &av, pc)
	}
	pk := planner{try: true, rd: payDesc{class: pdSpell, card: c, src: NoSlot, og: og, instant: k.cards[c].instant || s.castFlash(k, p, c)}, rdSet: true}
	pk.kept.set(sl)
	t.tapForPK(k, p, &pc, 0, NoObj, false, false, &pk)
	return (pk.needT == 0 || pk.found) && t.objs[o].zone == kop.ZoneBattlefield && t.emergeLeavesAddSac(k, p, c, sl)
}

// DebugEmergeSacTwice lets one permanent pay an emerge cast's mana with its
// sacrifice and be the emerge sacrifice too (mutation testing only).
var DebugEmergeSacTwice bool

// emergeSacPicked reports whether the permanent at sl is the elected sacrifice
// of the emerge cast being paid: the payment does not sacrifice it for mana (CR
// 601.2h). gorge withholds the same abilities (rules/emerge.go emergeSacManaKept).
//
//go:noinline
func (s *State) emergeSacPicked(k *prep, sl Slot) bool {
	return s.sacCostPicked(sl) || !DebugEmergeSacTwice && s.buildLive() && s.bld().cas == casPaid && emergeEntry(k, &s.bld().e) && s.pickedKind(s.perms[sl].obj, pkSac)
}

// DebugEmergeSacNoGrantTap leaves the elected sacrifice's granted {T}
// abilities out of the pip question and the payment window (mutation testing
// only).
var DebugEmergeSacNoGrantTap bool

// emergeSacGrants reads the elected emerge sacrifice at sl when its own mana
// ability is a sacrifice (an Eldrazi Spawn, a Treasure): it may still activate
// a granted ability that only taps (Path of Annihilation, Cryptolith Rite) and
// then be sacrificed for the cost (CR 601.2g, 601.2h). mask is those grants'
// colours and yield the most one of them makes; view is the one of the largest
// yield that makes col (any colour for col < 0), nil for every other source.
// It does not read whether sl can tap now: the window reads the view again
// after tapping it.
//
//go:noinline
func (s *State) emergeSacGrants(k *prep, sl Slot, col int) (view *pcard, mask, yield uint8) {
	if DebugEmergeSacNoGrantTap || k.gen == nil || len(k.gen.grantPC) == 0 || !s.emergeSacPicked(k, sl) {
		return nil, 0, 0
	}
	if own := &k.cards[s.cardAt(sl)]; !own.manaSac && !own.manaSacOnly || !s.grantMay(k, sl) || k.gen.anyCantAct && s.actForbidden(k, sl, true) {
		return nil, 0, 0
	}
	var gi [maxGrants]int16
	n := s.grantIdxs(k, sl, &gi)
	d := s.payDescNow(NoObj)
	n = s.grantsAdmitted(k, sl, &gi, n, &d)
	for i := 0; i < n; i++ {
		g := s.grantView(k.gen, gi[i], sl)
		if !g.manaTap || g.manaSac || g.manaSacOnly || !s.grantCostPayable(k, s.perms[sl].ctrl, g) {
			continue
		}
		m := s.srcMaskAt(g, sl)
		mask |= m
		yield = max(yield, g.manaN)
		if (col < 0 || m&(1<<uint(col)) != 0) && (view == nil || g.manaN > view.manaN) {
			view = g
		}
	}
	return view, mask, yield
}

// emergeSacTapsNow: the elected sacrifice at sl can tap for a granted ability.
func (s *State) emergeSacTapsNow(k *prep, sl Slot) bool {
	view, _, _ := s.emergeSacGrants(k, sl, -1)
	return view != nil && s.grantTapNow(k, sl)
}

// planEmergeSacTap handles, on the bots' menu, a source of mana by sacrifice
// that is the emerge sacrifice of the cast being planned (planner.kept) or paid
// (emergeSacPicked), and on every menu one a spell's own cost sacrifices
// (planner.keptTaps, spellSacTaps): its sacrifice makes no mana, but a granted {T} ability of
// its own still does (phase 2's unit, planGrantsPhase2). It reports whether sl
// is such a source, done for this pass.
//
//go:noinline
func (s *State) planEmergeSacTap(k *prep, p uint8, pk *planner, i int, sl Slot, phase, pass int, g *planGrants) bool {
	if DebugEmergeSacTwice || !s.offerAll(p) && !pk.keptTaps || !pk.kept.has(sl) && !s.emergeSacPicked(k, sl) {
		return false
	}
	if phase == 2 && pass == 1 && g.tap != nil {
		s.planGrantUnit(k, p, pk, i, sl, g.tap, s.isCreature(k, sl))
	}
	return true
}

// emergeBestMV is the largest mana value among the permanents p may sacrifice
// for the emerge cast of c, -1 for none.
func (s *State) emergeBestMV(k *prep, p uint8, c CardID, granted bool) int {
	best := -1
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		if sl := m.first(); s.emergeCand(k, p, c, sl, granted) {
			best = max(best, s.emergeSacMV(k, sl))
		}
	}
	return best
}

// emergeWitnessCost is gorge's planned emerge price (potentialModeBaseCost's
// "emerged" row): the emerge cost less the largest mana value among the
// creatures p may sacrifice, with the cost statics. ok is false when p has no
// candidate.
func (s *State) emergeWitnessCost(k *prep, p uint8, c CardID, o Obj, mode uint8) (kop.ManaCost, bool) {
	best := s.emergeBestMV(k, p, c, mode&emergeGrantAct != 0)
	if best < 0 {
		return kop.ManaCost{}, false
	}
	return s.adjustCost(k, p, c, o, emergeReduce(emergeActCost(&k.t.Cards[c], mode), best)), true
}

// emergeWitnessKept is gorge's planReserving for the emerge cast's
// Sac<1/Creature> part (CR 601.2g-h): the witness for cost with nothing
// reserved when it leaves some candidate creature unsacrificed, else the first
// candidate, in battlefield order, whose reservation (planner.kept: it may
// still tap for mana, but its sacrifice alternative is withheld) leaves a
// witness. An Eldrazi Spawn that is the only creature cannot pay {C} by its
// sacrifice and be the emerge sacrifice too. ok is false when no plan pays.
// noGrant plans from the printed sources and the floating pool alone (a prefix
// search's node, featview.go affordsUngrantedPlayAv).
func (s *State) emergeWitnessKept(k *prep, p uint8, c CardID, o Obj, cost *kop.ManaCost, granted, noGrant bool) (kept slotMask, ok bool) {
	var cands [MaxPerm]Slot
	nc := 0
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		if x := m.first(); s.emergeCand(k, p, c, x, granted) {
			cands[nc] = x
			nc++
		}
	}
	for i := 1; i < nc; i++ {
		for j := i; j > 0 && s.perms[cands[j]].ts < s.perms[cands[j-1]].ts; j-- {
			cands[j], cands[j-1] = cands[j-1], cands[j]
		}
	}
	if nc == 0 {
		return slotMask{}, false
	}
	if s.sneakPoolPays(k, p, c, o, cost) {
		return slotMask{}, true // the floating pool pays: the plan has no step for the planner to find
	}
	wcost := *cost
	if wcost.Phyrexian() && !DebugPhyWitnessWhole {
		var av avail
		s.availFor(k, p, &av)
		wcost = s.phyWitnessCost(k, p, &av, wcost)
	}
	// the probe runs before the cast's build: it prices the spell's own
	// payment, so a restricted source the spell may spend counts (Sage of
	// the Unknowable's {C} for a colourless spell; planner.rd)
	rd := payDesc{class: pdSpell, card: c, src: NoSlot, og: s.restrOriginOfObj(o), instant: k.cards[c].instant || s.castFlash(k, p, c)}
	pk := planner{dry: true, try: true, rd: rd, rdSet: true, noGrant: noGrant}
	pc := wcost
	s.tapForPK(k, p, &pc, 0, NoObj, false, false, &pk)
	if !pk.found {
		return slotMask{}, false
	}
	if s.sacLeft(&pk, &cands, nc) >= 1 {
		return slotMask{}, true
	}
	for i := 0; i < nc && i < planReservationLimit; i++ {
		r := planner{dry: true, try: true, rd: rd, rdSet: true, noGrant: noGrant}
		r.kept.set(cands[i])
		pc := wcost
		s.tapForPK(k, p, &pc, 0, NoObj, false, false, &r)
		if r.found && s.sacLeft(&r, &cands, nc) >= 1 {
			return r.kept, true
		}
	}
	return slotMask{}, false
}

// emergePlanPays reports whether gorge's potential planner finds a witness
// for the emerge cast: the witness price is payable from p's sources and a
// plan leaves a creature to sacrifice (emergeWitnessKept).
func (s *State) emergePlanPays(k *prep, p uint8, c CardID, o Obj, av *avail, mode uint8, anyMana, anyColor bool) bool {
	cost, ok := s.emergeWitnessCost(k, p, c, o, mode)
	cost = s.riderCost(k, p, cost, anyMana, anyColor)
	if !ok || !s.castAffordsR(k, p, c, s.restrOriginOfObj(o), &cost, av) {
		return false
	}
	kept, ok := s.emergeWitnessKept(k, p, c, o, &cost, mode&emergeGrantAct != 0, false)
	return ok && s.emergeWitnessReaches(k, p, c, o, &cost, kept)
}

// emergeSacPays is emergeSacAffords for the cast of o, under the mana
// conversions its permission carries too (mana_convertcreature.go,
// cast_mayconvc.go).
func (s *State) emergeSacPays(k *prep, p uint8, c CardID, o Obj, og restrOrigin, sl Slot, cost *kop.ManaCost, av *avail) bool {
	if s.emergeSacAffords(k, p, c, og, sl, cost, av) || s.convAnyPoolPays(k, p, o, cost) {
		return true
	}
	return s.convCOpen(k, p, o) && convCEach(*cost, func(v kop.ManaCost) bool {
		return s.emergeSacAffords(k, p, c, og, sl, &v, av)
	})
}

// DebugEmergeWitnessOverWaits offers the emerge cast however many triggers its
// planned payment stacks (mutation switch).
var DebugEmergeWitnessOverWaits bool

// emergeWitnessReaches is overloadWitness for the emerge cast: a sorcery-speed
// creature paid by three Eldrazi Spawn beside two Writhing Chrysalis stacks six
// triggers before it can be cast. All of them resolve first (witnessWaits), so it
// is offered; only the mutation's budget of four withholds it.
func (s *State) emergeWitnessReaches(k *prep, p uint8, c CardID, o Obj, cost *kop.ManaCost, kept slotMask) bool {
	if DebugEmergeWitnessOverWaits || !s.anySacSource(k, p) || s.sneakPoolPays(k, p, c, o, cost) ||
		!s.subs[kop.TrigSacrificed].or(s.subs[kop.TrigDies]).or(s.subs[kop.TrigLeaves]).any() {
		return true
	}
	tmp := s.fork()
	defer s.unfork()
	n0 := tmp.npend
	pc := *cost
	pk := planner{try: true, kept: kept}
	tmp.tapForPK(k, p, &pc, 0, NoObj, false, false, &pk)
	if !pk.found || !plannerConsumesSac(&pk) || !s.witnessOverWaits(k, p, c, o, int(tmp.npend)-int(n0), &pk) {
		return true
	}
	return tmp.witnessEndsGameWon(k, p, c, n0, &pk)
}

// beginEmerge casts card o through its emerge cost: an ordinary cast,
// never lowered (castFace), marked so buildCost charges the emerge cost, with
// the sacrifice election open.
//
//go:noinline
func (s *State) beginEmerge(k *prep, o Obj, act uint8) {
	mode, tgt, granted, via := castFace, uint8(0), act&emergeGrantAct != 0, act&emergeViaBits
	switch via {
	case emergeMayPlay:
		mode |= castMayPlay // the permission is spent, its riders taken
	case emergeRetrace:
		mode, tgt = mode|2, retraceTgt
	}
	s.beginCast(k, o, mode, tgt)
	// the plan beginCast armed priced the printed cost, not the emerge cost: gorge arms none for an alternative cost
	s.bld().impPlan, s.bld().impSpared, s.bld().impTaps = false, false, slotMask{}
	switch {
	case via == emergeRetrace && granted:
		s.bld().e.trigPl = trigPlEmergeGR
	case via == emergeRetrace:
		s.bld().e.trigPl = trigPlEmergeR
	case granted:
		s.bld().e.trigPl = trigPlEmergeG
	default:
		s.bld().e.trigPl = trigPlMayFlash
	}
	if sel, kicked := emergeKickSel(act); kicked {
		s.bld().e.flags |= sfKicked
		if sel != 0 {
			s.setKickAlt(o, sel)
		}
	}
	s.bld().cas = casElected
	if s.cfg&(cfgGorgeAutopay|cfgGorgeLowering) != 0 && !s.offerAll(s.bld().e.ctrl) && !(s.bld().convC && s.convCOpen(k, s.bld().e.ctrl, o)) && !s.xAskedFirst(k) {
		s.lowerEmergeWitness(k, o, act)
	}
}

// lowerEmergeWitness taps the sources of gorge's planned emerge cast when the
// floating pool does not pay it: the oracle lowers the potential play
// (potentialModeBaseCostEmerged) by activating the witness's mana abilities
// at priority, then casts from the pool, so the sacrifice ask sees the
// floated mana (gorge emergeSacPayable reads the pool). The witness is the
// emerge cost less the largest mana value among the creatures the caster may
// sacrifice (emergeOfferCost with every candidate admitted), composed with
// the cost statics, as the kicked cast's witness is (cast.go).
func (s *State) lowerEmergeWitness(k *prep, o Obj, mode uint8) {
	e := &s.bld().e
	p, c, granted := e.ctrl, e.card, emergeGrantedEntry(e)
	cost, ok := s.emergeWitnessCost(k, p, c, o, mode)
	var av avail
	s.availFor(k, p, &av)
	if ok && s.altTapsCredit(k, p, c, o, s.restrOriginOfObj(o), cost, e.flags&sfAnyMana != 0, s.bld().bfl&bflAnyColor != 0, &av) {
		return // the pool and the convoke or improvise taps pay it
	}
	printed := cost
	cost = s.buildRider(k, cost)
	if !ok || s.sneakPoolPays(k, p, c, o, &cost) || s.bld().convC && s.convCPoolPays(k, p, o, &cost) {
		return // the pool pays: gorge's walk offers the cast itself, nothing is lowered
	}
	if cost != printed && cost.X == 0 {
		// gorge plans the printed symbols when its sources pay them and the
		// permission's any-type mana only otherwise (as lowerWitnessEx)
		var av avail
		s.availUngranted(k, p, &av)
		if av.affords(&printed, pipMaskOf(&printed), 0) {
			cost = printed
		}
	}
	if cost.Phyrexian() && !DebugPhyWitnessWhole {
		var av avail
		s.availFor(k, p, &av)
		cost = s.phyWitnessCost(k, p, &av, cost)
	}
	noGrant := false
	if cost.X != 0 {
		// the witness is planned at the largest X the sources pay (gorge
		// potentialModeCastPlan's search)
		// over the printed sources, bounded by the mana they and the pool hold
		// and what the sacrifice leaves for {X}, before any other reduction
		// (as lowerWitnessEx)
		var av avail
		s.availFor(k, p, &av)
		if len(k.gen.grantPC) != 0 {
			s.availUngranted(k, p, &av)
		}
		x := min(av.maxX(&cost, pipMaskOf(&cost)), (av.censusTotal()+int(emergeReduce(emergeActCost(&k.t.Cards[c], mode), s.emergeBestMV(k, p, c, granted)).XRed))/int(cost.X))
		for ; x > 0; x-- {
			at := cost.AtX(x)
			if _, ok := s.emergeWitnessKept(k, p, c, o, &at, granted, true); ok {
				noGrant = true
				break
			}
		}
		cost = cost.AtX(max(x, 0))
	}
	n0 := s.npend
	if kept, ok := s.emergeWitnessKept(k, p, c, o, &cost, granted, noGrant); ok && (kept.any() || noGrant) {
		// the witness keeps the creature the sacrifice needs (planReserving)
		w := planner{kept: kept, noGrant: noGrant}
		s.tapForPK(k, p, &cost, 0, NoObj, false, false, &w)
	} else {
		s.tapFor(k, p, &cost, 0, NoObj)
	}
	if s.npend > n0 {
		s.resolveLowerCounterTriggers(k, p, n0, k.cards[c].instant || s.castFlash(k, p, c))
	}
}

// emergeOptions poses the emerge's sacrifice (gorge sacAsk on the reducing
// Sac part): the creatures whose reduced cost stays payable, in battlefield
// order. false = none remains.
func (s *State) emergeOptions(k *prep, d *Decision) bool {
	cas := s.bld().cas
	if s.emergeOptionsAbsorb(k, d, true) {
		return true
	}
	if s.offerAll(s.bld().e.ctrl) && !DebugEmergeTapsWasted && s.convokePickCount() > 0 {
		// no creature leaves the announced taps a mana to pay, so they can't
		// be tapped for this cast (CR 702.51a, 702.126a): the answer that
		// announced them is dropped from the bots' menu (dropDeadEnds)
		return false
	}
	if !DebugEmergeAskedOnce {
		s.bld().cas = cas // still to be asked: a copy of the position must pose the same question
	}
	return s.emergeOptionsAbsorb(k, d, false)
}

// emergeOptionsAbsorb is emergeOptions; with absorb set, only for the creatures
// that leave each permanent announced for convoke or improvise something to pay:
// the emerge reduction is part of the total cost the taps pay (CR 601.2f,
// 702.119a, 702.126a; gorge emergeSacAbsorbs).
func (s *State) emergeOptionsAbsorb(k *prep, d *Decision, absorb bool) bool {
	e := &s.bld().e
	d.N = 0
	absorb = absorb && !DebugEmergeTapsWasted && s.convokePickCount() > 0
	var av avail
	s.availFor(k, e.ctrl, &av)
	gorgeSurface := s.cfg&(cfgGorgeAutopay|cfgGorgeLowering) != 0 && !s.offerAll(e.ctrl) && !s.planFees()
	granted := emergeGrantedEntry(e)
	base := s.emergeEntryCost(&k.t.Cards[e.card])
	og := s.restrOriginOfEntry(e)
	og.xCost = og.xCost || base.X != 0
	tower, vic := s.sacFirstHeld(k, e.ctrl) // a creature to be sacrificed for mana once the rest is paid (mana_sacself.go)
	if tower != NoSlot {
		held := slotMask{}.with(tower)
		if s.sacSelfMana(k, vic) {
			held = held.with(vic)
		}
		s.hideTaps(held)
		s.availFor(k, e.ctrl, &av)
		s.unhide(held)
	}
	for m := s.ctrlM[e.ctrl]; m.any(); m = m.rest() {
		sl := m.first()
		if tower != NoSlot && sl == vic || !s.emergeCand(k, e.ctrl, e.card, sl, granted) {
			continue
		}
		cost := s.adjustCost(k, e.ctrl, e.card, e.obj, emergeReduce(base, s.emergeSacMV(k, sl))).AtX(int(e.x))
		if absorb {
			if _, ok := s.convokeXCost(k, cost, 0); !ok {
				continue
			}
		}
		cost = s.buildRider(k, s.convokeApplyPicks(k, cost)) // the announced taps pay their part (CR 702.51a, 702.126a)
		if !DebugEmergeSacNoDelve {
			cost = s.delveApplyPicks(k, cost) // the cards announced for delve pay their part (CR 601.2f, 702.66a)
		}
		if tower != NoSlot {
			cost = s.sacFirstRest(k, e.ctrl, tower, vic, cost)
		}
		if s.emergeSacPays(k, e.ctrl, e.card, e.obj, og, sl, &cost, &av) && (!gorgeSurface || s.sneakPoolPays(k, e.ctrl, e.card, e.obj, &cost)) {
			d.add(MakeAction(AkChoose, TCode(s.perms[sl].obj), 0, 0))
		}
	}
	if d.N == 0 {
		s.bld().cas = 0
		return false
	}
	d.Kind, d.Sub, d.Player = DkChoose, ChCostSacrifice, e.ctrl
	return true
}

// emergeFit is the i-th kind of creature that may be sacrificed for the emerge
// cast being built, before that is asked, and the permanents still to tap for
// what it leaves of the cost. sac is NoObj when there is no such creature.
func (s *State) emergeFit(k *prep, i int) (sac Obj, fit tapFitPlan, ok bool) {
	e := &s.bld().e
	if s.bld().cas != casEmergeWait || !emergeEntry(k, e) {
		return NoObj, fit, false
	}
	var ids [MaxPerm]CardID
	n := 0
	for m := s.ctrlM[e.ctrl]; m.any(); m = m.rest() {
		sl := m.first()
		if !s.emergeCand(k, e.ctrl, e.card, sl, emergeGrantedEntry(e)) || slices.Contains(ids[:n], s.cardAt(sl)) {
			continue
		}
		if n == i {
			cost := s.adjustCost(k, e.ctrl, e.card, e.obj, emergeReduce(s.emergeEntryCost(&k.t.Cards[e.card]), s.emergeSacMV(k, sl)))
			sac, cost = s.perms[sl].obj, cost.AtX(int(e.x))
			if fit, ok = s.tapFitBuild(k, cost, slotMask{}.with(sl)); !ok {
				// it may tap for mana before it is sacrificed (CR 601.2g)
				fit, ok = s.tapFitBuild(k, cost, slotMask{})
				ok = ok && !slices.ContainsFunc(fit.pick[:fit.n], func(x tapFitPick) bool { return x.o == sac })
			}
			return sac, fit, ok
		}
		ids[n] = s.cardAt(sl)
		n++
	}
	return NoObj, fit, false
}

// emergeXOptions keeps the values of X in d at which some creature may still be
// sacrificed for the emerge cast (gorge emergeXPayable).
func (s *State) emergeXOptions(k *prep, d *Decision) {
	e := &s.bld().e
	x, cas := e.x, s.bld().cas
	old, n := *d, uint16(0)
	for _, absorb := range [...]bool{true, false} {
		if !absorb && s.offerAll(e.ctrl) && !DebugEmergeTapsWasted && s.convokePickCount() > 0 {
			break // as in emergeOptions
		}
		for _, a := range old.Options[:old.N] {
			e.x = objWord(a.Mode())
			var q Decision
			if s.emergeOptionsAbsorb(k, &q, absorb) {
				d.Options[n] = a
				n++
			}
			s.bld().cas = cas
		}
		if n != 0 {
			break
		}
	}
	e.x, d.N = x, n
}

// DebugEmergeAskedOnce loses the election when no creature leaves the announced
// taps something to pay (mutation testing only).
var DebugEmergeAskedOnce bool

// DebugEmergeTapsWasted lets an emerge cast's sacrifice leave nothing for its
// announced convoke and improvise taps to pay (mutation testing only).
var DebugEmergeTapsWasted bool

// emergeEntryCost is emergeActCost for the emerge cast being built.
func (s *State) emergeEntryCost(cd *kop.CardDef) kop.ManaCost {
	e := &s.bld().e
	c := emergeBase(cd, emergeGrantedEntry(e))
	if e.flags&sfKicked != 0 {
		c = s.addKickerPayments(cd, e, c)
	}
	return c
}

// emergeCost is buildCost's emerge arm: the emerge cost, less the picked
// creature's mana value once the election is answered.
func (s *State) emergeCost(k *prep, cd *kop.CardDef) kop.ManaCost {
	c := s.emergeEntryCost(cd)
	if DebugEmergeNoReduce {
		return c
	}
	if s.bld().cas != casPaid {
		if c.X != 0 {
			// X is announced before the creature is chosen (CR 601.2b): it is
			// asked up to what the best one leaves payable (emergeXOptions)
			e := &s.bld().e
			c = emergeReduce(c, max(0, s.emergeBestMV(k, e.ctrl, e.card, emergeGrantedEntry(e))))
		}
		return c
	}
	for i := 0; i < int(s.bld().pickN); i++ {
		if s.bld().pickKs[i] != pkSac {
			continue
		}
		ob := &s.objs[s.bld().picks[i]]
		if ob.zone == kop.ZoneBattlefield {
			return emergeReduce(c, s.emergeSacMV(k, ob.slot))
		}
		return emergeReduce(c, k.t.Cards[ob.card].Cost.MV())
	}
	return c
}

// useEmerge: some card of the table has K:Emerge (CardDef.HasEmerge); a
// genPrep use bit, not a field (TestNoNewFixedStateFields).
var useEmerge = newGenUse(func(t *kop.Table) bool {
	for i := range t.Cards {
		if t.Cards[i].HasEmerge {
			return true
		}
	}
	return false
})

// useEmergeGrant: some static of the table grants emerge (StackKwEmerge).
var useEmergeGrant = newGenUse(func(t *kop.Table) bool {
	return cardsWith(t, func(c *kop.CardDef) bool {
		for i := range c.Abilities {
			if a := &c.Abilities[i]; a.Kind == kop.AbStatic && a.Static.Kind == kop.StatStackKw && a.Static.A == kop.StackKwEmerge {
				return true
			}
		}
		return false
	})
})
