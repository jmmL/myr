package dirac

import "math/bits"

// Entwine (CR 702.42, Tempest), copied from gorge (rules cast_altcost.go
// entwineCost, legal_walk_hand.go's "(entwined)" offer, cast_begin.go
// castModeEntwined, cast_asks.go castModeAsk):
//
//   - the entwine cost is an optional ADDITIONAL cost offered as its own cast
//     option beside the plain cast (gorge Mode "entwined", the Buyback
//     shape: base + entwine, never an ask). The kernel's kicked cast is that
//     option: CardDef.Entwine cards carry the entwine cost in CardDef.Kicker
//     (no KwKicker; a Sac<N/..> cost is zero mana plus KickerCost,
//     kw_kicker.go) and the paid flag is sfKicked on the entry.
//   - an entwined cast announces EVERY mode (CR 702.42a), and a mode that
//     can't have its targets can't be chosen (CR 700.2a): the offer needs a
//     target for each (entwineTargetsFeasible) and a build that lost one is
//     reversed (CR 733.1). entwineModes is the count; the mode step reads it as the charm's pick count and
//     minimum (twModes, the Teamwork charm's seat), so the picks are the
//     multi-pick charm's.
//   - gorge flags nothing on an entwined spell: StackView.Kicks does not
//     count it (FeatStackKicked).

// DebugEntwinePickOne (mutation test only): an entwined cast picks one mode
// like a plain one.
var DebugEntwinePickOne bool

// DebugEntwineAnyMode (mutation test only): the entwined cast is offered when
// any one mode has a target.
var DebugEntwineAnyMode bool

// FeatEntwineCast reports that object o's kicked cast is gorge's "(entwined)"
// cast: its card has Entwine.
func (s *State) FeatEntwineCast(o Obj) bool {
	return s.k().t.Cards[s.objs[o].card].Entwine
}

// entwineModes is the number of modes the entry being built is announced
// with when it is an entwined cast (ok false: it is not one). During the mode
// stage it is every mode (0, the cast is reversed, when one has no legal
// target); afterwards the modes chosen.
func (s *State) entwineModes(k *prep) (n uint8, ok bool) {
	e := &s.bld().e
	if DebugEntwinePickOne || e.kind != seSpell || e.flags&sfKicked == 0 || !k.t.Cards[e.card].Entwine {
		return 0, false
	}
	if s.bld().stage != bsModes {
		return uint8(bits.OnesCount8(e.mode)), true
	}
	a := s.buildAbility(k)
	if a == nil {
		return 0, false
	}
	for m := 0; m < int(a.NModes); m++ {
		if !s.modeFeasible(k, a, m) && !DebugEntwineAnyMode {
			return 0, true
		}
		n++
	}
	return n, true
}

// entwineTargetsFeasible: every mode of card c's charm has the targets it
// needs, so the entwined cast of the card object o can be announced (CR
// 702.42a, 700.2a; gorge entwinedTargetsAvailable). True for a card without
// Entwine.
func (s *State) entwineTargetsFeasible(k *prep, c CardID, p uint8, o Obj) bool {
	if DebugEntwineAnyMode || !k.t.Cards[c].Entwine {
		return true
	}
	s.g.tgtAllModes = true
	ok := s.spellTargetsFeasibleFrom(k, c, p, o)
	s.g.tgtAllModes = false
	return ok
}
