package dirac

import (
	"math/bits"
	"slices"
)

// A sacrifice for mana can change the board beyond the permanent that is gone:
// what it triggers makes an Eldrazi Spawn, or a bestowed Aura that enchanted
// it is a creature again. And a card that it puts into the graveyard is there
// to be targeted or exiled. The solver pays from the board as it stands, so its
// seat gets such a sacrifice as a play of its own when that leads to a play,
// or to a larger amount, the menu lacks. The mana floats, the triggers
// resolve, and the spell is the next choice (CR 605.3a, 117.3c).

// soloHelps: the source at sl can make such a sacrifice.
func (s *State) soloHelps(k *prep, menu []Action, p uint8, sl Slot) bool {
	var cs [MaxPerm]Slot
	nc := s.tapXCands(k, p, sl, &cs)
	for i, c := range cs[:nc] {
		if (i == 0 || !s.sameToken(c, cs[i-1])) && s.soloLeads(menu, p, func(w *State) { w.sacFloat(k, p, sl, c) }, maxFreed) {
			return true
		}
	}
	return false
}

// soloLeads: after the sacrifice do makes, and with what it triggered
// resolved, p has a play or an amount that menu lacks, perhaps after more such
// sacrifices.
func (s *State) soloLeads(menu []Action, p uint8, do func(w *State), left int) (ok bool) {
	w := trialStates.Get().(*State)
	defer func() {
		if recover() != nil {
			w, ok = new(State), false // left half way through a step
		}
		trialStates.Put(w)
	}()
	w.CopyFrom(s)
	w.cfg |= cfgNoElide
	do(w)
	if w.npend == 0 && w.sp == s.sp && w.pl[p].graveN == s.pl[p].graveN && w.bestowHosts(w.k(), p) == s.bestowHosts(s.k(), p) {
		return false // the solver sees all of it
	}
	libs := func(s *State) (n [MaxSeats][2]uint8) {
		for i := range n {
			n[i] = [2]uint8{s.pl[i].libLo, s.pl[i].libHi}
		}
		return n
	}
	before := libs(s)
	w.offerM |= offerTrial // no menu but the last is read
	w.ctl, w.passes = ctlPriority, 0
	var d Decision
	for range 40 {
		w.StepInto(&d)
		if d.Kind == DkNone || w.g.stalled != s.g.stalled {
			return false
		}
		a := d.Options[0]
		if d.Kind == DkPriority {
			if d.Player == p && w.sp <= s.sp {
				if libs(w) != before {
					return false // what it leads to rests on a card nobody has seen
				}
				w.offerM &^= offerTrial
				return s.soloGains(w, menu, p, left)
			}
			a = MakeAction(AkPass, 0, 0, 0)
		}
		w.Apply(a)
	}
	return false
}

// soloGains: p can do more on w than menu, the menu of s, lists.
func (s *State) soloGains(w *State, menu []Action, p uint8, left int) bool {
	k := w.k()
	var d Decision
	w.solverPlays(w.payTable(k, w.paysLifeForBlack(k, p)), &d)
	w.payTableDone(k)
	for _, a := range d.Options[:d.N] {
		if a.Kind() == AkPlayLand {
			continue
		}
		if !w.inMenu(menu, a) || s.soloWidens(w, a, p) {
			return true
		}
	}
	if left <= 1 {
		return false
	}
	for m := w.bestowHosts(k, p); m.any(); m = m.rest() {
		sl := m.first()
		if w.freeHostAb(k, sl) < 0 {
			continue
		}
		for mask := w.freeHostMask(k, sl); mask != 0; mask &= mask - 1 {
			st := freedStep{sl: sl, gi: -1, sacCol: uint8(bits.TrailingZeros8(mask))}
			if w.soloLeads(menu, p, func(w *State) { w.freeHostSac(k, p, st) }, left-1) {
				return true
			}
		}
	}
	return false
}

// freeHostSac sacrifices the permanent at st.sl for its own mana, tapped first
// for the mana an effect lets it make (an Eldrazi Spawn beside Path of Annihilation).
func (s *State) freeHostSac(k *prep, p uint8, st freedStep) {
	if s.g.solveM != 0 && s.g.solveM>>p&1 != 0 {
		s.sacTapFirst(k, p, st.sl, 0)
	}
	s.emergeFreedDo(k, p, st)
}

// offerMute, a bit of offerM between the seats' and offerNoTaps, marks a fork
// whose next menu nobody reads: solverPriority lists no play there. That menu
// would look ahead in turn, and so on from play to play.
const offerMute = 1 << 4

// solverAnswerSet is the answers p has to the questions of play a that name
// its amounts, modes and targets, answering each with the last and going on.
func (s *State) solverAnswerSet(a Action, p uint8) (set []Action) {
	w := trialStates.Get().(*State)
	defer func() {
		if recover() != nil {
			w, set = new(State), nil // left half way through a step
		}
		trialStates.Put(w)
	}()
	w.CopyFrom(s)
	w.cfg |= cfgNoElide
	w.offerM |= offerMute
	defer func() { w.offerM &^= offerMute }()
	undos := w.undos
	w.Apply(a)
	var d Decision
	for w.ctl == ctlBuild {
		if w.StepInto(&d); w.undos != undos || w.g.stalled != 0 {
			return nil
		}
		if d.Kind == DkNone || d.Kind == DkPriority || d.Player != p {
			break
		}
		if d.Kind == DkChoose && (d.Sub == ChX || d.Sub == ChAltAdd || d.Sub == ChMultikick || d.Sub == ChGenPip) || d.Kind == DkModes || d.Kind == DkTarget {
			set = append(set, d.Options[:d.N]...)
		}
		w.Apply(d.Options[d.N-1])
	}
	return set
}

// soloWidens: play a has an answer on w that it has not on s. A token that the
// sacrifice made is no reason to make it.
func (s *State) soloWidens(w *State, a Action, p uint8) bool {
	var had []Action
	for i, x := range w.solverAnswerSet(a, p) {
		if i == 0 {
			had = s.solverAnswerSet(a, p)
		}
		if x.Kind() == AkTarget && IsObjTarget(x.Target()) && w.objs[Obj(x.Target())].of&ofToken != 0 {
			continue
		}
		if !slices.Contains(had, x) {
			return true
		}
	}
	return false
}
