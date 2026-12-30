package dirac

// Extort (CR 702.101a): "Whenever you cast a spell, you may pay {W/B}. If you
// do, each opponent loses 1 life and you gain that much life." The {W/B} is the
// SpellCast trigger's own cost (gorge engine/cards/kw_extort.go), an OpIfPaid
// PayMana with a hybrid pip (cost_trighybrid.go); the paid body is one OpExt
// ExtExtort, the drain.

// extortDrain is a paid Extort's drain: each opponent still in the game loses
// 1 life, then the controller gains one per opponent. The walk starts after
// the controller and wraps (gorge effExtort over AliveFrom(controller)),
// skipping the controller and any lost seat. The gain is the life the
// opponents really lost: none from one whose total can't change (CR 119.8,
// Flare of Fortitude), two from one whose loss is doubled.
func (s *State) extortDrain(k *prep, p uint8) {
	n := 0
	seats := s.nSeats()
	for i := uint8(1); i < seats; i++ {
		q := (p + i) % seats
		if s.pl[q].lost {
			continue
		}
		n += s.loseLifeN(k, q, 1)
	}
	if n > 0 {
		s.gainLife(k, p, n)
	}
}

// loseLifeN is loseLife reporting the life seat p really lost: 0 when its
// total can't change, more than n under a doubler (CR 119.3, 119.8).
func (s *State) loseLifeN(k *prep, p uint8, n int) int {
	was := s.pl[p].lifeLost
	s.loseLife(k, p, n)
	return int(s.pl[p].lifeLost - was)
}
