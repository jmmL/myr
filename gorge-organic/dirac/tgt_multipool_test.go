package dirac

import "testing"

// xtEntry is what entry i holds in these tests.
func xtEntry(i int) xTargets {
	x := xTargets{n: 2}
	x.code[0], x.code[1] = TCode(i), StackCode(i%128)
	x.div[0] = uint8(i + 1)
	return x
}

// places is how many stack entries can have several targets at once, beside the entry being built and
// the resolving one.
const places = maxXTPool - 2

func fillStackXT(s *State, n int) {
	for i := range n {
		s.stack[i] = stackEntry{kind: seSpell, obj: Obj(i)}
		s.sp = uint16(i + 1)
		*s.xtMut(&s.stack[i]) = xtEntry(i)
	}
}

// TestMultiTargetEntriesFillTheStack: 252 places on the stack, the entry
// being built and the resolving one can each have several targets (CR 115.1
// sets no limit), each keeps its own, and freed entries are used again.
func TestMultiTargetEntriesFillTheStack(t *testing.T) {
	s := NewConfig(testTable(), nil, nil, 1, Config{})
	fillStackXT(s, places)
	first := &s.stack[xtInline]
	addr := s.xtOf(first)
	res := stackEntry{kind: seSpell}
	*s.xtMut(&res) = xtEntry(100)
	s.res.active, s.res.e = true, res
	build := stackEntry{kind: seSpell}
	*s.xtMut(&build) = xtEntry(101)
	if s.Stalled() {
		t.Fatalf("stalled: %s", StallName(s.StallReason()))
	}
	for i := range places {
		if *s.xtOf(&s.stack[i]) != xtEntry(i) {
			t.Fatalf("stack place %d lost its targets", i)
		}
	}
	if *s.xtOf(&s.res.e) != xtEntry(100) || *s.xtOf(&build) != xtEntry(101) || s.xtOf(first) != addr {
		t.Fatal("an entry past the stack's changed another, or one moved")
	}
	freed := s.stack[places-1].xi
	s.sp--
	var again stackEntry
	if s.xtMut(&again); again.xi != freed || *s.xtOf(&again) != (xTargets{}) {
		t.Fatalf("the freed entry %d is not reused empty: got %d", freed, again.xi)
	}
}

// TestSpilledTargetsFollowCopies: a copy, a raw copy and a new game treat the
// spilled entries as part of the game.
func TestSpilledTargetsFollowCopies(t *testing.T) {
	tbl := testTable()
	s := NewConfig(tbl, nil, nil, 1, Config{})
	fillStackXT(s, xtInline)
	if len(s.cold.xtSpill) != 0 {
		t.Fatal("the inline entries should not spill")
	}
	small := new(State)
	small.CopyFrom(s)
	fillStackXT(s, 20)

	var c, raw State
	c.CopyFrom(s)
	if err := raw.LoadRaw(tbl, s.AppendRaw(nil)); err != nil {
		t.Fatal(err)
	}
	for name, d := range map[string]*State{"copy": &c, "raw copy": &raw} {
		if !d.SameGame(s) || d.gameHash() != s.gameHash() {
			t.Fatalf("the %s differs", name)
		}
		d.xtOf(&d.stack[19]).n = 1
		if d.SameGame(s) || d.gameHash() == s.gameHash() || s.xtOf(&s.stack[19]).n != 2 {
			t.Fatalf("a write to the %s is unseen, or reached its source", name)
		}
	}
	if err := raw.LoadRaw(tbl, s.AppendRaw(nil)[:rawHeader+1]); err == nil {
		t.Fatal("a cut raw state loaded")
	}
	if allocs := testing.AllocsPerRun(10, func() {
		c.CopyFrom(small)
		c.CopyFrom(s)
	}); allocs != 0 {
		t.Fatalf("a warm copy allocates %.0f times", allocs)
	}
	if c.CopyFrom(small); !c.SameGame(small) {
		t.Fatal("a copy kept entries its source never had")
	}
	s.Init(tbl, nil, nil, 1, Config{})
	if len(s.cold.xtSpill) != 0 {
		t.Fatal("a new game kept the last one's entries")
	}
}

// TestOnceATurnTriggersPastSixteen: more permanents than sixteen can each use
// a once-a-turn ability in one turn (CR 603.2h limits each one, not all).
func TestOnceATurnTriggersPastSixteen(t *testing.T) {
	s := NewConfig(testTable(), nil, nil, 1, Config{})
	s.g.on = true
	for i := range maxUsed / 2 {
		s.markUsed(Obj(i), 1)
		s.countRL(&stackEntry{obj: Obj(i)})
	}
	if s.Stalled() {
		t.Fatalf("stalled: %s", StallName(s.StallReason()))
	}
	for i := range maxUsed / 2 {
		if !s.usedThisTurn(Obj(i), 1) || !s.rlSpent(Obj(i)) {
			t.Fatalf("object %d: its use is not remembered", i)
		}
	}
}
