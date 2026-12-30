package search

import (
	"math"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// oneList is a corpus of one sorted list with no colours (mask 0 picks it).
func oneList(l ...dirac.CardID) *Belief {
	b := &Belief{decks: [][]dirac.CardID{l}, colors: []uint8{0}, basics: [][]dirac.CardID{nil}}
	b.cover[0] = []int32{0}
	return b
}

// With no overflow the unbiased dealer is bit-identical to the original:
// same cards in the same order, and the random stream left in the same state.
func TestDealUnbiasedNoOverflowIdentical(t *testing.T) {
	b := oneList(3, 3, 5, 7, 7, 7, 9, 11, 12, 12)
	for _, tc := range []struct {
		seen []dirac.CardID
		n    int
	}{{nil, 10}, {[]dirac.CardID{3, 7}, 8}, {[]dirac.CardID{3, 7}, 9}, {[]dirac.CardID{12}, 12}} {
		for seed := uint64(1); seed < 200; seed++ {
			r0, r1 := dirac.NewRand(seed, 7), dirac.NewRand(seed, 7)
			o0, o1 := make([]dirac.CardID, tc.n), make([]dirac.CardID, tc.n)
			m0, ov0 := b.deal(&r0, tc.seen, 0, tc.n, o0, false)
			m1, ov1 := b.deal(&r1, tc.seen, 0, tc.n, o1, true)
			if m0 != m1 || ov0 || ov1 || !slices.Equal(o0, o1) || r0.IntN(1<<30) != r1.IntN(1<<30) {
				t.Fatalf("seen %v n %d seed %d: original %v (%d, %v), unbiased %v (%d, %v)",
					tc.seen, tc.n, seed, o0, m0, ov0, o1, m1, ov1)
			}
		}
	}
}

// inclusion counts, over many deals, how often each card id is dealt.
func inclusion(t *testing.T, b *Belief, seen []dirac.CardID, n int, unbiased bool, reps int) map[dirac.CardID]float64 {
	t.Helper()
	got := map[dirac.CardID]float64{}
	r := dirac.NewRand(42, 43)
	out := make([]dirac.CardID, n)
	for i := 0; i < reps; i++ {
		m, over := b.deal(&r, seen, 0, n, out, unbiased)
		if m != n || !over {
			t.Fatalf("dealt %d of %d, overflow %v; want a full overflowing deal", m, n, over)
		}
		for _, c := range out {
			got[c]++
		}
	}
	for c := range got {
		got[c] /= float64(reps)
	}
	return got
}

// A residual longer than the hidden slots (a revealed card the list lacks):
// the original never deals the highest id; the unbiased dealer includes each
// copy with probability slots/residual, multiplicities kept.
func TestDealUnbiasedOverflowUniform(t *testing.T) {
	const reps = 40000
	tol := func(p float64) float64 { return 5*math.Sqrt(p*(1-p)/reps) + 1e-9 }

	b := oneList(1, 2, 3, 4)
	if old := inclusion(t, b, nil, 3, false, reps); old[4] != 0 {
		t.Fatalf("original dealer dealt card 4 at rate %.3f; the test expects the known truncation bias", old[4])
	}
	got := inclusion(t, b, nil, 3, true, reps)
	for _, c := range []dirac.CardID{1, 2, 3, 4} {
		if math.Abs(got[c]-0.75) > tol(0.75) {
			t.Fatalf("card %d dealt at rate %.4f, want 0.75 (all %v)", c, got[c], got)
		}
	}

	// duplicates: 2 x card 1, 2 x card 2, 1 x card 3 into 3 slots -> expected copies 1.2, 1.2, 0.6
	got = inclusion(t, oneList(1, 1, 2, 2, 3), nil, 3, true, reps)
	for c, want := range map[dirac.CardID]float64{1: 1.2, 2: 1.2, 3: 0.6} {
		if math.Abs(got[c]-want) > 0.02 {
			t.Fatalf("card %d: %.4f copies per deal, want %.1f (all %v)", c, got[c], want, got)
		}
	}

	// seen cards come off first: seen {2} from {1,2,3,4,5} leaves {1,3,4,5} for 3 slots
	got = inclusion(t, oneList(1, 2, 3, 4, 5), []dirac.CardID{2}, 3, true, reps)
	if got[2] != 0 {
		t.Fatalf("a seen card was dealt (rate %.4f)", got[2])
	}
	for _, c := range []dirac.CardID{1, 3, 4, 5} {
		if math.Abs(got[c]-0.75) > tol(0.75) {
			t.Fatalf("card %d dealt at rate %.4f, want 0.75 (all %v)", c, got[c], got)
		}
	}

	// relabelling: the same list under other ids gives the same inclusion rates
	got = inclusion(t, oneList(10, 20, 30, 40), nil, 3, true, reps)
	for _, c := range []dirac.CardID{10, 20, 30, 40} {
		if math.Abs(got[c]-0.75) > tol(0.75) {
			t.Fatalf("relabelled card %d dealt at rate %.4f, want 0.75", c, got[c])
		}
	}
}
