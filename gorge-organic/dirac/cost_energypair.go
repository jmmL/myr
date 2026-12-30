package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// One energy total, two uses in one payment (CR 107.14, 601.2g-h): an
// energy-paid kicker or repeated payment (Reiterating Bolt's Replicate
// PayEnergy<3>) beside a mana ability that pays energy (Solar Transformer's any
// colour for {E}). The mana ability is activated before the cost is paid, so the
// energy it spends is not there for the additional cost. The kernel holds the
// additional cost's energy back from the mana sources: at the offer
// (offerKickedEnergy) and while the cast is built (energyHeld, read by
// ctrCostPayable). With three {E}, a Transformer funds the plain Bolt's {R} and
// not the replicated one's.
//
// All of it is behind prep.energyKickPair: a table without both halves plays as
// it did. Until this was priced the pair was refused at the start of its games
// (StallEnergyKickMana, exp 179); the reason is no longer raised.
const StallEnergyKickMana = 24

func init() { stallNames[StallEnergyKickMana] = "energykickmana" }

// DebugEnergyKickNoHold prices the additional cost and the mana sources against
// the whole energy total each (mutation testing only: the lockstep must catch it).
var DebugEnergyKickNoHold bool

// energyKickPairOn: t holds both halves (prep.energyKickPair).
func energyKickPairOn(t *kop.Table) bool {
	return cardsWith(t, energyKickCard) && cardsWith(t, energyManaCard)
}

// energyKickCard: c's kicker or repeated payment pays energy.
func energyKickCard(c *kop.CardDef) bool { return energyKickOwed(c) > 0 }

// energyKickOwed is the energy one payment of c's kicker or repeated cost owes.
func energyKickOwed(c *kop.CardDef) uint8 {
	if c.Repeated.Flags&kop.CostPayEnergy != 0 {
		return c.Repeated.N
	}
	if c.KickerCost.Flags&kop.CostPayEnergy != 0 {
		return c.KickerCost.N
	}
	return 0
}

// energyManaCard: c has a mana ability that pays energy.
func energyManaCard(c *kop.CardDef) bool {
	for j := range c.Abilities {
		if a := &c.Abilities[j]; a.Kind == kop.AbMana && a.Cost.Flags&kop.CostPayEnergy != 0 {
			return true
		}
	}
	return false
}

// offerKickedEnergy is offerKickedHand for a card whose additional cost pays n
// energy: the mana is priced with that energy already spent. The caller's census
// cav counted the whole total, so it is retaken.
//
//go:noinline
func (s *State) offerKickedEnergy(k *prep, d *Decision, p uint8, c CardID, o Obj, base kop.ManaCost, cav *avail, n uint8) {
	have := s.g.energy[SeatIx(p)]
	if have < n {
		return
	}
	if DebugEnergyKickNoHold {
		s.offerKickedSel(k, d, p, c, o, base, cav, 0)
		return
	}
	s.g.energy[SeatIx(p)] = have - n
	var av, fav avail
	av.dynSac, av.delve = cav.dynSac, cav.delve
	s.availFor(k, p, &av)
	s.offerKickedSel(k, d, p, c, o, base, s.castGrantAvail(k, p, o, &av, &fav), 0)
	s.g.energy[SeatIx(p)] = have
}

// energyHeld is the energy p's cast under construction still owes for its
// alternative cost (build.payEnergy), its kicker or its repeated payments, which
// no mana ability may spend. The count is one payment until the count ask is
// answered.
//
//go:noinline
func (s *State) energyHeld(k *prep, p uint8) int {
	if n := s.bld().payEnergy; n > 0 && s.ctl == ctlBuild && SeatIx(s.bld().e.ctrl) == SeatIx(p) {
		return int(n) + s.energyKickHeld(k, p)
	}
	return s.energyKickHeld(k, p)
}

// energyKickHeld is energyHeld's part for the kicker or repeated payments.
func (s *State) energyKickHeld(k *prep, p uint8) int {
	if !k.energyKickPair || s.ctl != ctlBuild || DebugEnergyKickNoHold {
		return 0
	}
	e := &s.bld().e
	if e.kind != seSpell || SeatIx(e.ctrl) != SeatIx(p) || e.flags&sfKicked == 0 {
		return 0
	}
	cd := &k.t.Cards[e.card]
	n := int(energyKickOwed(cd))
	if cd.HasMultikicker {
		n *= max(s.multikickCount(e), 1)
	}
	return n
}
