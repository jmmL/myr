package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// keepTapPayable drops from d the permanents a "tap N untapped ..." part may
// not tap because the activation's mana could then no longer be paid: mana
// abilities come before the costs (CR 601.2g-h), so a creature that has to
// make Eladamri's {G} is not also one of the two it taps. A permanent stays
// while some completion of the part with it still pays. If none would stay,
// d is left as it was. Nothing is dropped on a board with a source the census
// may not count.
//
//go:noinline
func (s *State) keepTapPayable(k *prep, c *kop.Cost, src Slot, d *Decision) {
	e := &s.bld().e
	mana := xFolded(s.buildCost(k), int(e.x))
	p := s.bld().e.ctrl
	if mana.MV() == 0 || s.contGrantLive(k) && (k.contGrantAlways || s.liveGrantGap(k, p)) || s.scriptTapXModelled(k, p).any() {
		return // a granted mana ability one of the player's permanents has, or a sacrifice-another source: the census may miss mana
	}
	var keep [MaxOptions]Action
	n := 0
	for i := 0; i < int(d.N); i++ {
		if s.tapStillPays(k, c, src, &mana, Obj(d.Options[i].Source())) {
			keep[n] = d.Options[i]
			n++
		}
	}
	if n == 0 || n == int(d.N) {
		return
	}
	d.N = 0
	for _, a := range keep[:n] {
		d.add(a)
	}
}

// tapStillPays reports whether, with o tapped for the part (beside the picks
// already made and, for a {T} cost, the source), some choice of the part's
// remaining permanents leaves mana payable.
func (s *State) tapStillPays(k *prep, c *kop.Cost, src Slot, mana *kop.ManaCost, o Obj) bool {
	p := s.bld().e.ctrl
	var marked slotMask
	tap := func(sl Slot) {
		if s.perms[sl].flags&pfTapped == 0 {
			s.perms[sl].flags |= pfTapped
			marked.set(sl)
		}
	}
	tap(s.objs[o].slot)
	for i := 0; i < int(s.bld().pickN); i++ {
		if s.bld().pickKs[i] == pkTapX {
			tap(s.objs[s.bld().picks[i]].slot)
		}
	}
	if c.Flags&kop.CostTap != 0 && src != NoSlot {
		tap(src)
	}
	var av avail
	s.availFor(k, p, &av)
	rest := *c
	rest.N = s.bld().pickLeft - 1
	// av is the mana left with these tapped; costPartDisjoint only asks whether
	// the rest of the part can be found beside a mana av already pays
	ok := av.affords(mana, pipMaskOf(mana), 0) &&
		(rest.N == 0 || s.costPartDisjoint(k, p, src, &rest, mana, &av, pipMaskOf(mana)))
	for m := marked; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped
	}
	return ok
}

// tapPartBegun reports whether the player has already chosen a permanent for
// the tap part: the rest is then asked even with one choice each, as gorge's
// one election over the whole part is.
func (s *State) tapPartBegun() bool {
	for i := 0; i < int(s.bld().pickN); i++ {
		if s.bld().pickKs[i] == pkTapX {
			return true
		}
	}
	return false
}
