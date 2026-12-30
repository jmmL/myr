package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// dropNeutralFilts takes out of p's filters m those that never make a payment possible: Arena of Glory's "{R}, {T}, Exert this
// land: Add {R}{R}" beside its own "{T}: Add {R}". Both leave the player with one {R} more than before, so whatever the first
// pays the second does too, without the next untap step the exert costs. Left in, each of them doubles the prefix search, which
// then runs out of nodes before it finds the play, or pays by exerting for nothing.
//
// Not with restricted mana about: the fee can turn mana that only some plays may spend into {R}{R} that all may (CR 106.6).
// Only on the bots' settings; the comparison with gorge searches as gorge does. The haste the exert is for has an offer of
// its own (mana_hasteoffer.go).
func (s *State) dropNeutralFilts(k *prep, p uint8, m slotMask) slotMask {
	if !m.any() || !s.planFees() || DebugKeepNeutralFilts {
		return m
	}
	asked := false
	for b := m; b.any(); b = b.rest() {
		sl := b.first()
		if !s.filtNeutral(k, sl) {
			continue
		}
		if !asked && s.restrPaysFilt(k, p, sl) {
			return m
		}
		asked = true
		m = m.without(sl)
	}
	return m
}

// restrPaysFilt: p has restricted mana, or a source of it, that may pay for the filter at sl.
func (s *State) restrPaysFilt(k *prep, p uint8, sl Slot) bool {
	if s.rbAny(p) || s.scriptRestr(k, p).any() || s.scriptAnyR(k, p).any() {
		return true
	}
	if !k.restrSrc {
		return false
	}
	d := payDesc{class: pdAct, card: s.cardAt(sl), src: sl}
	for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
		if a := s.ownRestrAb(k, m.first()); a != nil && s.restrSrcAdmits(k, p, m.first(), a, &d) {
			return true // beside a usable ability of its own (Secluded Courtyard, whose restricted mana no land's ability may take)
		}
	}
	return false
}

// filtNeutral: sl's filter makes two of the colour it is paid with, and sl can make one of it for nothing instead.
func (s *State) filtNeutral(k *prep, sl Slot) bool {
	if s.filtCount(k, sl) != 1 {
		return false
	}
	a := s.filtAb(k, sl)
	col, ok := kop.PipDoubleManaAb(a)
	if !ok || a.ManaN != 2 || uint8(a.ManaColors) != 1<<uint(col) || !s.canTapForMana(k, sl) {
		return false
	}
	pc := s.manaPCGen(k, sl)
	return pc.manaN == 1 && pc.painCol == 0 && !pc.manaSac && s.srcMaskAt(pc, sl)>>uint(col)&1 != 0
}

// DebugKeepNeutralFilts is the mutation switch: such a filter stays in the search.
var DebugKeepNeutralFilts bool
