package dirac

import "testing"

// TestRetargetSixteenTargets: Invert Polarity on Kozilek's Command, X = 9 or
// more, may move every target of the "exile up to X target cards" mode (CR
// 115.7d). The ninth used to panic.
func TestRetargetSixteenTargets(t *testing.T) {
	var s State
	if len(s.res.peek) != ksrMaxPicks {
		t.Fatalf("res.peek holds %d picks, ksrMaxPicks is %d", len(s.res.peek), ksrMaxPicks)
	}
	for n := 1; n <= ksrMaxPicks; n++ {
		var old, out [MaxOptions]TCode
		var picks [ksrMaxPicks]TCode
		for i := range n {
			old[i], picks[i] = TCode(1+i), TCode(101+i)
		}
		ksrRetargeted(&old, n, &picks, n, &out)
		for i := range n {
			if out[i] != picks[i] {
				t.Fatalf("%d targets: place %d holds %d, want %d", n, i, out[i], picks[i])
			}
		}
	}
}
