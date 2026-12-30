package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A Play whose PlayCost$ is Discard<1/Card> (The Infamous Cruelclaw: "you may
// cast that card by discarding a card rather than paying its mana cost").
// gorge's beginPlay declines a YES with no card to discard (turn_gen.go's
// drain), and otherwise begins the ordinary cast with the discard in place of
// the mana cost, the spell's own additional costs beside it (CR 118.9,
// 601.2f/h). The kernel begins the pick as a free cast (mana cost replaced by
// nothing, the same rides) that owes the discard as a pick cost.

// DebugPlayDiscardFree is the mutation switch: the discard is not owed.
var DebugPlayDiscardFree bool

// playDiscards[n] is the pick cost of discarding n+1 cards: the Play's own
// and n the spell asks for itself (Thrill of Possibility).
var playDiscards = [4]kop.Cost{
	{Flags: kop.CostDiscard, N: 1}, {Flags: kop.CostDiscard, N: 2},
	{Flags: kop.CostDiscard, N: 3}, {Flags: kop.CostDiscard, N: 4},
}

// playDiscardOwed: e is the free cast of a Play that discards a card in place of
// the mana cost, so none of its printed pips is announced or paid (CR 118.9).
func (s *State) playDiscardOwed(e *stackEntry) bool {
	return e.flags&sfFree != 0 && s.g.freeP&freeDiscard != 0
}

// playDiscardPick is the pick cost of the free cast e while it owes a Play's
// discard, or nil while the spell's own sacrifice or tap is still to be picked
// (gorge's costObjectAsks order puts both before the discards).
//
//go:noinline
func (s *State) playDiscardPick(k *prep, e *stackEntry) *kop.Cost {
	if DebugPlayDiscardFree {
		return nil
	}
	own := spellAddCost(k, e.card)
	if cd := &k.t.Cards[e.card]; cd.HasAltAdd && s.bld().altAdd == 1 {
		own = &cd.AltAddCost // the either-or part chosen (Feed the Cycle's forage or {B})
	} else if cd.HasAltAdd && s.bld().altAdd == buildAltAdd2 {
		own = &cd.AltAddCost2
	}
	bare := kop.Cost{Mana: own.Mana, Flags: own.Flags, N: own.N, Filter: own.Filter} // (the mana is buildCost's)
	switch {
	case own.Flags == kop.CostForage:
		// gorge's costObjectAsks: how to forage, a sacrifice, the discard, and
		// only then the three graveyard cards (exAsk)
		if s.bld().donePicks&pkForage == 0 || s.bld().donePicks&pkDiscard != 0 {
			return nil
		}
		return &playDiscards[0]
	case *own != bare:
	case own.Flags == 0:
		return &playDiscards[0]
	case own.Flags == kop.CostDiscard && own.Filter == 0 && int(own.N) < len(playDiscards):
		return &playDiscards[own.N]
	case (own.Flags == kop.CostSac || own.Flags == kop.CostTapX) && own.N != 0:
		if pickKind(own.Flags)&^s.bld().donePicks != 0 {
			return nil
		}
		return &playDiscards[0]
	}
	s.capFull(StallMayRaise) // the two would share the build's one pick cost
	return nil
}

// altAddPartCost is the either-or part (altAddPayable's index, or its build value).
func altAddPartCost(k *prep, c CardID, part uint8) *kop.Cost {
	switch part {
	case 1:
		return &k.t.Cards[c].AltAddCost
	case 2, buildAltAdd2:
		return &k.t.Cards[c].AltAddCost2
	}
	return spellAddCost(k, c)
}

// playDiscardBeside reports whether the caster's hand holds the discards of the
// either-or part and the Play's own: gorge prices the two together
// (altAddPartPayable, CR 601.2b).
//
//go:noinline
func (s *State) playDiscardBeside(k *prep, e *stackEntry, part uint8) bool {
	c := altAddPartCost(k, e.card, part)
	return DebugPlayDiscardFree || c.Flags&kop.CostDiscard == 0 || int(s.pl[e.ctrl].handN) > int(c.N)
}

// playDiscardFirst reports whether the unpayable either-or part falls short only
// after the Play's discard is asked for: in a second discard, in the graveyard
// cards to exile, the life or the mana, never in a sacrifice (gorge's
// costObjectAsks order, life and mana checked last). The cast then goes on to
// that ask, and its payment reverses it with nothing paid (CR 733.1), unless a
// source the census can't price is still there to pay the mana.
//
//go:noinline
func (s *State) playDiscardFirst(k *prep, e *stackEntry, part uint8) bool {
	pick := s.altAddPickPayable(k, part)
	if s.playDiscardBeside(k, e, part) && !pick {
		if f := altAddPartCost(k, e.card, part).Flags; f != kop.CostExileGrave && f != kop.CostPayLife {
			return false
		}
	}
	if !pick || !s.windowUnpricedOpen(k, e) {
		s.bld().pipShort = true
	}
	return true
}
