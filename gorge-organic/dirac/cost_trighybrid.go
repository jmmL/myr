package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// A printed trigger's own optional cost with hybrid mana ("you may pay
// {G/W}", Emiel the Blessed; kgen lower_trighybrid.go). gorge's
// triggered-cost window (rules respay.go) offers the pay when the pool or the
// potential bound covers the whole cost, funds it with the planner's witness
// (planHybridCost: the first pip resolution the sources afford) and charges
// it from the pool. Before its pay/decline election it announces each pip
// (rules cumulative.go triggeredCostPipAsk, CR 601.2b): "pay_<A>" and
// "pay_<B>" in printed order, each only while it leaves the cost payable. The PayMana instruction carries
// the pips in F beside the life (kop.PayManaF); the announced faces ride
// State.payHyb, and every read of the parked cost folds them in
// (resPayCost, canPayGen, trigCostPotentialPays).

// raGenPayPip: a trigger's own hybrid cost asks the next pip's face
// (ChGenPip, mode the colour) before its raGenPay election.
const raGenPayPip = raGenManifestDread + 30

// payHybLife marks State.payHyb when the payer may pay 2 life for each {B} of
// the cost (kop.StatPayLifeBlack, K'rrik): once the hybrid pips are announced
// every {B}, printed or chosen, is a {B/P} pip to announce (gorge
// triggeredCostGrantPips). The answer stands though the payment sacrifices the
// static's source (CR 601.2b).
const payHybLife = 1 << 15

// startPayPips parks a trigger's own PayMana ask on its first pip announcement
// and reports whether there is one; the election's pick state is set as execPay
// sets it. A cost no face of which can be paid announces nothing (gorge
// triggeredCostPipAsk): its election is decline-only.
func (s *State) startPayPips(k *prep, p uint8, skip uint16, amt int) bool {
	s.payHyb = 1
	if !s.afterCumulative(k) && s.paysLifeForBlack(k, p) {
		s.payHyb |= payHybLife
	}
	s.g.pickF, s.g.pickZ, s.g.pickLeft, s.g.pickP = skip, kop.PayMana, uint8(amt), p
	if c := s.resPayCost(k); c.Hyb[0] == 0 || !s.afterCumulative(k) && !s.payPipsPayable(k) {
		s.payHyb = 0
		return false
	}
	s.res.ask, s.res.askP = raGenPayPip, p
	return true
}

// payPipFaces is c's first unannounced pip's two faces as modes: a hybrid's
// colours in printed order, a {B/P}'s colour and phyrexianLife.
func payPipFaces(c kop.ManaCost) [2]uint8 {
	if c.Phyrexian() {
		return [2]uint8{uint8(c.TbCol(0)), phyrexianLife}
	}
	first, second := hybColours(c, 0)
	return [2]uint8{uint8(first), uint8(second)}
}

// announcePayPip records the next pip's face (1: the second).
func (s *State) announcePayPip(face uint16) {
	n := bits.Len16(s.payHyb&^payHybLife) - 1
	s.payHyb = s.payHyb&(payHybLife|1<<n-1) | face<<n | 1<<(n+1)
}

// payPipsPayable reports whether some assignment of the pips still to announce
// leaves the pay election open.
func (s *State) payPipsPayable(k *prep) bool {
	if c := s.resPayCost(k); c.Hyb[0] == 0 {
		in := &s.prog(k)[s.res.pc]
		amt, pips := int(s.g.pickLeft), s.cumPips(k, in.B.N) // trig_cumulativepay.go
		return !s.planFees() && s.canPayGen(k, s.g.pickP, kop.PayMana, amt, pips, in.F) || s.trigCostPotentialPays(k, s.g.pickP, kop.PayMana, s.g.pickF, amt, pips, in.F)
	}
	held := s.payHyb
	for face := uint16(0); face < 2; face++ {
		s.announcePayPip(face)
		ok := s.payPipsPayable(k)
		s.payHyb = held
		if ok {
			return true
		}
	}
	return false
}

// payPipOptions offers the next pip's faces that leave the cost payable, in
// printed order; a cumulative upkeep's both (gorge pipAnnounceAsk).
func (s *State) payPipOptions(k *prep, d *Decision) {
	d.Sub = ChGenPip
	held := s.payHyb
	for face, m := range payPipFaces(s.resPayCost(k)) {
		s.announcePayPip(uint16(face))
		if s.afterCumulative(k) || s.payPipsPayable(k) {
			d.add(MakeAction(AkChoose, 0, 0, m))
		}
		s.payHyb = held
	}
}

// applyPayPip records the face; once every pip is announced the election
// is asked, decline-only when the announced cost is unpayable (execPay's
// gate over the announced cost).
func (s *State) applyPayPip(k *prep, a Action) {
	face := uint16(0)
	if payPipFaces(s.resPayCost(k))[0] != a.Mode() {
		face = 1
	}
	s.announcePayPip(face)
	if c := s.resPayCost(k); c.Hyb[0] != 0 {
		return // the next pip's face
	}
	if !s.payPipsPayable(k) {
		s.g.pickF |= pfNoPay
	}
	s.res.ask = raGenPay
}

// announcedHyb resolves c's leading pips to the faces announced so far (none
// outside a trigger's own pip ask) and returns the life they cost.
func (s *State) announcedHyb(c *kop.ManaCost) (life int) {
	v := s.payHyb
	if v == 0 {
		return 0
	}
	if v&payHybLife != 0 {
		*c = c.BlackPhyrexian()
	}
	v &^= payHybLife
	for i, n := 0, bits.Len16(v)-1; i < n && c.Hyb[0] != 0; i++ {
		second := v>>i&1 != 0
		if c.Phyrexian() {
			if second {
				life += 2
			}
			*c = c.ResolveTb(second)
			continue
		}
		a, b := hybColours(*c, 0)
		if second {
			a = b
		}
		*c = c.Resolve(a)
	}
	return life
}

// payPipLife is the life the parked ask's announced faces cost.
func (s *State) payPipLife(k *prep) int {
	if s.payHyb == 0 {
		return 0
	}
	in := &s.prog(k)[s.res.pc]
	c := s.numTimesCost(k, int(s.g.pickLeft), s.cumPips(k, in.B.N))
	s.payManaHyb(k, in.F, &c)
	return s.announcedHyb(&c)
}

// payPipLifeShort reports whether p can no longer pay the life the announced
// faces cost, its mana abilities having been activated (a painland's damage,
// CR 119.4): nothing is paid and the mana stays in the pool.
func (s *State) payPipLifeShort(k *prep, p uint8) bool {
	if s.payHyb == 0 {
		return false
	}
	l := s.payPipLife(k)
	return l != 0 && s.payLife(k, p) < l
}

// resPayCost is the parked PayMana ask's cost: pickLeft generic, the
// instruction's coloured pips (NumTimes-scaled, numTimesCost) and, on a
// PayMana instruction (whose F is no filter), its hybrid pips.
func (s *State) resPayCost(k *prep) kop.ManaCost {
	in := &s.prog(k)[s.res.pc]
	if in.C&0xF == kop.PayManaX {
		// a trigger's own announced {X}: pickLeft is the X and the
		// instruction's XColor$ (if any) makes it pips of that colour
		return s.trigXCostAt(k, int(s.g.pickLeft))
	}
	c := s.numTimesCost(k, int(s.g.pickLeft), s.cumPips(k, in.B.N))
	if in.IsPayMana() {
		s.payManaHyb(k, in.F, &c)
		s.announcedHyb(&c)
	}
	return c
}
