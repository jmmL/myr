package dirac

import "math/bits"

// slotLast is the valid-bit mask of a slot set's high word.
const slotLast = ^uint64(0) >> ((64 - MaxPerm%64) % 64)

// slotMask is a set of battlefield slots: slots 0..63 in lo, 64..127 in mid,
// 128..191 in hi, 192.. in top. Every battlefield slot set (occupancy, controller, trigger
// subscribers, the per-turn slot marks, local scratch sets) is one, so
// MaxPerm alone sets the battlefield's size.
//
// It is a four-field struct, not a [4]uint64: Go keeps no array of more
// than one element in registers, so the array form lived on the stack and
// the wide-board build measured about twice as slow per transition. SSA
// decomposes a struct of up to four fields into registers, so mask loops
// stay in registers and rest() no longer round-trips through memory. MaxPerm
// is bounded to 193..256 by the assertion below (three words held 129..192
// before 2026-12-28, two 65..128 before 2026-11-19). A fifth field would leave
// the registers: eight words cost 6% of MH3 self-play time (measured 2026-12-28).
type slotMask struct{ lo, mid, hi, top uint64 }

// The struct form is exactly four words, so 192 < MaxPerm <= 256. Indexing
// a [64]struct{} by MaxPerm-193 is a compile-time range assertion: a MaxPerm
// outside 193..256 is an out-of-bounds (or negative) constant index and
// fails the build rather than silently truncating slots. slotLast masks the
// top word to the MaxPerm%64 valid bits.
var _ = [64]struct{}{}[MaxPerm-193]

// Out-of-range slots (NoSlot) behave as the bare uint64 shift did: has is
// false, set / clr / slotBit touch nothing (Go shifts past the width give 0;
// the checks below reject slot MaxPerm and above).

// slotBit is the set holding only slot sl.
func slotBit(sl Slot) slotMask {
	switch {
	case sl < 64:
		return slotMask{lo: 1 << sl} // low word first: the normal board never fills it
	case sl < 128:
		return slotMask{mid: 1 << (sl & 63)}
	case sl < 192:
		return slotMask{hi: 1 << (sl & 63)}
	case sl < MaxPerm:
		return slotMask{top: 1 << (sl & 63)}
	}
	return slotMask{}
}

// has reports whether sl is in m.
func (m slotMask) has(sl Slot) bool {
	switch {
	case sl < 64:
		return m.lo&(1<<sl) != 0
	case sl < 128:
		return m.mid&(1<<(sl&63)) != 0
	}
	if sl < 192 {
		return m.hi&(1<<(sl&63)) != 0
	}
	return sl < MaxPerm && m.top&(1<<(sl&63)) != 0
}

// set adds sl to m.
func (m *slotMask) set(sl Slot) {
	switch {
	case sl < 64:
		m.lo |= 1 << sl
	case sl < 128:
		m.mid |= 1 << (sl & 63)
	case sl < 192:
		m.hi |= 1 << (sl & 63)
	case sl < MaxPerm:
		m.top |= 1 << (sl & 63)
	}
}

// clr removes sl from m.
func (m *slotMask) clr(sl Slot) {
	switch {
	case sl < 64:
		m.lo &^= 1 << sl
	case sl < 128:
		m.mid &^= 1 << (sl & 63)
	case sl < 192:
		m.hi &^= 1 << (sl & 63)
	case sl < MaxPerm:
		m.top &^= 1 << (sl & 63)
	}
}

// with is m ∪ {sl}; without is m \ {sl}. These value forms are for
// locals and parameters: calling set / clr (pointer receivers) on a local
// takes its address and keeps it in memory instead of a register. set / clr
// are for masks already in memory (State fields).
func (m slotMask) with(sl Slot) slotMask {
	switch {
	case sl < 64:
		m.lo |= 1 << sl
	case sl < 128:
		m.mid |= 1 << (sl & 63)
	case sl < 192:
		m.hi |= 1 << (sl & 63)
	case sl < MaxPerm:
		m.top |= 1 << (sl & 63)
	}
	return m
}

func (m slotMask) without(sl Slot) slotMask {
	switch {
	case sl < 64:
		m.lo &^= 1 << sl
	case sl < 128:
		m.mid &^= 1 << (sl & 63)
	case sl < 192:
		m.hi &^= 1 << (sl & 63)
	case sl < MaxPerm:
		m.top &^= 1 << (sl & 63)
	}
	return m
}

// or is m ∪ o.
func (m slotMask) or(o slotMask) slotMask {
	return slotMask{m.lo | o.lo, m.mid | o.mid, m.hi | o.hi, m.top | o.top}
}

// and is m ∩ o.
func (m slotMask) and(o slotMask) slotMask {
	return slotMask{m.lo & o.lo, m.mid & o.mid, m.hi & o.hi, m.top & o.top}
}

// andNot is m \ o.
func (m slotMask) andNot(o slotMask) slotMask {
	return slotMask{m.lo &^ o.lo, m.mid &^ o.mid, m.hi &^ o.hi, m.top &^ o.top}
}

// not is the set of the MaxPerm slots not in m.
func (m slotMask) not() slotMask {
	return slotMask{^m.lo, ^m.mid, ^m.hi, ^m.top & slotLast}
}

// any reports whether m is non-empty.
func (m slotMask) any() bool {
	return m.lo|m.mid|m.hi|m.top != 0
}

// count is |m|.
func (m slotMask) count() int {
	return bits.OnesCount64(m.lo) + bits.OnesCount64(m.mid) + bits.OnesCount64(m.hi) + bits.OnesCount64(m.top)
}

// many reports whether m holds two or more slots.
func (m slotMask) many() bool {
	return m.count() >= 2
}

// full reports whether every one of the MaxPerm slots is in m.
func (m slotMask) full() bool {
	return m.lo == ^uint64(0) && m.mid == ^uint64(0) && m.hi == ^uint64(0) && m.top == slotLast
}

// first is m's lowest slot; m must be non-empty.
func (m slotMask) first() Slot {
	switch {
	case m.lo != 0:
		return Slot(bits.TrailingZeros64(m.lo))
	case m.mid != 0:
		return Slot(64 + bits.TrailingZeros64(m.mid))
	case m.hi != 0:
		return Slot(128 + bits.TrailingZeros64(m.hi))
	case m.top != 0:
		return Slot(192 + bits.TrailingZeros64(m.top))
	}
	return NoSlot
}

// rest is m without its lowest slot (m itself when empty). With first it is
// the iteration idiom, ascending slot order:
//
//	for m := x; m.any(); m = m.rest() {
//		sl := m.first()
//		...
//	}
func (m slotMask) rest() slotMask {
	switch {
	case m.lo != 0:
		m.lo &= m.lo - 1
	case m.mid != 0:
		m.mid &= m.mid - 1
	case m.hi != 0:
		m.hi &= m.hi - 1
	default:
		m.top &= m.top - 1
	}
	return m
}
