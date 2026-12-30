package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// The filtered scoped prevention (kop.PrevScopeFiltered; Heavy Fog's attacking
// creatures, Pack Leader's Dogs): the record holds only the bit, because the
// filters are static card data. The Ext PreventDamageScope instruction that
// made it is found again from the card whose program ran (coldPrevCard), and
// carries the damage source's filter in F, the recipient permanents' in B.N
// and the player-recipient bits in C. kgen refuses a card with two filtered
// instructions that differ, so the first one found is the one.

// StallPrevScopeCopy is a token-rider shield whose record cannot name the card
// its program came from (repl_prevnext.go): no table reaches it.
const StallPrevScopeCopy = 104

func init() { stallNames[StallPrevScopeCopy] = "prevscopecopy" }

// coldPrevCard is the card whose program made prevCol record i. It is not the
// record's object's own card when a copy made the record (Shifting Woodland as
// Pack Leader), and the object may be itself again before the turn ends, so the
// record keeps the id (CR 611.2a: the effect outlives the copy).
var coldPrevCard = newCold[CardID]("prevcard", func(g *genPrep) int {
	if g.anyRepl&rbPrevCol == 0 {
		return 0
	}
	return prevColN
})

// DebugPrevCardOwn (the lockstep mutation): a record's instruction is looked
// up in its object's own card.
var DebugPrevCardOwn bool

// prevCardNote records the resolving program's card for record i.
func (s *State) prevCardNote(i int) {
	if c := coldPrevCard.of(s); i < len(c) {
		c[i] = s.res.e.card
	}
}

// prevCardOf is the card whose program made record i.
func (s *State) prevCardOf(i int) CardID {
	if c := coldPrevCard.of(s); i < len(c) && !DebugPrevCardOwn {
		return c[i]
	}
	return s.objs[s.g.prevCol[i].obj].card
}

// scopeInstr is the filtered Ext PreventDamageScope in record r's source card.
func (s *State) scopeInstr(k *prep, r *prevRec) *kop.Instr {
	at := -1
	for i := range s.g.prevCol {
		if r == &s.g.prevCol[i] {
			at = i
		}
	}
	if at < 0 || r.obj == NoObj || int(r.obj) >= MaxObj {
		return nil
	}
	ab := k.t.Cards[s.prevCardOf(at)].Abilities
	for i := range ab {
		for j := range ab[i].Prog {
			if in := &ab[i].Prog[j]; in.Ext() == kop.ExtPreventDamageScope && in.C&kop.PrevScopeFiltered != 0 {
				return in
			}
		}
	}
	return nil
}

// prevScopeFiltered is prevScopeHit past its combat, colour and creature-source
// reads for a filtered record: the damage source (the permanent at srcSl, else
// the card srcCard as a spell or a departed source) against the instruction's
// source filter, then the recipient.
func (s *State) prevScopeFiltered(k *prep, r *prevRec, srcSl Slot, srcCard CardID, t prevTgt) bool {
	in := s.scopeInstr(k, r)
	if in == nil {
		return false
	}
	ctl := uint8(r.ctl) // code-ok: a scoped record's ctl is a seat
	if f := in.F; f != 0 {
		if srcSl != NoSlot {
			if !s.matchPerm(k, f, srcSl, ctl, NoSlot) {
				return false
			}
		} else if !s.matchCardGen(k, f, srcCard, ctl, ctl, NoObj) {
			// a departed or spell source has no live controller here: owner and
			// controller are the Effect's, so an OppCtrl source filter reads that
			// side, not gorge's last-known information (not lockstep-tested)
			return false
		}
	}
	c := int(in.C)
	if c&kop.PrevScopeAll != 0 {
		return true
	}
	if t.dst == NoSlot {
		return c&kop.PrevScopeAnyPlayer != 0 ||
			c&kop.PrevScopePlayer != 0 && t.rcp == ctl ||
			c&kop.PrevScopeOppPlayer != 0 && t.rcp != ctl
	}
	if c&kop.PrevScopeCreatures != 0 && t.rcp == ctl && s.isCreature(k, t.dst) {
		return true
	}
	return in.B.N != 0 && s.matchPerm(k, kop.FilterID(in.B.N), t.dst, ctl, NoSlot)
}
