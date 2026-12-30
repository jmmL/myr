package dirac

import (
	"math/bits"
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// A creature that a sacrifice for mana frees.
//
// An Aura cast bestowed is a creature again once the permanent it enchants has left (CR 702.103f). So an Eldrazi Spawn that
// Springheart Nantuko enchants can be sacrificed for {C}, and Phyrexian Tower then take the Nantuko for {B}{B}. No search for a
// play's mana looks for that: they list the creatures there are before the play. An emerge cast finds one such Aura for its own
// sacrifice (kw_emergefreed.go), but not a second one for the Tower.
//
// A seat that is offered every play (Config.OfferAll) gets the sacrifice as a play of its own, as with the costs that can be paid
// in more than one amount (mana_sacoffer.go): the mana floats, the Aura is a creature, and the spell is the next choice (CR
// 605.3a, 117.3c). It is offered only when a play then is on the menu that wasn't, which is tried on a fork.

// DebugNoFreedHosts leaves these plays out (mutation tests).
var DebugNoFreedHosts bool

// bestowHosts is p's permanents that an Aura p bestowed enchants.
func (s *State) bestowHosts(k *prep, p uint8) (m slotMask) {
	if k.gen == nil || !k.gen.anyBestow || !s.planFees() || !s.offerAll(p) || s.offerM&offerTrial != 0 || DebugNoFreedHosts {
		return
	}
	for b := s.ctrlM[SeatIx(p)]; b.any(); b = b.rest() {
		if on := s.perms[b.first()].attached; on != NoSlot && s.perms[on].ctrl == p && s.bestowAttached(k, b.first()) {
			m.set(on)
		}
	}
	return
}

// freeHostAct: a sacrifices such a permanent for its own mana.
func (s *State) freeHostAct(k *prep, a Action) bool {
	if a.Kind() != AkActivate {
		return false
	}
	sl := s.objs[Obj(a.Source())].slot
	return sl != NoSlot && s.bestowHosts(k, s.prio).has(sl) && s.freeHostAb(k, sl) == int(a.Mode())
}

// freeHostAb is the index of the mana ability at sl that sacrifices it, -1 for none that can be activated.
func (s *State) freeHostAb(k *prep, sl Slot) int {
	if !k.sacMana || s.sacBlocked(k, sl) || !s.sacSelfMana(k, sl) {
		return -1
	}
	return int(s.manaPCAt(k, sl).manaAb)
}

// freeHostMask is the kinds of mana that ability makes.
func (s *State) freeHostMask(k *prep, sl Slot) uint8 {
	if mask := uint8(s.manaPCAt(k, sl).manaCol); mask != 0 {
		return mask
	}
	return 1 << kop.C
}

// freeHostOffers adds to p's menu d the sacrifices of such permanents for their own mana that lead to a play d lacks.
func (s *State) freeHostOffers(k *prep, d *Decision, p uint8) {
	n := int(d.N)
	for m := s.bestowHosts(k, p); m.any(); m = m.rest() {
		sl := m.first()
		if ab := s.freeHostAb(k, sl); ab >= 0 && !s.sacPlayAct(k, MakeAction(AkActivate, TCode(s.perms[sl].obj), 0, uint8(ab))) {
			if _, ok := s.freeHostCol(k, d.Options[:n], p, sl); ok {
				d.add(MakeAction(AkActivate, TCode(s.perms[sl].obj), 0, uint8(ab)))
			}
		}
	}
}

// freeHostCol is the kind of mana with which the sacrifice of the permanent at sl leads to a play that menu lacks.
func (s *State) freeHostCol(k *prep, menu []Action, p uint8, sl Slot) (uint8, bool) {
	for mask := s.freeHostMask(k, sl); mask != 0; mask &= mask - 1 {
		col := uint8(bits.TrailingZeros8(mask))
		if s.sacLeadsOn(menu, p, func(w *State) { w.freeHostSac(k, p, freedStep{sl: sl, gi: -1, sacCol: col}) }) {
			return col, true
		}
	}
	return 0, false
}

// freeHostDo makes that sacrifice; p keeps priority.
func (s *State) freeHostDo(k *prep, p uint8, sl Slot) {
	mask := s.freeHostMask(k, sl)
	col := uint8(bits.TrailingZeros8(mask))
	if mask&(mask-1) != 0 { // the kind that the menu's play was found with
		w := trialStates.Get().(*State)
		w.CopyFrom(s)
		var d Decision
		w.StepInto(&d)
		if c, ok := s.freeHostCol(k, d.Options[:d.N], p, sl); ok {
			col = c
		}
		trialStates.Put(w)
	}
	s.filtMemoReset()
	s.freeHostSac(k, p, freedStep{sl: sl, gi: -1, sacCol: col}) // mana_solversolo.go
	s.ctl, s.passes = ctlPriority, 0
}

// sacSoloFrees: the source at sl can sacrifice a creature that such an Aura enchants, and that leads to a play that menu lacks.
func (s *State) sacSoloFrees(k *prep, menu []Action, p uint8, sl Slot) bool {
	hosts := s.bestowHosts(k, p)
	if !hosts.any() {
		return false
	}
	var cs [MaxPerm]Slot
	for _, c := range cs[:s.tapXCands(k, p, sl, &cs)] {
		if hosts.has(c) && s.sacLeadsOn(menu, p, func(w *State) { w.sacFloat(k, p, sl, c) }) {
			return true
		}
	}
	return false
}

// maxFreed is the most such sacrifices in a row that are looked ahead.
const maxFreed = 3

// sacLeadsOn: after the sacrifice do makes, and with what it triggered resolved, p has a play that menu lacks, perhaps after more
// such sacrifices.
func (s *State) sacLeadsOn(menu []Action, p uint8, do func(w *State)) bool {
	if s.g.solveM != 0 && s.solverPays(p) {
		return s.soloLeads(menu, p, do, maxFreed) // mana_solversolo.go
	}
	return s.sacLeadsOnIn(menu, p, do, maxFreed)
}

func (s *State) sacLeadsOnIn(menu []Action, p uint8, do func(w *State), left int) (ok bool) {
	w := trialStates.Get().(*State)
	defer func() {
		if recover() != nil {
			w, ok = new(State), false // left half way through a step
		}
		trialStates.Put(w)
	}()
	w.CopyFrom(s)
	w.cfg |= cfgNoElide
	w.offerM |= offerTrial // the plain menu: each new play in it is tried below
	do(w)
	w.ctl, w.passes = ctlPriority, 0
	var d Decision
	for range 40 {
		w.StepInto(&d)
		if d.Kind == DkNone || w.g.stalled != s.g.stalled {
			return false
		}
		a := d.Options[0]
		if d.Kind == DkPriority {
			w.offerM &^= offerTrial
			if d.Player == p && w.leadsOn(menu, &d, p, left) {
				return true
			}
			if w.sp <= s.sp {
				return false
			}
			w.offerM |= offerTrial
			a = MakeAction(AkPass, 0, 0, 0)
		}
		w.Apply(a)
	}
	return false
}

// leadsOn: a play of d that menu lacks can be completed, or another such sacrifice leads to one.
func (s *State) leadsOn(menu []Action, d *Decision, p uint8, left int) bool {
	v := trialStates.Get().(*State)
	defer func() { trialStates.Put(v) }()
	for _, a := range d.Options[:d.N] {
		if a.Kind() != AkPass && a.Kind() != AkPlayLand && !s.sacPlayAct(s.k(), a) && !s.inMenu(menu, a) && s.finishes(&v, a, p) {
			return true
		}
	}
	if left <= 1 {
		return false
	}
	k := s.k()
	hosts := s.bestowHosts(k, p)
	for m := hosts; m.any(); m = m.rest() {
		sl := m.first()
		if s.freeHostAb(k, sl) < 0 {
			continue
		}
		for mask := s.freeHostMask(k, sl); mask != 0; mask &= mask - 1 {
			col := uint8(bits.TrailingZeros8(mask))
			if s.sacLeadsOnIn(menu, p, func(w *State) { w.emergeFreedDo(k, p, freedStep{sl: sl, gi: -1, sacCol: col}) }, left-1) {
				return true
			}
		}
	}
	return false
}

// inMenu: menu lists a, or the same cast through another once-per-turn permission, or for a card in exile any cast
// of it (the permission is part of the action).
func (s *State) inMenu(menu []Action, a Action) bool {
	o := Obj(a.Source())
	exiled := isCastKind(a.Kind()) && s.objs[o].zone == kop.ZoneExile
	a = a.anyPermission()
	return slices.ContainsFunc(menu, func(b Action) bool {
		return a == b.anyPermission() || exiled && isCastKind(b.Kind()) && Obj(b.Source()) == o
	})
}
