package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A manifested or cloaked card turned face up for a mana cost (CR 701.40b,
// 701.58b) some symbol of which 2 life may pay: a printed Phyrexian pip, or a
// {B} under kop.StatPayLifeBlack (K'rrik, Son of Yawgmoth: "for each {B} in a
// cost", a special action's too, CR 116.2b). The player announces each pip
// before any mana is paid (CR 107.4f, 601.2b; gorge turnUpPipAsk), a hybrid's
// colour first, and is offered the faces that leave the cost payable. The
// announced faces ride State.payHyb as a trigger's own cost's do
// (cost_trighybrid.go). A printed Morph, Megamorph or Disguise cost with such
// a pip is not announced here (turnUpHybOK, StallPayLifeBlackPair).

// turnUpAskPips: cost has a pip 2 life may pay.
func turnUpAskPips(cost *kop.ManaCost) bool { return cost.Phyrexian() || cost.BlackLife() }

// startTurnUpPips parks the turn-up of o on its first pip; an unpayable one is
// a stale action and does nothing. k is the table p's priority was posed from.
func (s *State) startTurnUpPips(k *prep, o Obj, p, mode uint8, cost kop.ManaCost) {
	if !s.turnUpPipsPayable(k, p, s.objs[o].slot, mode, cost) {
		return
	}
	s.g.pickP, s.g.pickZ, s.g.pickF = p, mode, uint16(o)
	s.payHyb = 1
	if k.plainTbl != 0 {
		s.payHyb |= payHybLife // the {B/P} table: the answer is read on the game's own
	}
	s.ctl = ctlTurnUpPip
}

// turnUpPipsPayable reports whether some assignment of cost's pips still to
// announce is payable (a payHyb of 0: none is announced yet).
func (s *State) turnUpPipsPayable(k *prep, p uint8, sl Slot, mode uint8, cost kop.ManaCost) bool {
	held := s.payHyb
	defer func() { s.payHyb = held }()
	if held == 0 {
		s.payHyb = 1
	}
	c := cost
	life := s.announcedHyb(&c)
	if life != 0 && s.payLife(k, p) < life {
		return false
	}
	if c.Hyb[0] == 0 {
		sp := turnUpSpecial(mode, 0)
		if s.specialAffords(k, p, &c, sp, sl, 0) {
			return true
		}
		if !s.offerAll(p) || !s.sourcesPay(k, p, &c) && !s.turnUpRestrPays(k, p, &c, sp, sl) && !s.turnUpRiderPays(k, p, &c) && !s.turnUpPlannerPays(k, p, &c) {
			return false
		}
		if life == 0 || !k.painMana || s.g.availX != 0 {
			return true // a relaxed walk only bounds: its search asks again on the mana it really made
		}
		t := s.fork() // the sources' damage comes before the pips' life (CR 601.2g-h): try it
		defer s.unfork()
		return t.tapTurnUpPips(k, p, sl, sp, &c, life)
	}
	at := s.payHyb
	for face := uint16(0); face < 2; face++ {
		s.payHyb = at
		s.announcePayPip(face)
		if s.turnUpPipsPayable(k, p, sl, mode, cost) {
			return true
		}
	}
	return false
}

// turnUpPipOptions poses the next pip's payable faces.
func (s *State) turnUpPipOptions(k *prep, d *Decision) {
	p, mode, sl := s.g.pickP, s.g.pickZ, s.objs[Obj(s.g.pickF)].slot
	d.Kind, d.Sub, d.Player = DkChoose, ChGenPip, p
	cost, _, _, _ := s.turnUpCost(k, sl, mode)
	c, held := cost, s.payHyb
	s.announcedHyb(&c)
	for face, m := range payPipFaces(c) {
		s.announcePayPip(uint16(face))
		if s.turnUpPipsPayable(k, p, sl, mode, cost) {
			d.add(MakeAction(AkChoose, 0, 0, m))
		}
		s.payHyb = held
	}
}

// applyTurnUpPip records a pip's face; the last one pays the announced cost,
// tapping sources for what the pool lacks where the action was offered from
// them, and turns the permanent face up.
func (s *State) applyTurnUpPip(k *prep, a Action) {
	p, mode, o := s.g.pickP, s.g.pickZ, Obj(s.g.pickF)
	sl := s.objs[o].slot
	cost, megamorph, _, _ := s.turnUpCost(k, sl, mode)
	c := cost
	s.announcedHyb(&c)
	face := uint16(0)
	if payPipFaces(c)[0] != a.Mode() {
		face = 1
	}
	s.announcePayPip(face)
	c = cost
	life := s.announcedHyb(&c)
	if c.Hyb[0] != 0 {
		return // the next pip's face
	}
	s.payHyb, s.ctl = 0, ctlPriority
	sp := turnUpSpecial(mode, 0)
	if !s.tapTurnUpPips(k, p, sl, sp, &c, life) {
		return // a painful source took the life: nothing is paid, the mana floats
	}
	c = c.AtX(0)
	s.paySpecial(k, p, &c, sp, sl, 0)
	s.loseLife(k, p, life)
	if k.gen.anyTurnUpRepl && s.turnUpAttachStage(k, o, p, mode, 0) {
		return // face_turnupattach.go: the attach ask parks the turn-up still face down
	}
	s.turnUpDone(k, o, p, mode, 0, megamorph)
	s.passes = 0
}

// tapTurnUpPips taps sources for what the pool lacks of the announced cost c
// and reports whether c, and the life its pips take, can now be paid.
func (s *State) tapTurnUpPips(k *prep, p uint8, sl Slot, sp kop.SpecialMask, c *kop.ManaCost, life int) bool {
	if !s.specialAffords(k, p, c, sp, sl, 0) {
		if s.turnUpRiderOnly(k, p, c, sp, sl) {
			s.tapTurnUpRiders(k, p, c)
		} else {
			s.tapForTurnUp(k, p, c, sp, s.perms[sl].obj, &planner{try: true})
		}
		s.flushTurnUpTaps(k)
	}
	return s.specialAffords(k, p, c, sp, sl, 0) && (life == 0 || s.payLife(k, p) >= life)
}
