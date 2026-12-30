package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A mana ability that sacrifices another permanent (Phyrexian Tower's "{T}, Sacrifice a creature: Add {B}{B}", Ashnod's Altar) in
// the window of a ward or an "unless you pay" cost (CR 605.3a, 118.12a). It is a last resort, as gorge's window lists it (rules
// unless_sac.go): only a cost that cannot be paid without such a sacrifice takes one, after the other sources are tapped. The payer
// chooses the permanent (raGenWinTap). Both the window's own walk and Config.PlanFees come through payWindowWalk.

// DebugNoFeeSac leaves these sacrifices out of the fee windows (the mutation tests).
var DebugNoFeeSac bool

// feeSacTowers bounds the sources with a plain {T} ability beside the sacrifice for which both are tried.
const feeSacTowers = 4

// feeSac: the fee windows may sacrifice for the source at sl. One whose mana is restricted is not priced, and one whose mana depends
// on the permanent (Squandered Resources) is an ordinary source of the window (windowTapXOffer).
func (s *State) feeSac(k *prep, sl Slot) bool {
	ab := k.tapXAbOf(s.cardAt(sl))
	return ab != nil && kop.SacXMana(ab) && !kop.SacReflManaAb(ab) && ab.ManaRestrict == 0 && ab.ManaRestrictAb == 0
}

// feeSacs is p's sources that can make such a sacrifice now.
func (s *State) feeSacs(k *prep, p uint8) slotMask {
	var m slotMask
	for b := s.scriptTapX(k, p); b.any(); b = b.rest() {
		if sl := b.first(); s.feeSac(k, sl) {
			m = m.with(sl)
		}
	}
	return m
}

// feeSacPlan reports whether cost can be paid only with such a sacrifice, and which sources give up their plain {T} ability for it:
// the earliest in battlefield order keep theirs where they can, as gorge's window answers them.
//
//go:noinline
func (s *State) feeSacPlan(k *prep, p uint8, cost *kop.ManaCost, unless bool) (kept slotMask, ok bool) {
	if !k.tapMana || DebugNoFeeSac {
		return kept, false
	}
	sacs := s.feeSacs(k, p)
	if !sacs.any() || s.poolPays(p, cost) || s.affordsFor(k, p, cost) || s.nonSpellRestrAffords(k, p, cost) || s.feeSacTry(k, p, cost, unless, kept, false) {
		return kept, false
	}
	var order [MaxPerm]Slot
	var towers [feeSacTowers]Slot
	n := 0
	for _, sl := range order[:s.battlefieldOrder(p, sacs, order[:], 0)] {
		if n < feeSacTowers && k.tapXSecond(s.cardAt(sl)) && s.windowCanTap(k, sl) {
			towers[n] = sl
			n++
		}
	}
	for set := 0; set < 1<<n; set++ {
		var try slotMask
		for i, sl := range towers[:n] {
			if set>>(n-1-i)&1 != 0 {
				try = try.with(sl)
			}
		}
		if s.feeSacTry(k, p, cost, unless, try, true) {
			return try, true
		}
	}
	return kept, false
}

// feeSacTry reports whether the window pays cost on a copy with kept's sources held for their sacrifice; sac false: with none made.
func (s *State) feeSacTry(k *prep, p uint8, cost *kop.ManaCost, unless bool, kept slotMask, sac bool) bool {
	t := s.fork()
	defer s.unfork()
	life := t.pl[SeatIx(p)].life
	t.setUnlessWin(unless)
	t.g.winMode = winNone // a copy asks nothing: it takes the first permanent
	paused, short := t.payWindowTail(k, p, cost, unless, t.feeSacWalk(k, p, cost, kept, sac))
	return !paused && !short && !t.manaAskWaiting() && t.g.stalled == s.g.stalled && !t.feeKills(p, life)
}

// feeSacWalk is the window's walk for a payment that needs a sacrifice: the other sources, then (sac) the sacrifices, until the pool
// pays. It stops at a choice of permanent (raGenWinTap); the answer comes back through payWindow.
func (s *State) feeSacWalk(k *prep, p uint8, cost *kop.ManaCost, kept slotMask, sac bool) (held [kop.NumManaKinds]uint8) {
	mode := s.g.winMode
	s.g.winMode = winPay // an unless window lists no sacrifice (windowTapXOffer)
	for m := kept; m.any(); m = m.rest() {
		s.perms[m.first()].flags |= pfTapped // hides the source from the walk; it is untapped (feeSacs)
	}
	_, held = s.windowTapWalk(k, p, cost, cost, false, false, false, false, true, false, false, false)
	for m := kept; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped
	}
	if s.g.winMode = mode; s.res.ask == raGenWinTap && mode != winNone {
		return held // another source's pick (a tap-another one); the walk comes back here
	}
	for sac && !s.windowWalkSettled(k, p, cost, false) {
		var order [MaxPerm]Slot
		if s.battlefieldOrder(p, s.feeSacs(k, p), order[:], 0) == 0 {
			break
		}
		sl := order[0]
		var cs [MaxPerm]Slot
		if s.tapXCands(k, p, sl, &cs) > 1 && mode != winNone {
			s.g.winSrc = sl
			s.res.ask, s.res.askP = raGenWinTap, p
			break
		}
		s.tapXDo(k, p, tapXStep{sl: sl, cand: s.feeSacVictim(k, p, sl), cand2: NoSlot, col: s.windowTapXCol(k, p, cost, sl, false, true)})
	}
	return held
}

// feeSacVictim is the permanent a copy sacrifices for the source at sl: the first that is no such source itself, else the first.
func (s *State) feeSacVictim(k *prep, p uint8, sl Slot) Slot {
	var cs [MaxPerm]Slot
	n := s.tapXCands(k, p, sl, &cs)
	for _, c := range cs[:n] {
		if !s.feeSac(k, c) {
			return c
		}
	}
	for _, c := range cs[:n] {
		if c != sl {
			return c
		}
	}
	return cs[0]
}
