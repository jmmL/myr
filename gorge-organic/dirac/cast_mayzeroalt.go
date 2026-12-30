package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A non-granting may-play static whose alternative cost is {0} on a zone
// (Dragon's Smile: "Once during each of your turns, you may pay {0} rather
// than pay the mana cost for a spell you cast from exile"; kgen's FreeOnly
// static on Exile, CR 118.9). It opens no zone: gorge (rules mayplay.go
// mayPlayAltCosts, mayPlayCastAlts) lists it only beside the plain cast
// another permission makes, as the "mayplay" option at AltCostIndex 1; the
// spell's other costs still apply. The cast at the alternative uses the
// static's once-per-turn turn (gorge stamps its limit key) and spends the
// plain permission as the plain cast would. Cold: every site sits behind
// genPrep.anyZeroAlt.

// StallZeroAltShared: an alternative beside a permission the kernel does not
// price one beside (a raised one, Paradigm), or more casts of one card than
// the markers name (cast_mayalts.go). The game stalls loudly rather than charge
// the wrong cast.
const StallZeroAltShared = 189

func init() { stallNames[StallZeroAltShared] = "zeroaltshared" }

// The target byte of the {0} alternative's cast action: it tells the
// alternative from the plain free cast of the same card (a free permission's,
// castMayPlay|castFree with target 0), whose mode it shares. The apply side
// spends the static's once-per-turn mark only for a marked cast. The free
// marker is for an alternative beside a free plain cast, which keeps the
// plain cast's own permission spend (free); the other beside a priced one.
const (
	zeroAltTgt     = 0xfe
	zeroAltFreeTgt = 0xfd
)

// FeatIsZeroAltTgt reports whether target byte t marks a {0} alternative cast
// (the canonical form follows: FeatMayZeroAltCast).
func FeatIsZeroAltTgt(t uint8) bool { return t == zeroAltTgt || t == zeroAltFreeTgt }

// zeroAltStatic reports whether MayPlayFrom static st is a non-granting
// alternative-cost permission (kop.StMayZeroAlt; Dragon's Smile's {0}, As
// Foretold, Demon of Fate's Design's pay-life, Nissa's pay-energy, Conspiracy
// Unraveler's collect-evidence). The Zone
// byte is the reach (mayPlayFromZone), Weftwalking's plain free shape keeps
// StFreeOnly alone.
func zeroAltStatic(st *kop.Static) bool {
	return st.StFlags&kop.StMayZeroAlt != 0
}

// zeroAlts is the number of {0}-alternative statics that let p's cast of o
// skip its mana cost (zone, controller, condition, filter, unused turn), and
// the first of them.
func (s *State) zeroAlts(k *prep, p uint8, o Obj) (n int, first statSrc) {
	s.mayPlayStaticsOf(k, p, o, true, func(st statSrc) bool {
		if n > 0 && st.a == first.a && st.a.Static.StFlags&kop.StOncePerTurn == 0 {
			return true // a second copy of an unlimited alternative adds no choice (gorge mayPlayAltCosts folds it)
		}
		if n == 0 {
			first = st
		}
		n++
		return true
	})
	return n, first
}

// FeatMayZeroAltCast reports whether a castMayPlay|castFree cast of o by p
// is the alternative of a non-granting static (gorge's "mayplay" option at
// AltCostIndex 1 beside the plain cast another permission makes; the
// canonical form follows). The static's own zone byte is the reach, so the
// zone pre-gate is gone: Dragon's Smile is exile-only, As Foretold's full
// list reaches the hand and the graveyard.
func (s *State) FeatMayZeroAltCast(p uint8, o Obj) bool {
	k := s.k()
	if k.gen == nil || !k.gen.anyZeroAlt {
		return false
	}
	n, _ := s.zeroAlts(k, p, o)
	return n > 0
}

// offerZeroAlt offers the alternatives of o (cast_mayalts.go) beside the plain
// may-play cast in mode that a permission makes. plain is false for a cast the
// kernel does not price an alternative beside (a raised permission, Paradigm):
// it stalls (StallZeroAltShared).
//
//go:noinline
func (s *State) offerZeroAlt(k *prep, d *Decision, p uint8, o Obj, mode uint8, plain, sorc bool, av *avail) {
	if n, _ := s.zeroAlts(k, p, o); n > 0 && !plain {
		s.capFull(StallZeroAltShared)
		return
	}
	s.offerMayAlts(k, d, p, o, 1<<mayAltPriced, mode&castFree != 0, sorc, false, av)
}

