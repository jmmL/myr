package dirac

import (
	"github.com/adams-shaun/gorge/dirac/kop"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestCodeSpaceDisjoint holds the target-code space to its partition in
// whichever size class the build has: objects 0..MaxObj-1, stack abilities
// StackTarget0..PlayerTarget0-1, one player code per seat, then the departed
// stack target and none. Every byte falls in exactly one range, and every
// seat's player code round-trips.
func TestCodeSpaceDisjoint(t *testing.T) {
	if MaxObj > int(StackTarget0) {
		t.Fatalf("MaxObj %d overlaps the stack codes at %#x", MaxObj, StackTarget0)
	}
	if int(PlayerTarget0)+MaxSeats > int(StackTargetGone) || TCode(StackTargetGone) == NoTarget {
		t.Fatalf("player codes %#x..+%d run into %#x/%#x", PlayerTarget0, MaxSeats, StackTargetGone, NoTarget)
	}
	if lowStackTgt != 16 {
		t.Errorf("%d low stack codes, want 16: recordings and the networks' inputs name them", lowStackTgt)
	}
	for c := 0; c < CodeSpace; c++ {
		b := uint16(c)
		n := 0
		for _, in := range []bool{isObjTarget(TCode(b)), isStackTarget(TCode(b)), isPlayerTarget(TCode(b)), TCode(b) == StackTargetGone, TCode(b) == NoTarget} {
			if in {
				n++
			}
		}
		if isPlayerOrNone(TCode(b)) && (isObjTarget(TCode(b)) || isStackTarget(TCode(b))) {
			t.Errorf("code %#x is a player or none and also an object or a stack ability", c)
		}
		// the bytes between MaxObj and StackTarget0 (none today) are unused
		unused := c >= MaxObj && c < int(StackTarget0) || c >= int(PlayerTarget0)+MaxSeats && c < int(StackTargetGone)
		if n != 1 && !(n == 0 && unused) {
			t.Errorf("code %#x is in %d ranges", c, n)
		}
	}
	for p := uint8(0); p < MaxSeats; p++ {
		c := PlayerCode(p)
		if !isPlayerTarget(c) || CodeSeat(c) != p {
			t.Errorf("seat %d: code %#x does not round-trip", p, c)
		}
		var o object
		o.acts = objActsMask
		o.setOwner(p)
		if o.owner() != p || o.activations() != objActsMask {
			t.Errorf("seat %d: owner/activations pack gives %d/%d", p, o.owner(), o.activations())
		}
	}
	if objOwnerBits&objActsMask != 0 || objOwnerBits|objActsMask != 0xff || objOwnerBits>>objOwnerShift != MaxSeats-1 {
		t.Errorf("acts bits %#x/%#x/shift %d do not split the byte for %d seats", objOwnerBits, objActsMask, objOwnerShift, MaxSeats)
	}
}

// TestStackCodeNamesEveryPlace: every stack place an action can name has a target code of its own
// (CR 115.1: an ability is a legal target wherever it stands on the stack), the
// bottom sixteen the codes they always had, and an action carries each one back,
// as a target and as a choice's source.
func TestStackCodeNamesEveryPlace(t *testing.T) {
	seen := map[TCode]bool{}
	for i := 0; i <= maxStackName; i++ {
		c := StackCode(i)
		if i < 16 && c != StackTarget0+TCode(i) {
			t.Errorf("place %d: code %d, want %d", i, c, StackTarget0+TCode(i))
		}
		if j, ok := StackTargetIndex(c); !ok || j != i || seen[c] || int(c) >= CodeSpace {
			t.Errorf("place %d: code %d reads back %d, %v (seen %v)", i, c, j, ok, seen[c])
		}
		seen[c] = true
		tgt := MakeAction(AkTarget, 0, c, 7)
		if tgt.Kind() != AkTarget || tgt.Source() != 0 || tgt.Target() != c || tgt.Mode() != 7 {
			t.Errorf("place %d: a target reads back (%d, %d, %d, %d)", i, tgt.Kind(), tgt.Source(), tgt.Target(), tgt.Mode())
		}
		src := MakeAction(AkChoose, c, 0, 7)
		if src.Kind() != AkChoose || src.Source() != c || src.Target() != 0 || src.Mode() != 7 {
			t.Errorf("place %d: a choice reads back (%d, %d, %d, %d)", i, src.Kind(), src.Source(), src.Target(), src.Mode())
		}
	}
}

// TestActionPackingUnchanged: every action without a high stack code keeps the
// packed value recordings and saved games hold.
func TestActionPackingUnchanged(t *testing.T) {
	for k := ActionKind(0); k < AkCount; k++ {
		for _, src := range []TCode{0, 1, MaxObj - 1, StackTarget0, StackTarget0 + 15, PlayerTarget0, StackTargetGone, NoTarget} {
			for _, tgt := range []TCode{0, 1, MaxObj - 1, StackTarget0, StackTarget0 + 15, PlayerTarget0, StackTargetGone, NoTarget} {
				if a := MakeAction(k, src, tgt, 0xa5); a != Action(uint32(k)<<26|uint32(src)<<17|uint32(tgt)<<8|0xa5) {
					t.Fatalf("MakeAction(%d, %d, %d) = %#x", k, src, tgt, uint32(a))
				}
			}
		}
	}
}

// TestCounterTargetsHighStackPlaces: with the stack nearly full Consign to
// Memory is castable, its target ask lists every triggered ability, and it counters the one
// chosen, at the 17th place and at the top one alike.
func TestCounterTargetsHighStackPlaces(t *testing.T) {
	const n = 250 // 255 abilities can have an identity (stackSid)
	for _, at := range []int{15, 16, 17, n - 1} {
		sc, id := newSetScenTweak(t, "fdnblbmh3", []cardset.Entry{{Name: "Consign to Memory", Count: 1}, {Name: "Island", Count: 1}, {Name: "Plains", Count: 10}}, nil)
		o := sc.hand(id["Consign to Memory"], 0)
		sc.lands(0, id["Island"], 1)
		for i := 0; i < n; i++ {
			sc.s.stack[i] = stackEntry{kind: seTrigger, sid: uint8(i + 1), ctrl: 1, obj: 0}
		}
		sc.s.sp = n
		sc.s.g.sidN = n
		d := sc.s.Step()
		cast := MakeAction(AkCast, TCode(o), 0, 0)
		if sc.s.Stalled() || !hasOption(&d, cast) {
			t.Fatalf("at %d: stall %q, options %v: Consign to Memory is not offered", at, StallName(sc.s.StallReason()), d.Options[:d.N])
		}
		sc.s.Apply(cast)
		if d = sc.s.Step(); d.Kind == DkChoose {
			sc.s.Apply(d.Options[0]) // no replicate payment
			d = sc.s.Step()
		}
		if d.Kind != DkTarget || int(d.N) != n {
			t.Fatalf("at %d: decision %d with %d options, want %d targets (stall %q)", at, d.Kind, d.N, n, StallName(sc.s.StallReason()))
		}
		for i := 0; i < n; i++ {
			if !hasOption(&d, MakeAction(AkTarget, 0, StackCode(i), 0)) {
				t.Fatalf("at %d: place %d is no target option", at, i)
			}
		}
		sc.s.Apply(MakeAction(AkTarget, 0, StackCode(at), 0))
		for i := 0; i < 4 && int(sc.s.sp) != n-1; i++ {
			if d = sc.s.Step(); d.N == 0 {
				break
			}
			sc.s.Apply(d.Options[0]) // both players pass
		}
		if int(sc.s.sp) != n-1 {
			t.Fatalf("at %d: %d entries on the stack, want %d", at, sc.s.sp, n-1)
		}
		for i := 0; i < n-1; i++ {
			want := uint8(i + 1)
			if i >= at {
				want++
			}
			if sc.s.stack[i].sid != want {
				t.Fatalf("at %d: place %d holds ability %d, want %d: the wrong one was countered", at, i, sc.s.stack[i].sid, want)
			}
		}
	}
}

// TestStackIdentityIsFree: an identity still on the stack is not given again,
// and with all 255 in use the game stops by name.
func TestStackIdentityIsFree(t *testing.T) {
	s := NewConfig(testTable(), nil, nil, 1, Config{})
	seen := map[uint8]bool{}
	for i := range 254 {
		e := stackEntry{kind: seTrigger}
		s.stackSid(&e)
		if e.sid == 0 || seen[e.sid] || s.Stalled() {
			t.Fatalf("entry %d: identity %d, seen %v", i, e.sid, seen[e.sid])
		}
		seen[e.sid] = true
		s.stack[s.sp], s.sp = e, s.sp+1
		if i%7 == 0 { // some leave, so the count wraps while others stay
			seen[e.sid] = false
			s.sp--
		}
	}
	for !s.Stalled() {
		e := stackEntry{kind: seTrigger}
		if s.stackSid(&e); s.Stalled() {
			break
		}
		if seen[e.sid] {
			t.Fatalf("identity %d given twice", e.sid)
		}
		seen[e.sid] = true
		s.stack[s.sp], s.sp = e, s.sp+1
	}
	if s.sp != 255 || s.StallReason() != StallStack {
		t.Fatalf("stopped at %d entries, %q", s.sp, StallName(s.StallReason()))
	}
}

// TestUnnameableStackPlaceStops: an ability too high on the stack for an action
// to name is never left out of an offer silently: the game stops.
func TestUnnameableStackPlaceStops(t *testing.T) {
	for _, n := range []int{maxStackName + 1, maxStackName + 2} {
		s := NewConfig(testTable(), nil, nil, 1, Config{})
		s.g.on = true
		for i := range n {
			s.stack[i] = stackEntry{kind: seTrigger}
		}
		s.sp = uint16(n)
		var out [MaxOptions]TCode
		got := s.stackTgtCands(s.k(), &kop.TargetSpec{Kind: kop.TgtStackObjTrig}, 0, NoObj, &out, 0)
		if got != maxStackName+1 || s.Stalled() != (n > maxStackName+1) {
			t.Fatalf("%d entries: %d offered, stalled %v", n, got, s.Stalled())
		}
	}
}
