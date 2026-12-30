package organic

import (
	"os"
	"path/filepath"
	"testing"
)

// TestAllOptionsSeats (exp 249): AllOptions reaches the seat model 0 plays and no other, OppAllOptions model 1's, and
// random games with it on run through the environment's observations and options. ALLOPT_DECKS=<glob> with
// ALLOPT_SET plays other decks.
func TestAllOptionsSeats(t *testing.T) {
	set, decks := os.Getenv("ALLOPT_SET"), []string(nil)
	if g := os.Getenv("ALLOPT_DECKS"); g != "" {
		decks, _ = filepath.Glob(g)
	} else {
		decks = sampleDecks(t, 40)
	}
	deals := make([]Deal, 400) // model 0 plays seat 0 and seat 1 in turn
	for i := range deals {
		deals[i] = Deal{A: i % len(decks), B: (7*i + 3) % len(decks), Seed: uint64(24900 + i), Learner: i % 2}
	}
	for _, c := range []struct{ a, b bool }{{false, false}, {true, false}, {false, true}, {true, true}} {
		const B = 64
		e, b := newTestEnv(t, Config{Set: set, Decks: decks, Batch: B, Seed: 249, Mulligans: 2, Deals: deals, AllOptions: c.a, OppAllOptions: c.b})
		act := make([]int32, B)
		swapped := false // model 0 has played seat 1
		var rng uint64 = 5
		for step := 0; step < 1500; step++ {
			for i := range act {
				act[i] = 0
				if b.Active[i] != 1 {
					continue
				}
				sl := e.slots[i]
				swapped = swapped || sl.seatModel(1) == 0 && sl.seatModel(0) == 1
				for p := uint8(0); p < 2; p++ {
					want := c.a
					if sl.seatModel(p) == 1 {
						want = c.b
					}
					if sl.s.OffersAll(p) != want {
						t.Fatalf("AllOptions %v OppAllOptions %v: seat %d (model %d) offers all: %v", c.a, c.b, p, sl.seatModel(p), !want)
					}
				}
				rng = splitmix(rng)
				act[i] = int32(rng % uint64(b.NOpt[i]))
			}
			if err := e.Step(act); err != nil {
				t.Fatal(err)
			}
		}
		if n := e.Stats().Panics; n != 0 || !swapped {
			t.Fatalf("AllOptions %v OppAllOptions %v: %d games panicked, seats swapped %v", c.a, c.b, n, swapped)
		}
	}
}
