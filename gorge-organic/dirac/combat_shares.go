package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A combat damage division with more than maxSplits legal splits, or of more
// than maxListedDmg damage, has no option list. Its controller still divides it
// (CR 510.1c, 510.1d, 702.19b), one recipient at a time in the list's order:
// how much of what is left does this one get? A trampler that has given each
// earlier recipient lethal may leave some of the last one's over, and that
// tramples over. A recipient with one possible share is not asked about. gorge
// asks the same, option for option (engine/rules/combat_shares.go).
//
// Option 0 is the share the kernel's own assignment gives, the others ascend.
// More than maxSplits amounts are asked in two questions: which block of
// maxSplits, then the amount.
//
// It has no fields of its own. While one is pending divRem is one more than the
// recipient asked about, the earlier shares are written where the finished
// division keeps them, and the recipient's own holds shareBlockBit and the
// block's least amount once a block is chosen.
//
// No bot is asked: Config.AutoTrample leaves these divisions to the kernel
// too, except for the seats of Config.OpenDivide, which get an open division
// where its byte shares reach.

const (
	maxListedDmg  = 255
	shareBlockBit = 1 << 15 // damage amounts are at most 1<<15 - 1
)

// sharesAsked reports that creature a's divider is asked share by share when
// its division has no list.
func (s *State) sharesAsked(k *prep, a Slot) bool {
	return s.divO&divOldSole == 0 && (s.divO&divAuto == 0 || s.dividesOpen(k, a))
}

// divideUnlisted poses the division of creature a's pw damage, which has no
// option list. It reports false when the kernel assigns it.
func (s *State) divideUnlisted(k *prep, a Slot, pw int) bool {
	if s.openDivision(k, a, pw) {
		return true
	}
	if !s.sharesAsked(k, a) {
		return false
	}
	s.divA, s.divRem = a, 1
	if _, _, ok := s.shareAsk(k); !ok {
		panic("dirac: an unlisted division with nothing to ask")
	}
	return true
}

// sharing reports that the pending division is asked share by share.
func (s *State) sharing(k *prep) bool {
	if s.ctl != ctlDivide || s.divA == NoSlot || s.divRem == 0 || s.openPending() {
		return false
	}
	pw := s.combatAmount(k, s.divA)
	if pw > maxListedDmg {
		return true
	}
	var to [MaxPerm]Slot
	var needs [MaxPerm]int16
	n, trample := s.shareNeeds(k, &to, &needs)
	if trample {
		return TrampleSplitCount(pw, needs[:n]) > maxSplits
	}
	return splits(pw, n) > maxSplits
}

// shareNeeds lists who divA's damage is divided among, what is lethal to each,
// and whether an excess may trample over.
func (s *State) shareNeeds(k *prep, to *[MaxPerm]Slot, needs *[MaxPerm]int16) (n int, trample bool) {
	if s.perms[s.divA].flags&pfBlocking != 0 {
		n = s.blockedLive(s.divA, to)
	} else {
		n = s.liveBlockers(s.divA, to)
		trample = s.kw(k, s.divA)&kop.KwTrample != 0
	}
	s.lethals(k, s.divA, to[:n], needs[:n], trample && s.divO&divOldSole == 0)
	return n, trample
}

// share reads what divA has given recipient c so far, and setShare writes it. A
// blocker's share to the first attacker it blocks has no place in a finished
// division (it is what the others leave), so it waits in that attacker's own
// divAmt, which only blockers' slots use otherwise.
func (s *State) share(c Slot) int {
	if s.perms[s.divA].flags&pfBlocking == 0 {
		return s.divShare(c, s.divA)
	}
	if s.perms[s.divA].blocking == c {
		return s.combatArm().share(c)
	}
	return int(s.xblkAt(s.divA, c).div)
}

func (s *State) setShare(c Slot, n int) {
	switch {
	case s.perms[s.divA].flags&pfBlocking == 0:
		s.setDivShare(c, s.divA, n)
	case s.perms[s.divA].blocking == c:
		s.combatArm().setShare(c, n)
	default:
		s.xblkAt(s.divA, c).div = uint16(n)
		s.touchSl(s.divA) // ObjHash reads the record
	}
}

// shareRange is one question about a share: the amounts lo to hi, and the
// kernel's own.
type shareRange struct{ lo, hi, rule int }

