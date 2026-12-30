package dirac

import (
	"encoding/binary"
	"errors"
	"unsafe"
)

// A State as bytes, for another copy of this same program playing on an equal table (the web app's second engine). The
// bytes are memory as it lies: they mean nothing to another build, so they are never stored.

const rawHeader = 24 // core bytes, slots in use, cold words, spilled multi-target entries, spilled LKI records, places used of stack and of pend

func coreBytes(s *State) []byte {
	return unsafe.Slice((*byte)(unsafe.Pointer(&s.stateCore)), unsafe.Sizeof(s.stateCore))
}

func permBytes(p []perm) []byte {
	return unsafe.Slice((*byte)(unsafe.Pointer(unsafe.SliceData(p))), len(p)*int(unsafe.Sizeof(perm{})))
}

func wordBytes(w []uint64) []byte {
	return unsafe.Slice((*byte)(unsafe.Pointer(unsafe.SliceData(w))), len(w)*8)
}

// AppendRaw appends what CopyFrom would copy of s to b.
func (s *State) AppendRaw(b []byte) []byte {
	b = binary.LittleEndian.AppendUint32(b, uint32(unsafe.Sizeof(s.stateCore)))
	b = binary.LittleEndian.AppendUint32(b, uint32(s.permHi))
	b = binary.LittleEndian.AppendUint32(b, uint32(len(s.cold.buf)))
	b = binary.LittleEndian.AppendUint32(b, uint32(len(s.cold.xtSpill)))
	b = binary.LittleEndian.AppendUint32(b, uint32(len(s.cold.lkiSpill)))
	stk, pnd := max(s.stackHi, s.sp), max(s.pendHi, s.npend)
	b = binary.LittleEndian.AppendUint32(b, uint32(stk)|uint32(pnd)<<16)
	for _, c := range s.coreParts(stk, pnd) {
		b = append(b, c...)
	}
	b = append(b, permBytes(s.perms[:s.permHi])...)
	b = append(b, wordBytes(s.cold.buf)...)
	b = append(b, xtBytes(s.cold.xtSpill)...)
	return append(b, lkiBytes(s.cold.lkiSpill)...)
}

// LoadRaw makes s the game AppendRaw wrote, played on tbl, which must equal the writer's table. Two-seat games only: a
// Commander or Planechase game lays its cold buffer out differently and is refused by its length.
func (s *State) LoadRaw(tbl *Table, b []byte) error {
	if len(b) < rawHeader {
		return errors.New("dirac: raw state cut short")
	}
	core, hi, words := binary.LittleEndian.Uint32(b), int(binary.LittleEndian.Uint32(b[4:])), int(binary.LittleEndian.Uint32(b[8:]))
	spill, lki := int(binary.LittleEndian.Uint32(b[12:])), int(binary.LittleEndian.Uint32(b[16:]))
	stk, pnd := binary.LittleEndian.Uint16(b[20:]), binary.LittleEndian.Uint16(b[22:])
	if stk > MaxStack || pnd > MaxPending {
		return errors.New("dirac: raw state of another build or table")
	}
	b = b[rawHeader:]
	parts, coreLen := s.coreParts(stk, pnd), 0
	for _, c := range parts {
		coreLen += len(c)
	}
	idx := registerTable(tbl)
	lay := &prepChunks[idx/tableChunk].Load()[idx%tableChunk].cold
	if int(core) != int(unsafe.Sizeof(s.stateCore)) || hi > MaxPerm || words != lay.words || spill > maxXTPool-xtInline || lki > maxLKI-lkiInline ||
		len(b) != coreLen+hi*int(unsafe.Sizeof(perm{}))+words*8+spill*int(unsafe.Sizeof(xTargets{}))+lki*int(unsafe.Sizeof(lkiSpillRec{})) {
		return errors.New("dirac: raw state of another build or table")
	}
	stale := s.permHi
	s.pcMemoDrop()
	s.sfmDrop()
	s.tyCacheDrop()
	if s.stackHi > stk {
		clear(s.stack[stk:s.stackHi])
	}
	if s.pendHi > pnd {
		clear(s.pend[pnd:s.pendHi])
		clear(s.ordList[pnd:s.pendHi])
	}
	for _, c := range parts {
		b = b[copy(c, b):]
	}
	s.stackHi, s.pendHi = stk, pnd
	s.tbl = idx
	b = b[copy(permBytes(s.perms[:hi]), b):]
	if int(stale) > hi {
		clear(s.perms[hi:stale])
	}
	if s.cold.layout != lay {
		s.layOut(lay)
	}
	b = b[copy(wordBytes(s.cold.buf), b):]
	s.xtSpillLen(spill)
	b = b[copy(xtBytes(s.cold.xtSpill), b):]
	s.lkiSpillLen(lki)
	copy(lkiBytes(s.cold.lkiSpill), b)
	return nil
}
