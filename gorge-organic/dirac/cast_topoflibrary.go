package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// "you may play/cast <cards> from the top of your
// library". gorge's may-play walk (engine/rules/legal_mayplay.go) offers
// one library card: lib[0] of the priority player's own library, matched
// against the permission's filter like any graveyard or exile card (a land
// through the land walk, a nonland through the spell walk). The kgen
// lowering strips TopLibrary from the filter (implied by the zone), so the
// card offered here is the only one the Library permission can match. A
// cast pushes the card from the library (pushBuild: detach, prov =
// Library); a reversed cast returns it to the top (unpushSpell).

// DebugLibTopAnyCard is the mutation knob (TestLibtopMutation): tryLibTop
// offers the SECOND card from the top instead of the top one.
var DebugLibTopAnyCard bool

// tryLibTop offers player p's top library card to try.
func (s *State) tryLibTop(p uint8, try func(Obj)) {
	pl := &s.pl[p]
	i := pl.libLo
	if DebugLibTopAnyCard {
		i++
	}
	if i < pl.libHi {
		try(pl.lib[i])
	}
}

// DebugLibFloatStrandsOff floats every top-of-library cast's mana first (the
// mutation test).
var DebugLibFloatStrandsOff bool

// libFloatStrands reports whether floating the mana of p's cast of the library
// card o before the cast leaves it unmade: the sacrifices for the mana stack more
// triggers than the float waits for, or a source sacrificed for the mana was
// one of the artifacts the cost counted (Refurbished Familiar's affinity with a
// Treasure). The cost is locked in when the spell is proposed (CR 601.2f), so
// that cast is proposed first and its sources are tapped in the payment.
//
//go:noinline
func (s *State) libFloatStrands(k *prep, p uint8, o Obj, mode uint8) bool {
	if DebugLibFloatStrandsOff {
		return false
	}
	if k.cards[s.objs[o].card].cost.Phyrexian() && s.libPipsStrand(k, p, o, mode) {
		return true
	}
	if !s.anySacSource(k, p) {
		return false
	}
	cost, ok := s.plannedCastCost(k, p, o, mode)
	c := s.objs[o].card
	if !ok || s.poolPays(p, &cost) {
		return false
	}
	tmp := s.fork()
	defer s.unfork()
	n0 := tmp.npend
	var pk planner
	pk.try = true
	tmp.tapForPK(k, p, &cost, 0, NoObj, false, false, &pk)
	if !pk.found || !plannerConsumesSac(&pk) {
		return false
	}
	if s.subs[kop.TrigSacrificed].any() && tmp.witnessOverWaits(k, p, c, o, int(tmp.npend)-int(n0), &pk) {
		return true // more stacked triggers than the float waits for
	}
	for i := int(n0); i < int(tmp.npend) && !s.payTriggersWait(p); i++ {
		if pt := &tmp.pend[i]; int(pt.ab) < len(k.t.Cards[pt.card].Abilities) && progMovesLibTop(k.t.Cards[pt.card].Abilities[pt.ab].Prog) {
			return true // the trigger resolves before the cast and takes the card (Guardian of the Forgotten manifests it)
		}
	}
	after, ok := tmp.plannedCastCost(k, p, o, mode)
	return ok && !tmp.poolPays(p, &after) &&
		(DebugLibFloatPlainOnly || !tmp.poolPaysRestr(k, p, c, o, &after)) // Sage of the Unknowable's {C} for a colourless spell floats too
}

// libPipsStrand reports whether the mana of the cost without its Phyrexian pips, which gorge's planner floats, leaves pips that
// neither the pool nor p's life pays (K'rrik, Son of Yawgmoth at 3 life from the top of the library; CR 107.4f, 119.4): the
// pips are then asked first and the sources tapped in the payment (CR 601.2b, 601.2g).
func (s *State) libPipsStrand(k *prep, p uint8, o Obj, mode uint8) bool {
	half, ok := s.plannedCastCost(k, p, o, mode)
	if !ok {
		return false
	}
	printed := &k.cards[s.objs[o].card].cost
	whole := half
	whole.Tb, whole.Hyb = printed.Tb, printed.Hyb
	var av avail
	s.availFor(k, p, &av)
	whole = s.phyWitnessCost(k, p, &av, whole)
	if whole == half {
		return false
	}
	tmp := s.fork()
	defer s.unfork()
	pk := planner{try: true}
	tmp.tapForPK(k, p, &half, 0, NoObj, false, false, &pk)
	return !tmp.poolPays(p, &whole)
}

// DebugLibFloatPlainOnly reads the floated mana without the restricted batches
// the spell may spend (mutation switch).
var DebugLibFloatPlainOnly bool

// progMovesLibTop reports whether a program can move the controller's top
// library card or look below it.
func progMovesLibTop(prog []kop.Instr) bool {
	for i := range prog {
		switch prog[i].Op {
		case kop.OpDraw, kop.OpMill, kop.OpScry, kop.OpSurveil, kop.OpDig, kop.OpDigEx, kop.OpDigUntil, kop.OpDigCounters,
			kop.OpSearch, kop.OpSearchEx, kop.OpShuffle, kop.OpManifest, kop.OpManifestDread, kop.OpCloak, kop.OpRearrange,
			kop.OpExplore, kop.OpConnive, kop.OpConniveCounters, kop.OpDiscover, kop.OpSeek, kop.OpTwoPiles:
			return true
		}
	}
	return false
}
