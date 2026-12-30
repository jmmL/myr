package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestBatchMarksHoldAnyQueue: a batch opened behind any number of waiting
// triggers remembers its own first pending index. The marks once held 5 and 7
// bits, so a batch opened behind 31 (127) triggers read as none, and a later
// one searched another batch's triggers.
func TestBatchMarksHoldAnyQueue(t *testing.T) {
	for n := 0; n <= MaxPending; n++ {
		for _, held := range []uint16{0, batchHeld} {
			var s State
			s.npend = uint16(n)
			s.g.batchLatch = held
			for name, open := range map[string]func() uint16{"batch": s.batchOpen, "sacrifice": s.sacBatchOpen} {
				old := open()
				if got := int(s.g.batchLatch&batchOpenMask) - 1; got != n || s.g.batchLatch&batchHeld != held {
					t.Fatalf("%s behind %d triggers starts at %d, latch %#x", name, n, got, s.g.batchLatch)
				}
				if s.batchClose(old); s.g.batchLatch != held {
					t.Fatalf("%s behind %d triggers leaves %#x", name, n, s.g.batchLatch)
				}
			}
			s.g.ctrCellHit = ctrCellHitBit
			old := s.ctrAllBatchOpen()
			if got := int(s.g.ctrCellHit>>1) - 1; got != n || !s.ctrCellHit() {
				t.Fatalf("a counter action behind %d triggers starts at %d", n, got)
			}
			if s.ctrAllBatchClose(old); s.g.ctrCellHit != ctrCellHitBit {
				t.Fatalf("a counter action behind %d triggers leaves %#x", n, s.g.ctrCellHit)
			}
		}
	}
}

// TestHundredsOfTriggersResolve: 300 triggers waiting at once (three Guides of
// Souls that saw a hundred creatures enter) all go on the stack and resolve. A
// played game orders them kind by kind, one compared with gorge one by one.
func TestHundredsOfTriggersResolve(t *testing.T) {
	const each = 100
	for _, played := range []bool{true, false} {
		sc, id := newSetScenTweak(t, "fdnblbmh3", []cardset.Entry{{Name: "Guide of Souls", Count: 3}, {Name: "Plains", Count: 10}}, nil)
		s, c := sc.s, id["Guide of Souls"]
		if played {
			s.offerM = 3
		}
		ab := -1
		for i, a := range sc.k.t.Cards[c].Abilities {
			if a.Kind == kop.AbTriggered {
				ab = i
				break
			}
		}
		var src [3]Obj
		for i := range src {
			src[i] = sc.perm(c, 0)
		}
		s.npend = 0
		for i := range 3 * each {
			s.enqueue(src[i%3], s.objs[src[i%3]].ver, c, uint8(ab), 0, src[0], 0, 0)
		}
		s.ctl = ctlPlaceTriggers
		life, picks := s.pl[0].life, 0
		for range 2000 {
			d := s.Step()
			if s.Stalled() || d.N == 0 || s.npend == 0 && s.sp == 0 {
				break
			}
			a := d.Options[0]
			if d.Kind == DkTriggerOrder {
				if picks == 0 && int(d.N) != map[bool]int{true: 3, false: 3 * each}[played] {
					t.Fatalf("played %v: %d options in the first order ask", played, d.N)
				}
				a = d.Options[d.N-1]
				picks++
			}
			s.Apply(a)
			if picks > 0 && s.orderPlace > 0 && played {
				if first := s.pend[s.ordList[0]].obj; first != src[2] {
					t.Fatalf("the kind picked first, %d, is not placed first: %d", src[2], first)
				}
				seen := map[uint16]bool{}
				for _, x := range s.PendingOrdered() {
					seen[x] = true
				}
				if len(seen) != 3*each {
					t.Fatalf("%d of %d triggers ordered", len(seen), 3*each)
				}
			}
		}
		if s.Stalled() || s.sp != 0 || s.npend != 0 || s.pl[0].life != life+3*each {
			t.Fatalf("played %v: stall %q, stack %d, waiting %d, life %d to %d", played, StallName(s.StallReason()), s.sp, s.npend, life, s.pl[0].life)
		}
		if want := map[bool]int{true: 3, false: 3 * each}[played]; picks > want || picks < want-1 {
			t.Fatalf("played %v: %d order picks, want %d", played, picks, want)
		}
	}
}
