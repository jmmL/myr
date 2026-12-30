package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Exp 328: Config.KeepHand, off by default and never set by the lockstep.
//
// The payment planner chooses which sources a cast taps. Its keys keep flexible sources, then the most pips of any single
// card in hand, colour by colour; they never ask whether a card of the hand can still be cast from what is left. So the
// second spell of a turn is sometimes stranded although another payment of the first leaves it castable. For the seats
// of KeepHand, the number of hand cards the remaining sources pay ranks right after the planner's costs (irreversible
// cost, creatures tapped, sources, surplus) and before its flexibility and reserve keys; after the hand cards, the number
// of activated abilities they pay (keepAbilities). The reserve keys then change places: more colours left come before the
// pips of cards that cannot be cast now (exp 314). It reads the payer's own hand and permanents, nothing hidden. limitPlan's boards (a granted basic land type, planLimitUnits sources) keep gorge's keys.

// keepHandOn reports whether seat p pays by Config.KeepHand.
func (s *State) keepHandOn(p uint8) bool { return s.keepM>>p&1 != 0 }

// keepCard notes hand card cost c for the key: an {X} counts as 0, a monocoloured hybrid cost is left out.
func (pk *planner) keepCard(c *kop.ManaCost) {
	if c.Tb == 0 && pk.keepN < len(pk.keep) {
		pk.keep[pk.keepN] = c
		pk.keepN++
	}
}

// keepAbilities notes the mana costs of the activated abilities that seat p could still use this turn once this payment is
// made: those of its permanents, and of the card being cast (exclude) if it is a permanent. Only plain costs count:
// mana, {T}, sorcery timing and once a turn. An ability with a condition, a gate or another cost part is left out, and so
// is a mana ability. A {T} ability of a permanent that also taps for mana (Rogue's Passage) is left out too: the count does
// not know which permanent of a type a payment taps, nor that the ability cannot use its own source's mana.
func (s *State) keepAbilities(k *prep, p uint8, pk *planner, exclude Obj) {
	s.eachKeepAbility(k, p, exclude, func(_ Obj, _ int, c *kop.ManaCost) {
		if pk.keepAN < len(pk.keepA) {
			pk.keepA[pk.keepAN] = c
			pk.keepAN++
		}
	})
}

// eachKeepAbility calls yield with the source, index and cost of each ability that keepAbilities counts.
func (s *State) eachKeepAbility(k *prep, p uint8, exclude Obj, yield func(o Obj, ai int, c *kop.ManaCost)) {
	main := s.active == p && (s.step == kop.StepMain1 || s.step == kop.StepMain2)
	note := func(o Obj, cd *kop.CardDef, sl Slot, tapOK bool) {
		for ai := range cd.Abilities {
			a := &cd.Abilities[ai]
			f := a.Cost.Flags
			if a.Kind != kop.AbActivated || !plainPricedCost(a) || a.Trig.Cond != 0 || a.Gate != (kop.Gate{}) || a.Evidence != 0 || a.Cost.Host != 0 ||
				f&^(kop.CostTap|kop.CostSorcery|kop.CostOncePerTurn) != 0 || k.gen != nil && !ownActivatable(a) {
				continue
			}
			c := &a.Cost.Mana
			if c.MV() == 0 || c.X != 0 || c.Tb != 0 || c.Snow != 0 || f&kop.CostSorcery != 0 && !main || f&kop.CostTap != 0 && !tapOK {
				continue
			}
			if f&kop.CostOncePerTurn != 0 && sl != NoSlot && ai < 8 && s.perms[sl].actUsed&(1<<ai) != 0 {
				continue
			}
			yield(o, ai, c)
		}
	}
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		cid := s.cardAt(sl)
		if k.cards[cid].nAct == 0 || s.perms[sl].ovr.flags&(ovLoseAll|ovLoseAllEOT) != 0 || k.gen != nil && s.genLost(k, sl) {
			continue
		}
		pc := &k.cards[cid]
		if k.gen != nil {
			pc = s.manaPCGen(k, sl)
		}
		note(s.perms[sl].obj, &k.t.Cards[cid], sl, s.perms[sl].flags&pfTapped == 0 && !pc.manaTap && !s.activationSick(k, sl))
	}
	if exclude != NoObj && s.objs[exclude].slot == NoSlot {
		cd := &k.t.Cards[s.objs[exclude].card]
		if cd.Types&(kop.TInstant|kop.TSorcery) == 0 {
			note(exclude, cd, NoSlot, cd.Types&kop.TCreature == 0)
		}
	}
}

