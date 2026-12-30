package dirac

import (
	"fmt"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// A combat damage division with more than maxSplits legal splits has no option
// list. Without Config.AutoTrample or OldTrample its controller is asked share by
// share (combat_shares.go); with one the kernel assigns it itself, except that
// Config.OpenDivide poses it to the seats it names, as an open division: one option, the
// kernel's own assignment, and any other legal split through SetDivision.
// Only a served game's human seats have it. A position copied for a search
// clears it (ClearOpenDivide), and an open division already posed then has
// its single option taken in place, so imagined games are what they were.

// maxSplits is the most splits a division is posed with an option for each.
const maxSplits = 128

const (
	divOpen uint8 = 1 << 7 // in State.divO: the pending division is an open one
	// divPlanFees shares the byte: Config.PlanFees (mana_feeplan.go)
	divPlanFees uint8 = 1 << 5
	divAuto     uint8 = 1 << 4 // in State.divO: only the seats with open divisions divide trample damage (Config.AutoTrample)
	divOldSole  uint8 = 1 << 6 // in State.divO: a sole blocker's trampler is not asked (Config.OldTrample)
	divideSet   uint8 = 1      // the answer's mode when SetDivision has written the shares
)

// ClearOpenDivide returns every seat to the kernel's own assignment of a
// division with too many splits to list.
func (s *State) ClearOpenDivide() { s.divO &= divOpen | divAuto | divPlanFees | divOldSole }

// SetAutoTrample makes the kernel assign trample damage for every seat without
// open divisions (Config.AutoTrample).
func (s *State) SetAutoTrample() { s.divO |= divAuto }

// openPending reports that the pending division is an open one.
func (s *State) openPending() bool { return s.divO&divOpen != 0 }

// openDivision poses the division of creature a's pw damage, which has too many
// splits to list, when the seat that divides it takes open ones.
func (s *State) openDivision(k *prep, a Slot, pw int) bool {
	if s.divO&^divPlanFees == 0 || pw > 255 {
		return false
	}
	if !s.dividesOpen(k, a) {
		return false
	}
	s.divA = a
	s.divO |= divOpen
	s.divRem = uint8(pw)
	return true
}

// dividesOpen reports that the seat that divides creature a's damage takes open
// divisions.
func (s *State) dividesOpen(k *prep, a Slot) bool {
	was := s.divA
	s.divA = a
	var d Decision
	d.Player = s.active
	if s.perms[a].flags&pfBlocking != 0 {
		d.Player = s.perms[a].ctrl
	}
	s.bandDivider(k, &d)
	s.divA = was
	return s.divO>>d.Player&1 != 0
}

// divisionOf lists who the pending division's damage goes to, in option order,
// with what is lethal to each, and whether an excess may trample over.
func (s *State) divisionOf(k *prep, to *[MaxPerm]Slot, lethal *[MaxPerm]uint8) (n int, trample bool) {
	if s.perms[s.divA].flags&pfBlocking != 0 {
		n = s.blockedLive(s.divA, to)
	} else {
		n = s.liveBlockers(s.divA, to)
		trample = s.kw(k, s.divA)&kop.KwTrample != 0
	}
	s.blockerLethals(k, s.divA, to[:n], lethal[:n])
	return n, trample
}

// autoShares is the assignment combatDamage makes unasked: lethal to each in
// order, and what is left tramples over or goes to the last.
func autoShares[T uint8 | int16](pw int, lethal []T, trample bool, out []T) {
	for i, l := range lethal {
		give := min(int(l), pw)
		if i == len(lethal)-1 && !trample {
			give = pw
		}
		out[i] = T(give)
		pw -= give
	}
}

// SetDivision writes the shares of the pending open division, in FeatDivision's
// order, and returns the action that answers it with them. What they leave
// tramples over, which is legal only past lethal to every recipient (CR 702.19b).
func (s *State) SetDivision(shares []int) (Action, error) {
	if s.ctl != ctlDivide || s.divA == NoSlot || !s.openPending() {
		return 0, fmt.Errorf("no open damage division is pending")
	}
	var to [MaxPerm]Slot
	var lethal [MaxPerm]uint8
	n, trample := s.divisionOf(s.k(), &to, &lethal)
	if len(shares) != n {
		return 0, fmt.Errorf("%d damage shares for %d creatures", len(shares), n)
	}
	left, each := int(s.divRem), true
	for i, x := range shares {
		if x < 0 || x > left {
			return 0, fmt.Errorf("damage shares do not divide %d", s.divRem)
		}
		left -= x
		each = each && x >= int(lethal[i])
	}
	if left > 0 && !(trample && each) {
		return 0, fmt.Errorf("%d damage is not assigned", left)
	}
	var amt [MaxPerm]uint8
	for i, x := range shares {
		amt[i] = uint8(x)
	}
	s.writeShares(to[:n], amt[:n])
	return MakeAction(AkChoose, TCode(s.perms[s.divA].obj), 0, divideSet), nil
}

// writeShares records what divA deals each of its recipients.
func (s *State) writeShares(to []Slot, amt []uint8) {
	if s.perms[s.divA].flags&pfBlocking == 0 {
		for i, b := range to {
			s.setDivShare(b, s.divA, int(amt[i]))
		}
		return
	}
	for i, at := range to {
		if r := s.xblkAt(s.divA, at); r != nil && s.perms[s.divA].blocking != at {
			r.div = uint16(amt[i]) // the first attacker's share is what these leave (blockerMultiDamage)
		}
	}
	s.touchSl(s.divA) // ObjHash reads the records
}

// applyOpenDivide closes the pending open division: with the kernel's own
// assignment, or with the shares SetDivision wrote.
func (s *State) applyOpenDivide(k *prep, a Action) {
	if a.Mode() != divideSet {
		var to [MaxPerm]Slot
		var lethal, amt [MaxPerm]uint8
		n, trample := s.divisionOf(k, &to, &lethal)
		autoShares(int(s.divRem), lethal[:n], trample, amt[:n])
		s.writeShares(to[:n], amt[:n])
	}
	s.combatArm().divDone.set(s.divA)
	s.divA, s.divRem = NoSlot, 0 // as if never posed: a search's copy then hashes the same
	s.divO &^= divOpen
}
