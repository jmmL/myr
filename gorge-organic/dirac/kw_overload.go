package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Overload (CR 702.96a): "You may cast this spell for its overload cost. If
// you do, change its text by replacing every instance of the word 'target'
// with the word 'each.'"
//
// The hand offers the overloaded cast at CardDef.OverloadCost (gorge's
// "overloaded" option, altcast_modes.go altOverload: a potential play with no
// target check, offered like warp/impending/evoke before the plain
// affordability gate). It rides AkCast mode 0 with castOverloadTgt in the
// target byte; the cast's target stage asks nothing (the spell has no
// targets), and the resolution runs CardDef.OverloadProg, kgen's each-variant
// of the printed program, instead of the printed spell ability. The mode bit
// survives on a stack copy, so a copy of an overloaded spell is overloaded
// too: copy_gen.go clears it only for an impended (ab == 255) permanent
// spell, and CR 707.10 / 702.96c make the text change copiable (gorge
// agrees: state.FlagOverloaded is deliberately not in CastProvenanceFlags).
//
// Provenance rides stackEntry.mode's impending bit: a card has overload or
// impending/dash, never both (kgen refuses the combination), so the bit reads
// as overloaded only on a HasOverload card. The bit is also the one
// copy_gen.go clears for impending/dash/dash casts.

// castOverloadTgt in an AkCast's target byte (mode 0, from the hand) is the
// cast for the card's overload cost (offerOverloadHand).
const castOverloadTgt = 5

// overloaded reports whether e is a spell cast for its overload cost.
func (e *stackEntry) overloaded(k *prep) bool {
	return e.kind == seSpell && k.t.Cards[e.card].HasOverload && e.mode&(modeImpended|seFaceDown) == modeImpended
}

// offerOverloadHand offers hand card o's overloaded cast (gorge's
// "overloaded" option). The caller has checked the card's timing and the
// cast prohibition; it runs before the plain affordability gate, and it does
// not require a legal target: overload's "each" has no target to announce
// (CR 702.96b), so the cast is legal with no matching permanent at all.
func (s *State) offerOverloadHand(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail) {
	cd := &k.t.Cards[c]
	oc := s.adjustCost(k, p, c, o, cd.OverloadCost) // the reduction applies to an alternative cost too (CR 601.2f)
	if len(k.gen.grantPC) != 0 && s.g.availX&availWalk != 0 {
		// gorge's potential walk counts a restricted mana ability only for a
		// payment its restriction admits; a hand-barred grant puts no cast on
		// the walk grantCap reads (as offerImpendingHand)
		var ha avail
		s.walkHandAvail(k, p, payDesc{class: pdSpell, card: c, src: NoSlot, og: s.restrOriginOfObj(o)}, &ha)
		av = &ha
	}
	tapped := s.altTapsPay(k, p, c, o, s.restrOriginOfObj(o), oc, false, false, av)
	if !tapped && !av.affords(&oc, pipMaskOf(&oc), 0) && (!s.rbAny(p) && !k.restrSrc || !s.restrFallback(k, p, c, s.restrOriginOfObj(o), &oc, av)) && !s.energyPaysOffer(k, p, oc) {
		return
	}
	if !s.spellCostsFeasible(k, c, p, o) || !s.altAddCastable(k, c, p, o, &oc, av) {
		return
	}
	if !tapped && k.sacMana && !s.overloadWitness(k, p, c, o, &oc) {
		return
	}
	if s.castHeldOut(o) {
		return
	}
	d.add(MakeAction(AkCast, TCode(o), castOverloadTgt, 0))
}

// overloadWitness mirrors gorge's potentialWitnessReaches for the overloaded
// cast (kickWitness for a kicked one): the planner's witness sacrifices the
// sources its plan needs before the play is offered again, and lets at most
// witnessWaits stacked triggers resolve, so a sorcery-speed overload whose
// sacrifices stack more than that is not offered, unless those triggers win
// the game (CR 601.2g-h, 603.3). The overloaded cast announces no target (CR
// 702.96b), so no target is rechecked.
//
//go:noinline
func (s *State) overloadWitness(k *prep, p uint8, c CardID, o Obj, cost *kop.ManaCost) bool {
	if !s.anySacSource(k, p) || !s.subs[kop.TrigSacrificed].or(s.subs[kop.TrigDies]).or(s.subs[kop.TrigLeaves]).any() {
		return true
	}
	tmp := s.fork()
	defer s.unfork()
	n0 := tmp.npend
	var pk planner
	pk.try = true
	tmp.tapForPK(k, p, cost, 0, NoObj, false, false, &pk)
	if !pk.found || !plannerConsumesSac(&pk) {
		return true
	}
	if chk := (planner{dry: true, noGrant: true}); !s.tapForPKFound(k, p, cost, &chk) {
		return true // only a granted source completes it: the prefix search's play, no witness (kickWitness)
	}
	if !s.witnessOverWaits(k, p, c, o, int(tmp.npend)-int(n0), &pk) {
		return true
	}
	return tmp.witnessEndsGameWon(k, p, c, n0, &pk)
}

// overloadProg is the program the resolving entry runs: the overloaded
// cast's each-variant, else the printed spell ability's program.
func (s *State) overloadProg(k *prep) []kop.Instr {
	e := &s.res.e
	if e.overloaded(k) && len(k.t.Cards[e.card].OverloadProg) != 0 {
		return k.t.Cards[e.card].OverloadProg
	}
	return nil
}