// keepRank is KeepHand's key: hand cards still payable, then abilities.
func (pk *planner) keepRank() int {
	r := 0
	if pk.keepN > 0 {
		r = 32 * pk.keepPays(pk.keep[:pk.keepN])
	}
	if pk.keepAN > 0 {
		r += pk.keepPays(pk.keepA[:pk.keepAN])
	}
	return r
}

// keepPays counts the costs of cs that the units outside the current count vector pay, each on its own.
func (pk *planner) keepPays(cs []*kop.ManaCost) int {
	var rem [maxTypes]uint8
	total := 0
	for t := 0; t < pk.nt; t++ {
		ty := &pk.types[t]
		if ty.inert || ty.alt || ty.nocol { // alt: the painful twin of a type counted once
			continue
		}
		used := ty.k
		if ty.pair != 0 {
			used += pk.types[ty.pair-1].k
		}
		if used < ty.avail {
			rem[t] = ty.avail - used
			total += int(rem[t]) * int(ty.n)
		}
	}
	got := 0
	for _, c := range cs {
		need := int(c.Generic)
		for _, n := range c.Pips {
			need += int(n)
		}
		for _, h := range c.Hyb {
			if h != 0 {
				need++
			}
		}
		if need <= total && pk.keepPips(&rem, c, 0, 0) {
			got++
		}
	}
	return got
}

// keepPips assigns the pips of c from colour col (then its hybrid pips from hyb) to distinct remaining units. A unit
// that makes more than one mana pays one pip here: too strict, never too kind.
func (pk *planner) keepPips(rem *[maxTypes]uint8, c *kop.ManaCost, col, hyb int) bool {
	pip, n := 0, 0
	for i := col; i < kop.NumManaKinds; i++ {
		if n = int(c.Pips[i]); n > 0 {
			col, pip = i, 1<<i
			break
		}
	}
	if pip == 0 {
		for ; hyb < len(c.Hyb) && c.Hyb[hyb] == 0; hyb++ {
		}
		if hyb == len(c.Hyb) {
			return true
		}
		for t := 0; t < pk.nt; t++ {
			if rem[t] > 0 && pk.types[t].mask&uint8(c.Hyb[hyb]) != 0 {
				rem[t]--
				ok := pk.keepPips(rem, c, kop.NumManaKinds, hyb+1)
				rem[t]++
				if ok {
					return true
				}
			}
		}
		return false
	}
	return pk.keepColour(rem, c, col, n, 0, hyb)
}

// keepColour takes n units making colour col from types t on, then goes on with the next colour.
func (pk *planner) keepColour(rem *[maxTypes]uint8, c *kop.ManaCost, col, n, t, hyb int) bool {
	if n == 0 {
		return pk.keepPips(rem, c, col+1, hyb)
	}
	for ; t < pk.nt; t++ {
		if rem[t] == 0 || pk.types[t].mask&(1<<col) == 0 {
			continue
		}
		most := min(int(rem[t]), n)
		for k := most; k > 0; k-- {
			rem[t] -= uint8(k)
			ok := pk.keepColour(rem, c, col, n-k, t+1, hyb)
			rem[t] += uint8(k)
			if ok {
				return true
			}
		}
	}
	return false
}
