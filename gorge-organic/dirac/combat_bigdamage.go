package dirac

import "math"

// Marked damage of 255 or more. perm.damage is one byte, so 255 stands for
// "255 or more" and genState.bigDmg holds the whole amount: a Mossborn Hydra
// doubled eight times has toughness 256, and damage equal to its toughness
// destroys it (CR 704.5g). A record counts only while its permanent's byte is
// 255; one left by damage since removed is dropped when it is next in the way,
// and all go when damage wears off (cleanupStep, CR 514.2).

// maxBigDmg bounds the permanents whose damage past 255 is kept exactly. One
// more keeps 255, and stops the game (StallDmgMap) if that is less than lethal.
const maxBigDmg = 16

type bigDmgRec struct {
	sl Slot
	n  uint16
}

// damageAt is the damage marked on the permanent at sl.
func (s *State) damageAt(sl Slot) int {
	if d := s.perms[sl].damage; d != 255 {
		return int(d)
	}
	return s.bigDamage(sl)
}

//go:noinline
func (s *State) bigDamage(sl Slot) int {
	for _, r := range s.g.bigDmg[:s.g.nbigDmg] {
		if r.sl == sl {
			return int(r.n)
		}
	}
	return 255
}

// markDamage marks n more damage on the permanent at sl.
func (s *State) markDamage(sl Slot, p *perm, n int) {
	if t := int(p.damage) + n; t < 255 {
		p.damage = uint8(t)
		return
	}
	s.markBigDamage(sl, p, n)
}

//go:noinline
func (s *State) markBigDamage(sl Slot, p *perm, n int) {
	t := min(s.damageAt(sl)+n, math.MaxUint16)
	keep := 0
	for _, r := range s.g.bigDmg[:s.g.nbigDmg] {
		if r.sl != sl && s.perms[r.sl].damage == 255 {
			s.g.bigDmg[keep] = r
			keep++
		}
	}
	clear(s.g.bigDmg[keep:])
	s.g.nbigDmg = uint8(keep)
	p.damage = 255
	if t == 255 {
		return
	}
	if keep == maxBigDmg {
		// 255 already destroys a smaller creature, so only the exact amount on
		// one that could survive it matters
		pw, tough := s.pt(s.k(), sl)
		if s.lethalThreshold(s.k(), sl, pw, tough) > 255 {
			s.capFull(StallDmgMap)
		}
		return
	}
	s.g.bigDmg[keep] = bigDmgRec{sl: sl, n: uint16(t)}
	s.g.nbigDmg++
}
