package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Arena of Glory at priority: "{R}, {T}, Exert this land: Add {R}{R}. If any of that mana is spent on a creature spell, it gains
// haste until end of turn."
//
// No payment plan needs the exert: with another source paying its {R} it makes no more mana than the land's plain {T}, so a menu
// built from plans never offers the haste. gorge's own menu has it, for a player who taps an {R} by hand first. A seat that is
// offered every play (Config.OfferAll) gets both steps as one activation of the exert ability: the {R} comes from the pool, or
// from one source tapped for it, and {R}{R} floats. Casting the creature is the player's next choice.
//
// It is offered only when some creature spell can then be cast with haste: the exert costs the next untap step, and the mana is
// gone at the end of the step. That is tried on a fork with the casts themselves, for each kind of source that could pay the {R}.

// hasteFiltAb is the index of card c's exert ability, or -1.
func hasteFiltAb(k *prep, c CardID) int {
	if k.gen == nil || !k.gen.uses.has(useHasteFloat) || !kop.HasteFilterCard(&k.t.Cards[c]) {
		return -1
	}
	return int(k.gen.filt(c))
}

// hasteLandOffers adds the exert activations p may make to d, whose casts are listed already.
func (s *State) hasteLandOffers(k *prep, d *Decision, p uint8) {
	if k.gen == nil || !k.gen.uses.has(useHasteFloat) || s.offerM&offerTrial != 0 || DebugNoHasteLandOffer {
		return
	}
	creature := false
	for _, a := range d.Options[:d.N] {
		creature = creature || s.castsCreature(k, a)
	}
	if !creature {
		return // the exert adds no mana, so what can't be cast now can't be then
	}
	for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
		sl := m.first()
		if ab := hasteFiltAb(k, s.cardAt(sl)); ab >= 0 && s.filtUsable(k, sl) {
			if _, ok := s.hasteLandFee(k, p, sl); ok {
				d.add(MakeAction(AkActivate, TCode(s.perms[sl].obj), 0, uint8(ab)))
			}
		}
	}
}

// castsCreature: a casts a card as a creature spell.
func (s *State) castsCreature(k *prep, a Action) bool {
	switch a.Kind() {
	case AkPass, AkPlayLand, AkActivate:
		return false
	}
	o := Obj(a.Source())
	if s.objs[o].zone == kop.ZoneBattlefield {
		return false
	}
	c := &k.t.Cards[s.objs[o].card]
	if c.Types&kop.TCreature != 0 {
		return true
	}
	for _, f := range c.Faces {
		if f != 0 && k.t.Cards[f].Types&kop.TCreature != 0 {
			return true
		}
	}
	return false
}

// hasteLandFee finds the source to tap for the {R} of the exert land at sl (NoSlot: it floats already), one after which a creature
// spell can be cast with haste. Sources of fewer colours come first, then the older.
func (s *State) hasteLandFee(k *prep, p uint8, sl Slot) (src Slot, ok bool) {
	w := s.fork()
	defer s.unfork()
	if s.filtPaid(k, p, sl) {
		return NoSlot, s.hasteLandWorks(w, k, p, sl, NoSlot)
	}
	col, _ := s.filtPip(k, sl)
	var tried [8]CardID
	nt := 0
	for n := 1; n <= kop.NumManaKinds; n++ {
	next:
		for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
			fs := m.first()
			if fs == sl || !s.canTapForMana(k, fs) {
				continue
			}
			mask := s.srcMaskAt(s.manaPCGen(k, fs), fs)
			if mask>>uint(col)&1 == 0 || bits.OnesCount8(mask) != n {
				continue
			}
			c := s.cardAt(fs)
			for _, x := range tried[:nt] {
				if x == c {
					continue next // another copy of a source that didn't do
				}
			}
			if s.hasteLandWorks(w, k, p, sl, fs) {
				return fs, true
			}
			if nt < len(tried) {
				tried[nt], nt = c, nt+1
			}
		}
	}
	return NoSlot, false
}

// hasteLandDo pays the {R} from src (NoSlot: from the pool) and activates the exert ability of the land at sl.
func (s *State) hasteLandDo(k *prep, p uint8, sl, src Slot) {
	col, _ := s.filtPip(k, sl)
	if src != NoSlot {
		s.filtDo(k, p, filtStep{sl: src, ans: uint8(col)})
	}
	s.filtDo(k, p, filtStep{sl: sl, ans: 1 + uint8(col), gap: true})
}

// hasteLandWorks: on w, a copy of s, a creature spell is cast with haste once the land at sl is exerted with src's {R}.
func (s *State) hasteLandWorks(w *State, k *prep, p uint8, sl, src Slot) bool {
	w.CopyFrom(s)
	w.offerM |= offerTrial
	w.hasteLandDo(k, p, sl, src)
	if w.g.stalled != 0 || w.pl[SeatIx(p)].life <= 0 || !w.filtSpent(sl) {
		return false
	}
	var d Decision
	w.priorityOptions(k, &d)
	t := trialStates.Get().(*State)
	defer func() { trialStates.Put(t) }()
	for _, a := range d.Options[:d.N] {
		if !w.castsCreature(k, a) {
			continue
		}
		for last := range 2 {
			ok, asked, crashed := w.tryLine(t, a, p, 255, last)
			if ok && t.castWithHaste(Obj(a.Source())) {
				return true
			}
			if crashed {
				t = new(State) // left half way through a step
			}
			if !asked {
				break
			}
		}
	}
	return false
}

// castWithHaste: the spell o is on the stack with such mana spent on it. The
// triggers of its payment may be above it (mana_paytriggers.go).
func (s *State) castWithHaste(o Obj) bool {
	for i := int(s.sp) - 1; i >= 0; i-- {
		if e := &s.stack[i]; e.kind == seSpell && e.obj == o {
			return e.remVer&spellManaHaste != 0
		}
	}
	return false
}

// filtSpent: the activation tapped the land at sl.
func (s *State) filtSpent(sl Slot) bool { return s.perms[sl].flags&pfTapped != 0 }

// hasteLandBegin plays the activation a names when it is an exert land's. false: it is not.
func (s *State) hasteLandBegin(k *prep, a Action) bool {
	if a.Kind() != AkActivate || k.gen == nil || !k.gen.uses.has(useHasteFloat) {
		return false
	}
	sl := s.objs[Obj(a.Source())].slot
	if sl == NoSlot || hasteFiltAb(k, s.cardAt(sl)) != int(a.Mode()) {
		return false
	}
	p := s.prio
	src, _ := s.hasteLandFee(k, p, sl)
	s.hasteLandDo(k, p, sl, src)
	s.ctl, s.passes = ctlPriority, 0
	return true
}

// DebugNoHasteLandOffer is the mutation switch: the exert is never offered.
var DebugNoHasteLandOffer bool
