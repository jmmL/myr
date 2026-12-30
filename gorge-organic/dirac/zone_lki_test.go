package dirac

import (
	"testing"
	"unsafe"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestLKIElementSizes logs the element sizes.
func TestLKIElementSizes(t *testing.T) {
	var g genState
	t.Logf("State %d lkiRec %d pool %d stackEntry %d pendingTrig %d usedRec %d dpLKI %d",
		unsafe.Sizeof(State{}), unsafe.Sizeof(lkiRec{}), unsafe.Sizeof(g.lki), unsafe.Sizeof(stackEntry{}),
		unsafe.Sizeof(pendingTrig{}), unsafe.Sizeof(usedRec{}), unsafe.Sizeof(g.dpLKI))
}

// TestLKIPoolShareAndFree: snapshots of one unchanged object share a record;
// a record no live holder names is reused.
func TestLKIPoolShareAndFree(t *testing.T) {
	sc, id := newObjScen(t, []cardset.Entry{{Name: "Burglar Rat", Count: 1}, {Name: "Swamp", Count: 8}})
	rat := sc.perm(id["Burglar Rat"], 0)
	s := sc.s
	a := s.snapLKI(rat)
	s.res.e.li = a
	if b := s.snapLKI(rat); b != a {
		t.Fatalf("same (obj, ver) snapshot got %d, want shared %d", b, a)
	}
	s.res.e.li = 0
	if b := s.snapLKI(rat); b != 1 {
		t.Fatalf("freed record not reused: got %d", b)
	}
}

// TestLKIPoolSpills: every pending trigger and stack entry can hold a snapshot
// of its own. The records past genState's go to the spill, which a copy, raw
// bytes and SameGame carry, and which empties once nothing holds them.
func TestLKIPoolSpills(t *testing.T) {
	sc, id := newObjScen(t, []cardset.Entry{{Name: "Burglar Rat", Count: 1}, {Name: "Swamp", Count: 8}})
	rat := sc.perm(id["Burglar Rat"], 0)
	s := sc.s
	p := &s.perms[s.objs[rat].slot]
	const all = min(MaxPending+MaxStack, maxLKI)
	for i := range all {
		p.p1 = uint16(i + 1) // another power, so another snapshot
		li := s.snapLKI(rat)
		if int(li) != i+1 || s.Stalled() {
			t.Fatalf("snapshot %d: index %d, stall %q", i+1, li, StallName(s.StallReason()))
		}
		if i < MaxPending {
			s.pend[i].li = li
			s.npend++
		} else {
			s.stack[i-MaxPending].li = li
			s.sp++
		}
	}
	var c, r State
	c.CopyFrom(s)
	if err := r.LoadRaw(s.k().t, s.AppendRaw(nil)); err != nil {
		t.Fatal(err)
	}
	for name, g := range map[string]*State{"the game": s, "a copy": &c, "raw bytes": &r} {
		if !g.SameGame(s) {
			t.Errorf("%s: not the same game", name)
		}
		for i := range all {
			if l := g.lk(uint8(i + 1)); l.obj != rat || int(l.p1p1) != i+1 {
				t.Fatalf("%s: record %d holds object %d with %d counters", name, i+1, l.obj, l.p1p1)
			}
		}
	}
	c.lk(all).power++
	if c.SameGame(s) || s.lk(all).power == c.lk(all).power {
		t.Error("a copy shares the game's spill")
	}
	s.npend, s.sp = 1, 0
	if li := s.snapLKI(rat); li != 2 || len(s.cold.lkiSpill) != 0 {
		t.Errorf("after the triggers: index %d, %d spilled records", li, len(s.cold.lkiSpill))
	}
	c.CopyFrom(s)
	if len(c.cold.lkiSpill) != 0 {
		t.Error("a copy keeps an old spill")
	}
}

// TestLKIPoolPastOldLimit: a snapshot beside 31 live records (the pool's size
// before 2026-11-19) takes record 32 and the game plays on; random-policy
// four-seat Commander pods filled 31 with a board of creatures dying together.
func TestLKIPoolPastOldLimit(t *testing.T) {
	sc, id := newObjScen(t, []cardset.Entry{{Name: "Burglar Rat", Count: 1}, {Name: "Swamp", Count: 8}})
	rat := sc.perm(id["Burglar Rat"], 0)
	s := sc.s
	const old = 31
	for i := 0; i < old; i++ {
		s.pend[i].li = uint8(i + 1)
		if i >= lkiInline {
			s.lkiSpillLen(i + 1 - lkiInline)
		}
		s.lk(uint8(i + 1)).power = int16(100 + i)
	}
	s.npend = old
	if b := s.snapLKI(rat); b != old+1 || s.Stalled() {
		t.Fatalf("snapshot beside %d records: idx %d stall %q, want %d and none", old, b, StallName(s.StallReason()), old+1)
	}
	if s.lk(old+1).obj != rat {
		t.Fatalf("record %d is not the rat's", old+1)
	}
}

// TestLKIHeldAside: a snapshot stays while only a resolution set aside names it.
func TestLKIHeldAside(t *testing.T) {
	sc, id := newObjScen(t, []cardset.Entry{{Name: "Burglar Rat", Count: 1}, {Name: "Swamp", Count: 8}})
	rat := sc.perm(id["Burglar Rat"], 0)
	s := sc.s
	p := &s.perms[s.objs[rat].slot]
	for name, set := range map[string]func(li uint8){
		"a replacement's program": func(li uint8) { s.g.outerLI = li },
		"a moved target":          func(li uint8) { s.g.tli = uint16(li) | tliRemLKI },
	} {
		p.p1 = 1
		li := s.snapLKI(rat)
		set(li)
		p.p1 = 2
		if other := s.snapLKI(rat); other == li || s.lk(li).p1p1 != 1 {
			t.Errorf("%s: record %d was given away (%d)", name, li, other)
		}
		set(0)
		s.g.tli = 0
	}
	if s.lk(maxLKI).obj != NoObj {
		t.Error("an index past the spill names an object")
	}
}