// offerMayPlayHandAlt offers the non-granting alternative costs of hand card o
// beside its plain hand cast (gorge legal_walk_hand.go's alternativeCosts
// loop: listed whether or not the plain price is payable, so it rides before
// the plain affordability gates like offerAltHand's own alternative). Each cast
// pays its static's cost and spends its once-per-turn turn (castFlagsGenTgt). A
// keyword's alternative cast (overload, evoke, dash and the rest behind
// prep.altCost) takes no index: gorge lists it as its own cast mode.
func (s *State) offerMayPlayHandAlt(k *prep, d *Decision, p uint8, o Obj, sorc, flashOnly bool, av *avail) {
	if k.gen != nil && k.gen.anyZeroAlt {
		s.offerMayAlts(k, d, p, o, 1<<mayAltPriced, false, sorc, flashOnly, av)
	}
}

// DebugAltFlashOff withholds the off-timing offer of an alternative cast as
// though it had flash (mutation testing only: the lockstep must catch it).
var DebugAltFlashOff bool

// offerMayPlayFlashAlt is the hand walk's timing-failed arm for an alternative
// cost cast as though it had flash (kop.MayAltFlash; Primal Prayers; gorge
// offerMayPlayFlashAlts): the plain cast stays behind the sorcery-timing gate
// and the alternative is the one option added.
//
//go:noinline
func (s *State) offerMayPlayFlashAlt(k *prep, d *Decision, p uint8, o Obj, av *avail) {
	if s.altFlashLive(k, p, o) && !DebugAltFlashOff {
		s.offerMayPlayHandAlt(k, d, p, o, true, true, av) // the static's timing stands in for the sorcery window
	}
}

// altFlashLive reports whether an alternative cast as though it had flash
// covers p's cast of o. The quiet-seat proof reads it too: such a hand card is
// castable at instant speed whatever its type and mana cost.
func (s *State) altFlashLive(k *prep, p uint8, o Obj) bool {
	flash := false
	s.mayPlayStaticsOf(k, p, o, true, func(st statSrc) bool {
		flash = st.a.Static.B == kop.MayAltFlash
		return !flash
	})
	return flash
}

// altFlashCast reports whether the cast being built is made for {E} as though it
// had flash (Primal Prayers): what its payment set off stays on the stack below
// it, as below an instant (CR 117.1a, 702.8a).
//
//go:noinline
func (s *State) altFlashCast(k *prep) bool {
	return k.gen != nil && k.gen.anyAltFlash && s.buildLive() && s.bld().payEnergy != 0 && s.altFlashLive(k, s.bld().e.ctrl, s.bld().e.obj)
}

// tableAltFlash reports whether some alternative-cost static of t is cast as
// though it had flash (genPrep.anyAltFlash).
func tableAltFlash(t *kop.Table) bool {
	for i := range t.Cards {
		for j := range t.Cards[i].Abilities {
			if a := &t.Cards[i].Abilities[j]; a.Kind == kop.AbStatic && a.Static.Kind == kop.StatMayPlayFrom && zeroAltStatic(&a.Static) && a.Static.B == kop.MayAltFlash {
				return true
			}
		}
	}
	return false
}

// tableZeroAlt reports whether some card of t prints a {0}-alternative
// static (genPrep.anyZeroAlt).
func tableZeroAlt(t *kop.Table) bool {
	for i := range t.Cards {
		for j := range t.Cards[i].Abilities {
			if a := &t.Cards[i].Abilities[j]; a.Kind == kop.AbStatic && a.Static.Kind == kop.StatMayPlayFrom && zeroAltStatic(&a.Static) {
				return true
			}
		}
	}
	return false
}

// mayKindMode is the mode of the plain cast a kind record r offers
// (offerMayKind): castFree for a free record.
func mayKindMode(r mayPlay) uint8 {
	if r.kind&kop.MayPlayFree != 0 {
		return castMayPlay | castFree
	}
	return castMayPlay
}

// mayKindAlone reports whether kind record r permits one way of casting alone,
// beside which gorge lists no other alternative (mayPlayPlainGrant): an
// adventure grant's face, or a pay-life one's own cost (CR 118.9a).
func mayKindAlone(r mayPlay) bool {
	return r.kind&kop.MayPlayAdvKind != 0 || r.payLife()
}
