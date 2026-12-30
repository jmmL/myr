package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// The last life of a player whose spell convoke or improvise helps to pay for.
//
// Such a payment has several routes (improviseRoute, tapFitPay, the window), each with its own order of sources. At 1 life Deep
// Analysis with three artifacts tapped for it took its {U} from Cephalid Coliseum, which deals 1 damage, beside a Treasure. The
// player may tap any of their sources (CR 601.2g), so where games are played and not compared with gorge (Config.PlanFees) a payment
// that takes the last life is made again without the sources that hurt, or with as few of them as the life allows.

// DebugTappedSpendsLife leaves the payment as it comes (mutation tests).
var DebugTappedSpendsLife bool

// manaStepSpared is manaStep for the build under way, which keeps the player alive if some payment does.
func (s *State) manaStepSpared(k *prep) bool {
	h, ok := s.tappedSpare(k)
	if !ok {
		return s.manaStep(k)
	}
	s.hideTaps(h)
	stop := s.manaStep(k)
	s.unhide(h)
	return stop
}

// tappedSpare finds the sources to withhold; false: the payment needs no such help, or none helps.
func (s *State) tappedSpare(k *prep) (h slotMask, ok bool) {
	if !k.painMana || k.gen == nil || !k.gen.anyConvoke || !s.planFees() || DebugTappedSpendsLife {
		return h, false
	}
	e := &s.bld().e
	if e.kind != seSpell || !s.tapPaysEntry(k, e) || !s.painSourceOpen(k, e.ctrl) {
		return h, false
	}
	si := SeatIx(e.ctrl)
	owed := s.buildLifeOwed(k, e.ctrl)
	living := int(s.pl[si].life) - owed
	if living <= 0 || living > s.painOpen(k, e.ctrl) || s.manaStepLives(k, h, owed) {
		return h, false
	}
	return s.withoutHurt(k, e.ctrl, func(h slotMask) bool { return s.manaStepLives(k, h, owed) })
}

// withoutHurt is the first set of p's damaging sources without which lives says the payment goes through: all of them, then one less
// each time.
func (s *State) withoutHurt(k *prep, p uint8, lives func(slotMask) bool) (h slotMask, ok bool) {
	for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
		if sl := m.first(); s.manaPCAt(k, sl).painCol != 0 && s.perms[sl].flags&pfTapped == 0 {
			h.set(sl)
		}
	}
	for ; h.any(); h = h.rest() {
		if lives(h) {
			return h, true
		}
	}
	return h, false
}

// manaStepLives: with the sources in h withheld the payment goes through and leaves the player more life than the play still takes.
func (s *State) manaStepLives(k *prep, h slotMask, owed int) bool {
	t := s.fork()
	defer s.unfork()
	si, undos := SeatIx(t.bld().e.ctrl), t.undos
	t.hideTaps(h)
	t.manaStep(k)
	if t.undos != undos || t.g.stalled != s.g.stalled || int(t.pl[si].life) <= owed {
		return false
	}
	if !h.any() || t.ctl != ctlBuild {
		return true
	}
	c := t.convokeApplyPicks(k, xFolded(t.buildCost(k), int(t.bld().e.x)))
	return t.windowWalkSettled(k, t.bld().e.ctrl, &c, t.bld().bfl&bflAnyColor != 0)
}

// lowerSpare is the same for mana made before the cast (lowerWitness): a spell with hybrid pips cast from exile took {U}{U} from an Island
// and Cephalid Coliseum where the Island and a Swamp pay as well.
func (s *State) lowerSpare(k *prep, p uint8) (h slotMask, ok bool) {
	if !k.painMana || !s.planFees() || DebugTappedSpendsLife || !s.painSourceOpen(k, p) {
		return h, false
	}
	owed := s.buildLifeOwed(k, p)
	living := int(s.pl[SeatIx(p)].life) - owed
	if living <= 0 || living > s.painOpen(k, p) {
		return h, false
	}
	made := func(h slotMask) (n int, pays, lives bool) {
		t := s.fork()
		defer s.unfork()
		t.hideTaps(h)
		t.lowerWitnessEx(k, p, NoObj)
		return poolTotal(&t.pl[SeatIx(p)]), h.any() && t.lowerPays(k, p), t.g.stalled == s.g.stalled && int(t.pl[SeatIx(p)].life) > owed
	}
	n, _, lives := made(h)
	if lives {
		return h, false
	}
	return s.withoutHurt(k, p, func(h slotMask) bool {
		m, pays, lives := made(h)
		return lives && (m >= n || pays)
	})
}

// lowerPays: the floating mana, with the restricted mana the spell being cast may spend, pays its cost whatever the taps before made
// beyond it: Ulalek's {C/W}{C/U}{C/B}{C/R}{C/G} is four {C} and an {R}, or four {C} and Cephalid Coliseum's {U}. s is a fork.
func (s *State) lowerPays(k *prep, p uint8) bool {
	if DebugLastLifePlain || s.bld().e.kind != seSpell {
		return false
	}
	cost := s.buildCost(k)
	if cost.X != 0 || cost.Phyrexian() {
		return false
	}
	var tk [maxRB][kop.NumManaKinds]uint8
	s.rbTake(p, s.restrSpendable(k, p, s.bld().e.card, s.restrOriginOfEntry(&s.bld().e)), &tk)
	n, f := 0, hybFaces{}
	if cost.Hyb[0] == kop.HybTwobrid {
		return false
	} else if cost.Hyb[0] != 0 {
		n, f = hybFacesOf(&cost)
	}
	for m := range 1 << n {
		r := cost
		if n != 0 {
			r = f.resolve(cost, n, hybWitnessMask(m, n))
		}
		if s.poolPays(p, &r) {
			return true
		}
	}
	return false
}
