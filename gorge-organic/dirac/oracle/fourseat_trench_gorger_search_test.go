package oracle

import (
	"strings"
	"testing"
)

// trenchGorgerRepro is a four-seat edh pod (kfuzz -kernel edh -seats 4 -seed 3,
// pod 286): Trench Gorger's "search for any number of lands" takes 25 picks, one
// past the 24 cards the kernel's look window once held. The recording ends there.
const trenchGorgerRepro = "trench_gorger_search_past_look_window_four_seat_pod"

// TestFourSeatTrenchGorgerSearchPastLookWindow replays the pod: the kernel
// takes the 25th pick as gorge does.
func TestFourSeatTrenchGorgerSearchPastLookWindow(t *testing.T) {
	if isolate(t) {
		return
	}
	res := fourSeatEdhReplay(t, trenchGorgerRepro)
	if res.Div != nil {
		t.Fatalf("divergence at %d: %s %s %v", res.Div.At, res.Div.What, res.Div.Field, res.Div.Diff)
	}
	if strings.HasPrefix(res.Stall, KernelStallPrefix) {
		t.Fatalf("the kernel stopped: %s", res.Stall)
	}
}
