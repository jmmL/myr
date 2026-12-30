package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Taps by hand: a person at priority taps a chosen source for a chosen colour, before the play the mana is for. The kernel offers no
// such action to a policy or a search (its plans tap as a cost is paid), so these are calls on a State and not Actions; the
// adapter lists them for the seats that asked (engine/game.Config.HandTap).

// ManaTap is one way to tap a source: the kind of mana and how much of it.
type ManaTap struct {
	Obj    Obj
	Colour int // 0 to 5: W U B R G C
	N      int
	// Plain: the tap does nothing but tap the source and float its mana. A sacrifice, a loss of life or a trigger is not plain.
	Plain bool
	Sac   bool // the source is sacrificed
	Life  int  // the life it costs
	// Exert: Arena of Glory's exert ability, {R}{R} that gives a creature haste. Its {R} is mana that floats, else a source tapped for it.
	Exert bool
}

// tapsNow reports whether seat p can tap by hand: it has priority, or a resolution waits for an answer (the caller has checked that it
// is p's, and that a cost is asked for).
func (s *State) tapsNow(p uint8) bool {
	return s.ctl == ctlPriority && s.prio == p || s.ctl == ctlResolve
}

// tappable: the source at sl is untapped, or its mana ability has no {T} in its cost (an Eldrazi Spawn's sacrifice).
func (s *State) tappable(k *prep, sl Slot) bool {
	return s.perms[sl].flags&pfTapped == 0 || s.canSacOnlyNowAt(k, sl)
}

// ManaTaps appends to dst the ways that seat p, at priority or asked for a cost by a resolution, can tap a source of its own
// now, in battlefield order. x is scratch.
func (s *State) ManaTaps(p uint8, x *State, dst []ManaTap) []ManaTap {
	if !s.tapsNow(p) {
		return dst
	}
	k := s.k()
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		if !s.tappable(k, sl) {
			continue
		}
		mask := s.srcMaskAt(s.manaPCAt(k, sl), sl)
		for c := range int(kop.NumManaKinds) {
			if mask>>c&1 == 0 {
				continue
			}
			x.CopyFrom(s)
			if t, ok := x.TapForMana(p, s.perms[sl].obj, c); ok {
				dst = append(dst, t)
			}
		}
		x.CopyFrom(s)
		if t, ok := x.exertForMana(p, s.perms[sl].obj); ok {
			dst = append(dst, t)
		}
	}
	return dst
}

// Tap makes the tap t of ManaTaps.
func (s *State) Tap(p uint8, t ManaTap) (ManaTap, bool) {
	if t.Exert {
		return s.exertForMana(p, t.Obj)
	}
	return s.TapForMana(p, t.Obj, t.Colour)
}

// exertForMana activates the exert ability of seat p's land o (mana_hasteoffer.go). With no mana floating for its cost it needs a
// creature spell that can then be cast with haste.
func (s *State) exertForMana(p uint8, o Obj) (ManaTap, bool) {
	t := ManaTap{Obj: o, Exert: true}
	k, sl := s.k(), s.objs[o].slot
	if !s.tapsNow(p) || sl == NoSlot || !s.ctrlM[p].has(sl) || hasteFiltAb(k, s.cardAt(sl)) < 0 || !s.filtUsable(k, sl) {
		return t, false
	}
	src := NoSlot
	if !s.filtPaid(k, p, sl) {
		ok := false
		if s.ctl == ctlPriority {
			src, ok = s.hasteLandFee(k, p, sl)
		}
		if !ok {
			return t, false
		}
	}
	s.filtMemoReset()
	s.clearPlanSacWitness()
	life, npend := s.pl[p].life, s.npend
	col, _ := s.filtPip(k, sl)
	s.hasteLandDo(k, p, sl, src)
	t.Colour, t.N = int(col), 2
	t.Life = max(0, int(life)-int(s.pl[p].life))
	t.Plain = s.pl[p].life == life && s.npend == npend
	s.passes = 0 // as TapForMana
	return t, s.filtSpent(sl)
}

// TapForMana taps seat p's source o for mana of the kind colour, which floats. It reports false, and may leave s changed, when o can't
// make it: try it on a copy first, or take the tap from ManaTaps.
func (s *State) TapForMana(p uint8, o Obj, colour int) (ManaTap, bool) {
	t := ManaTap{Obj: o, Colour: colour}
	sl := s.objs[o].slot
	if !s.tapsNow(p) || sl == NoSlot || !s.ctrlM[p].has(sl) || !s.tappable(s.k(), sl) {
		return t, false
	}
	k := s.k()
	s.filtMemoReset()
	s.clearPlanSacWitness()
	pl := &s.pl[p]
	pool, life, npend, mine := pl.pool, pl.life, s.npend, s.ctrlM[p]
	pl.pool = [kop.NumManaKinds]uint8{}
	var cost kop.ManaCost
	cost.Pips[colour] = 1
	pk := planner{try: true, only: true, onlySl: sl}
	s.tapForPK(k, p, &cost, 0, NoObj, false, false, &pk)
	t.N = int(pl.pool[colour])
	other := 0
	for c := range pool {
		if c != colour {
			other += int(pl.pool[c])
		}
		pl.pool[c] += pool[c]
	}
	t.Plain = other == 0 && pl.life == life && s.npend == npend && s.ctrlM[p] == mine && s.perms[sl].flags&pfTapped != 0
	t.Life = max(0, int(life)-int(pl.life))
	t.Sac = s.objs[o].slot != sl
	s.passes = 0 // an action between two passes: both seats must pass again (CR 117.4)
	return t, pk.found && t.N > 0
}

// SourcesFor is how many of seat p's untapped mana sources the automatic payment uses up for the answer a, which pays a cost that a
// resolution asks for. x is scratch.
func (s *State) SourcesFor(p uint8, a Action, x *State) (n int) {
	k := s.k()
	x.CopyFrom(s)
	x.Apply(a)
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		if s.perms[sl].flags&pfTapped != 0 || s.srcMaskAt(s.manaPCAt(k, sl), sl) == 0 {
			continue
		}
		if now := x.objs[s.perms[sl].obj].slot; now == NoSlot || x.perms[now].flags&pfTapped != 0 {
			n++
		}
	}
	return n
}

// Pool is seat p's floating mana, W U B R G C.
func (s *State) Pool(p uint8) [kop.NumManaKinds]uint8 { return s.pl[p].pool }
