package organic

import "testing"

// TestArenaRefusesClairvoyance (exp 245): no arena bot may search worlds dealt from the opponent's real hidden cards
// (exp 194's per-seat switch or the old diagnostic one).
func TestArenaRefusesClairvoyance(t *testing.T) {
	for _, c := range []Config{{PlayoutClairvoyant: true}, {PlayoutClairvoyantModels: []bool{false, true}}} {
		if checkArenaConfig(c) == nil {
			t.Fatalf("arena accepted %+v", c.PlayoutClairvoyantModels)
		}
	}
	if err := checkArenaConfig(Config{PlayoutClairvoyantModels: []bool{false}}); err != nil {
		t.Fatal(err)
	}
}
