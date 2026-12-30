package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// DebugEntrantZoneOff leaves an entering permanent out of the counts of the
// zone it enters from. Never set outside its test.
var DebugEntrantZoneOff bool

// coldEntryFrom is the zone the permanent of genState.entrySelf is leaving, for a
// table that counts a zone's cards as a permanent enters.
var coldEntryFrom = newCold[kop.Zone]("entryFrom", func(g *genPrep) int {
	if g.uses.has(useEntrantZone) {
		return 1
	}
	return 0
})

// useEntrantZone: the table has an enters program and counts the cards of a
// zone (the counts that read entrantsIn).
var useEntrantZone = newGenUse(countsEntrantZone)

func countsEntrantZone(t *kop.Table) bool {
	counts := false
	for i := range t.Exprs {
		switch t.Exprs[i].Kind {
		case kop.ExCountGraveyard, kop.ExCountExile, kop.ExGraveAgg, kop.ExCountHand:
			counts = true
		case kop.ExHandSizeOf:
			counts = counts || t.Exprs[i].N == 1 // the cards, not the raw zone length
		}
	}
	return counts && cardsWith(t, func(c *kop.CardDef) bool {
		for i := range c.Abilities {
			if a := &c.Abilities[i]; a.Kind == kop.AbReplacement && a.Repl.Kind == kop.ReplEntersProgram {
				return true
			}
		}
		return false
	})
}

// setEntryFrom records the zone the entrant is leaving and returns the zone
// recorded before it (an entry inside another's program).
func (s *State) setEntryFrom(z kop.Zone) (was kop.Zone) {
	if r := coldEntryFrom.of(s); r != nil {
		was, r[0] = r[0], z
	}
	return was
}

// entrantsIn is, while a permanent's entry counters are being placed, the
// permanents of this event that have already left z: that one and those that
// entered beside it. A count of z is made before any of them moved (CR 614.12:
// Golgari Grave-Troll returned from the graveyard counts itself and the
// creature cards returned with it, Ulamog, the Defiler returned from exile
// counts itself). Those still to move are in z and counted there. gorge
// ReplacementInputs.EntryFrom.
func (s *State) entrantsIn(z kop.Zone) (in slotMask) {
	if s.g.entrySelf == 0 || DebugEntrantZoneOff {
		return in
	}
	self := Slot(s.g.entrySelf - 1)
	if r := coldEntryFrom.of(s); r == nil {
		return in
	} else if r[0] == z {
		in.set(self)
	}
	if s.g.entFloor == 0 {
		return in
	}
	// every slot, not occ: hideEntryBatch may have taken the peers off it
	for sl := Slot(0); sl < MaxPerm; sl++ {
		p := &s.perms[sl]
		if sl == self || p.ts < s.g.entFloor {
			continue
		}
		if o := p.obj; s.objs[o].zone == kop.ZoneBattlefield && s.objs[o].slot == sl && s.enteredFrom(o, z) {
			in.set(sl)
		}
	}
	return in
}

// entrantCounts reports whether the entrant o, a card, matches x's filter as the
// card it was in z, the zone it left (a zone filter names that zone). A token
// was never a card in another zone.
func (s *State) entrantCounts(k *prep, x *kop.Expr, o Obj, z kop.Zone, ctx evalCtx) bool {
	ob := &s.objs[o]
	if ob.of&ofToken != 0 {
		return false
	}
	now := ob.zone
	ob.zone = z
	ok := s.matchCardGenAt(k, x.F, ob.card, ob.owner(), ctx.ctrl, o, &ctx)
	ob.zone = now
	return ok
}

// entrantCardsOf counts the cards player p owns among entrantsIn(z).
func (s *State) entrantCardsOf(p uint8, z kop.Zone) (n int) {
	for m := s.entrantsIn(z); m.any(); m = m.rest() {
		if o := s.perms[m.first()].obj; s.objs[o].of&ofToken == 0 && s.objs[o].owner() == p {
			n++
		}
	}
	return n
}

// exileGreatestMV is ExCountExile with N ExileCountGreatestMV: the greatest
// mana value among the exiled cards matching F, 0 for none (gorge
// zoneCountFold's GreatestCardManaCost over the exile zones). A card exiled
// face down has no characteristics, so no mana value (CR 406.3).
//
//go:noinline
func (s *State) exileGreatestMV(k *prep, x *kop.Expr, ctx evalCtx) int {
	best := 0
	for pp := uint8(0); pp < s.nSeats(); pp++ {
		if s.out(pp) {
			continue
		}
		pl := &s.pl[pp]
		for j := 0; j < int(pl.exileN); j++ {
			o := pl.exile[j]
			c := s.objs[o].card
			if s.objs[o].of&ofToken != 0 || !s.matchCardGenAt(k, x.F, c, pp, ctx.ctrl, o, &ctx) {
				continue
			}
			best = max(best, s.cardMV(k, c, o, s.exileHidden(k, o)))
		}
	}
	for m := s.entrantsIn(kop.ZoneExile); m.any(); m = m.rest() {
		if o := s.perms[m.first()].obj; s.entrantCounts(k, x, o, kop.ZoneExile, ctx) {
			best = max(best, s.cardMV(k, s.objs[o].card, o, false))
		}
	}
	return best
}
