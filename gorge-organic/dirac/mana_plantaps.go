package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// CastCost is the mana cost that the engine sets for the play a, which must be on offer, before its targets and modes are chosen. x is
// scratch.
func (s *State) CastCost(a Action, x *State) kop.ManaCost {
	k := s.k()
	p := s.prio
	x.CopyFrom(s)
	for c := range x.pl[p].pool {
		x.pl[p].pool[c] = keepPool
	}
	x.Apply(a)
	if x.buildLive() {
		return x.buildCost(k)
	}
	return paidFromPool(&x.pl[p].pool)
}

// paidFromPool is what a payment took from a pool of keepPool mana of each kind. A generic cost is paid from {C} first.
func paidFromPool(pool *[kop.NumManaKinds]uint8) (cost kop.ManaCost) {
	cost.Generic = keepPool - pool[kop.C]
	for c := 0; c < 5; c++ {
		cost.Pips[c] = keepPool - pool[c]
	}
	return cost
}

// PlanTaps appends to dst the sources that seat p's automatic payment of cost would tap now, for the cast of o. x is scratch.
func (s *State) PlanTaps(p uint8, cost kop.ManaCost, o Obj, x *State, dst []Obj) []Obj {
	x.CopyFrom(s)
	if cost.Tb != 0 || cost.Snow != 0 {
		return dst
	}
	cost.X = 0
	k := x.k()
	if x.poolPays(p, &cost) {
		return dst
	}
	pk := planner{try: true}
	x.tapForPK(k, p, &cost, 0, o, false, false, &pk)
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		if ob := s.perms[sl].obj; s.perms[sl].flags&pfTapped == 0 && (x.objs[ob].slot != sl || x.perms[sl].flags&pfTapped != 0) {
			dst = append(dst, ob)
		}
	}
	return dst
}
