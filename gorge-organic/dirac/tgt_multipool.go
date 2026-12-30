package dirac

import "unsafe"

// The multi-object target pool (xTargets; stackEntry.xi is an index into it
// plus one). Two or three entries alive at once is already rare, so the first
// xtInline sit in genState and the rest in coldArrays.xtSpill, a slice allocated
// the first time a State needs it. Its length is the most this game has
// needed; CopyFrom copies that much and no more.

// xtAt is pool entry i (1-based, as stackEntry.xi).
func (s *State) xtAt(i uint8) *xTargets {
	if i <= xtInline {
		return &s.g.xtp[i-1]
	}
	return &s.cold.xtSpill[i-1-xtInline]
}

// xtGrow makes pool entry i exist.
func (s *State) xtGrow(i uint8) {
	if n := int(i) - xtInline; n > len(s.cold.xtSpill) {
		s.xtSpillLen(n)
	}
}

// xtSpillLen gives the spill n entries, keeping the ones it has. The first
// allocation holds the whole pool, so an entry's address never changes while
// the State plays on.
func (s *State) xtSpillLen(n int) {
	if n > cap(s.cold.xtSpill) {
		s.cold.xtSpill = make([]xTargets, n, maxXTPool-xtInline)
		return
	}
	s.cold.xtSpill = s.cold.xtSpill[:n]
}

// xtSpillFrom copies src's spill.
//
//go:noinline
func (s *State) xtSpillFrom(src *State) {
	s.xtSpillLen(len(src.cold.xtSpill))
	copy(s.cold.xtSpill, src.cold.xtSpill)
}

func xtBytes(x []xTargets) []byte {
	return unsafe.Slice((*byte)(unsafe.Pointer(unsafe.SliceData(x))), len(x)*int(unsafe.Sizeof(xTargets{})))
}
