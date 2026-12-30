package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// The per-part bounds of a cast's or activation's announced {X}: the cost
// parts that also announce a count cap the X menu (CR 107.3, 601.2b). Cold
// code: buildStep reaches it only behind the announcing-part bits (cast.go's
// bsX gate).

// xPartClamps caps the X ask by each announcing part: PayLife<X> by life,
// Sac<X/Spec> by the sacrifice candidates, ExileFromGrave<X/Spec> by the
// graveyard's and Discard<X/Spec> by the hand's.
//
//go:noinline
func (s *State) xPartClamps(k *prep, cost *kop.ManaCost, mx int) int {
	if k.gen != nil {
		if k.gen.anyLifeX {
			mx = s.lifeXClamp(k, cost, mx)
		}
		if k.gen.anySacX {
			mx = s.sacXClamp(k, cost, mx)
		}
		if k.gen.anyExileX {
			mx = s.exileXClamp(k, cost, mx)
		}
		if k.gen.anyBlightX {
			mx = s.blightXClamp(k, cost, mx) // Blight<X> (cost_blightx.go)
		}
		if k.gen.uses.has(useEnergyX) {
			mx = s.energyXClamp(k, cost, mx) // PayEnergy<X> (cost_energyx.go)
		}
	}
	if pc := s.buildPickCost(k); pc != nil && pc.DiscardX {
		mx = s.discardXClamp(k, cost, mx)
	}
	return mx
}

// xPartClampsHi is xPartClamps for the reduced-cost ceiling: the parts whose
// candidates can only cap the plain mana bound are re-clamped there.
//
//go:noinline
func (s *State) xPartClampsHi(k *prep, cost *kop.ManaCost, hi int) int {
	if k.gen != nil && k.gen.anyExileX {
		hi = s.exileXClamp(k, cost, hi)
	}
	if pc := s.buildPickCost(k); pc != nil && pc.DiscardX {
		hi = s.discardXClamp(k, cost, hi)
	}
	return hi
}

// DebugXPickLifeUncapped is the mutation switch: the raised X ceiling is not
// re-capped by an announced PayLife<X> or PayEnergy<X> part.
var DebugXPickLifeUncapped bool

// xResourceCapHi re-caps the raised X ceiling hi by the announced PayLife<X>
// and PayEnergy<X> parts. A convoke, improvise, waterbend or delve credit
// raises hi past mx because each pick pays one generic of the X total, but it
// pays mana only: the same X is still paid in life or energy, so neither can
// exceed the payer's life or energy (CR 119.4, 107.14, 601.2b). gorge xAsk
// applies its life and energy caps after the convoke credit
// (cast_subcounter.go applyCap). Toxic Deluge cast with an improvise pick
// from Archway of Innovation at 17 life offered X = 18 (std-mh3 pair 890).
//
//go:noinline
func (s *State) xResourceCapHi(k *prep, hi int) int {
	if k.gen == nil || DebugXPickLifeUncapped {
		return hi
	}
	p := SeatIx(s.bld().e.ctrl)
	if k.gen.anyLifeX && s.lifeXBuilding(k) {
		hi = min(hi, max(0, min(s.payLife(k, p), 255)))
	}
	if k.gen.uses.has(useEnergyX) && s.energyXBuilding(k) {
		hi = min(hi, min(int(s.g.energy[p]), 255))
	}
	return hi
}
