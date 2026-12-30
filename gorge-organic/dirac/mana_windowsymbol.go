package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// windowSymbolled is the colours of sl's "Choose a mana ability" ask that
// carry a mana symbol, and whether the view mixes them with ability options
// that carry none. A printed "Produced$ Combo" ability is flattened into one
// option per colour, each with its symbol; a granted basic land type's
// intrinsic ability (Urborg's {B} on a Value Town) is a plain labelled option
// with no symbol (rules/mana_activation.go activateManaFor). gorge's answer
// (payexec.WindowAnswer) takes the option whose symbol an owed colour matches,
// else the symbol-less one whose colour is owed, else the lowest symbolled
// colour. ok is false for a view whose options are
// all symbol-less (a dual land's intrinsic abilities, a Verge): its answer is
// the first option listed, the owed ability first (owedAbilitiesFirst).
func (s *State) windowSymbolled(k *prep, sl Slot, pc *pcard) (mask uint8, ok bool) {
	if k.gen == nil || pc.blgFirst == 0 || pc.manaAb < 0 {
		return 0, false
	}
	ab := manaAbView(&k.t.Cards[s.cardAt(sl)], pc)
	if ab == nil || ab.AFlags&kop.AfManaChoice == 0 || ab.ManaColors == kop.ColAny {
		return 0, false
	}
	mask = uint8(ab.ManaColors) & 0x1f
	return mask, mask != 0 && uint8(pc.manaCol)&0x1f&^mask != 0
}

// windowAbilityAskCol is the colour a window source answers when its ability
// ask lists what the cost owes first and no announced pip rides the ask: the
// first owed colour of the options gorge's answer reads (windowSymbolled).
func (s *State) windowAbilityAskCol(k *prep, p uint8, cost, useful *kop.ManaCost, sl Slot, pc *pcard) int {
	if mask, ok := s.windowSymbolled(k, sl, pc); ok {
		owed := s.windowDemand(k, p, cost) & 0x1f
		if m := owed & uint8(pc.manaCol) &^ mask; m != 0 && owed&mask == 0 {
			return bits.TrailingZeros8(m) // no symbolled option pays an owed pip and a symbol-less one does (CR 601.2g)
		}
		u := *useful
		for c := range u.Pips {
			if c >= 5 || mask&(1<<c) == 0 {
				u.Pips[c] = 0 // a pip only a symbol-less option makes is not matched
			}
		}
		useful = &u
	}
	if c, ok := s.windowComboFlatCol(k, p, cost, useful, sl, pc); ok {
		return c
	}
	return s.windowCol(k, p, useful, sl, pc, false, false)
}

// windowComboFlatCol is the colour a multi-ability source answers when one of
// its own abilities is a printed multi-colour Combo (flattened into one
// symbolled option per colour) beside abilities with no symbol (Gleaming
// Bastion's {C}) while generic mana is still owed: the first listed colour a
// pip of cost still owes, which comes before generic mana (CR 601.2g), else the
// lowest symbolled colour (payexec.WindowAnswer). ok is false for a source with
// no such Combo, or with the generic covered, whose answer stays the owed-first
// one.
func (s *State) windowComboFlatCol(k *prep, p uint8, cost, useful *kop.ManaCost, sl Slot, pc *pcard) (int, bool) {
	cd := s.cardAt(sl)
	if pc.blgFirst != 0 || !pc.manaMulti {
		return 0, false // a granted basic land type's symbol-less options (windowSymbolled)
	}
	if _, decided := s.windowUseful(k, p, useful); decided {
		return 0, false // the generic is covered: gorge's harness answers the pip the cost still owes
	}
	owed := s.windowDemand(k, p, cost)
	own := s.windowOwnMask(k, sl)
	col := -1
	var flat uint8
	for i := range k.t.Cards[cd].Abilities {
		a := &k.t.Cards[cd].Abilities[i]
		if a.Kind == kop.AbMana && a.AFlags&kop.AfManaChoice != 0 && a.ManaColors != kop.ColAny {
			if m := uint8(a.ManaColors) & 0x1f; m&(m-1) != 0 {
				flat |= m
				if c := askOwedColour(a, m, own&owed); col < 0 && c >= 0 {
					col = c
				}
			}
		}
	}
	flat &= own
	if flat == 0 {
		return 0, false
	}
	if col < 0 {
		col = bits.TrailingZeros8(flat)
	}
	return col, true
}