// shareRangeOf is what recipient i may be given of left damage, when shares
// are the earlier recipients' and needs is what is lethal to each.
func shareRangeOf(left int, shares, needs []int16, i int, trample bool) shareRange {
	r := shareRange{0, left, min(left, int(needs[i]))}
	if i < len(needs)-1 {
		return r
	}
	// The last takes what is left, unless it may trample over.
	r.lo = left
	for j, x := range shares[:i] {
		trample = trample && x >= needs[j]
	}
	if trample {
		r.lo = min(left, int(needs[i]))
	}
	r.rule = r.lo
	return r
}

// options is how many answers the question has.
func (r shareRange) options() int { return (r.hi-r.lo)/r.size() + 1 }

// size is how many amounts an answer stands for.
func (r shareRange) size() int {
	if r.hi-r.lo >= maxSplits {
		return maxSplits
	}
	return 1
}

// option is the amounts answer idx stands for: the kernel's own first, the
// others ascending.
func (r shareRange) option(idx int) (lo, hi int) {
	size := r.size()
	j, first := idx, (r.rule-r.lo)/size
	if idx == 0 {
		j = first
	} else if idx <= first {
		j--
	}
	lo = r.lo + j*size
	return lo, min(lo+size-1, r.hi)
}

// shareAsk is the next question of the pending share-by-share division, about
// recipient i, from divRem on. A recipient with one possible share gets it. ok
// is false when no question is left: the shares are complete.
func (s *State) shareAsk(k *prep) (i int, r shareRange, ok bool) {
	var to [MaxPerm]Slot
	var needs, shares [MaxPerm]int16
	n, trample := s.shareNeeds(k, &to, &needs)
	left := s.combatAmount(k, s.divA)
	for i = range int(s.divRem) - 1 {
		shares[i] = int16(s.share(to[i]))
		left -= int(shares[i])
	}
	for i = int(s.divRem) - 1; i < n; i++ {
		r = shareRangeOf(left, shares[:i], needs[:n], i, trample)
		if x := s.share(to[i]); x&shareBlockBit != 0 {
			r.lo = x &^ shareBlockBit
			r.hi = min(r.hi, r.lo+maxSplits-1)
			if r.rule < r.lo || r.rule > r.hi {
				r.rule = r.lo
			}
		}
		if r.lo != r.hi {
			s.divRem = uint8(i + 1)
			return i, r, true
		}
		s.setShare(to[i], r.lo)
		shares[i] = int16(r.lo)
		left -= r.lo
	}
	return n, r, false
}

// shareOptions poses the pending question.
func (s *State) shareOptions(k *prep, d *Decision) {
	_, r, _ := s.shareAsk(k)
	for i := range r.options() {
		d.add(MakeAction(AkChoose, TCode(s.perms[s.divA].obj), 0, uint8(i)))
	}
}

// applyShare records the answer, and closes the division after the last one.
func (s *State) applyShare(k *prep, a Action) {
	i, r, _ := s.shareAsk(k)
	var to [MaxPerm]Slot
	var needs [MaxPerm]int16
	n, _ := s.shareNeeds(k, &to, &needs)
	lo, hi := r.option(int(a.Mode()))
	if lo != hi {
		s.setShare(to[i], lo|shareBlockBit)
	} else {
		s.setShare(to[i], lo)
		s.divRem = uint8(i + 2)
	}
	if _, _, more := s.shareAsk(k); more {
		return
	}
	if s.perms[s.divA].flags&pfBlocking != 0 {
		for _, c := range to[:n] {
			if s.perms[s.divA].blocking == c {
				s.setShare(c, 0) // the others' shares say it now
			}
		}
	}
	s.combatArm().divDone.set(s.divA)
	s.divA, s.divRem = NoSlot, 0
}

// DivisionShare is a pending question about one share of a combat damage
// division with no option list: what recipient To, the I-th of N (from 1), gets
// of the Left damage.
type DivisionShare struct {
	To         Obj
	I, N, Left int
	r          shareRange
}

// Amounts is what option mode gives: from lo to hi, which are equal unless the
// option is a block of amounts.
func (q DivisionShare) Amounts(mode int) (lo, hi int) { return q.r.option(mode) }

// FeatDivisionShare reads the pending question about one share, if that is what
// the pending damage division is.
func (s *State) FeatDivisionShare() (q DivisionShare, ok bool) {
	k := s.k()
	if !s.sharing(k) {
		return q, false
	}
	var to [MaxPerm]Slot
	var needs [MaxPerm]int16
	n, _ := s.shareNeeds(k, &to, &needs)
	i, r, _ := s.shareAsk(k)
	left := s.combatAmount(k, s.divA)
	for _, c := range to[:i] {
		left -= s.share(c)
	}
	return DivisionShare{To: s.perms[to[i]].obj, I: i + 1, N: n, Left: left, r: r}, true
}
