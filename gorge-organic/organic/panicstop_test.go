package organic

import (
	"strings"
	"testing"
)

// resetPanicCounts zeroes the process's panic-stop counts now and after the test, so a test that injects panics
// neither trips nor is tripped by another test's (exp 245).
func resetPanicCounts(t *testing.T) {
	gamesEnded.Store(0)
	panicGames.Store(0)
	t.Cleanup(func() {
		gamesEnded.Store(0)
		panicGames.Store(0)
	})
}

// TestPanicStop (exp 245): with every fourth move of slot 1 panicking, the panic share is far over 0.2%, so after
// the third recovered panic a step fails with the panic-stop error; with panic_stop_frac -1 the same run plays every
// deal to its end.
func TestPanicStop(t *testing.T) {
	for _, off := range []bool{false, true} {
		resetPanicCounts(t)
		var deals []Deal
		for k := 0; k < 16; k++ {
			deals = append(deals, Deal{A: k % 2, B: (k + 1) % 2, Seed: uint64(700 + k/2), Learner: k % 2})
		}
		cfg := Config{Decks: sampleDecks(t, 2), Batch: 2, Deals: deals, Mulligans: 2}
		if off {
			cfg.PanicStopFrac = -1
		}
		e, b := newTestEnv(t, cfg)
		calls := 0
		e.applyHook = func(i int) {
			if i == 1 {
				calls++
				if calls%4 == 0 {
					panic("test: injected engine panic")
				}
			}
		}
		if err := e.Reset(); err != nil {
			t.Fatal(err)
		}
		actions := make([]int32, 2)
		var stopErr error
		ends := 0
		for step := 0; step < 1000000; step++ {
			for i := range b.EndGame {
				if b.EndGame[i] >= 0 {
					ends++
				}
			}
			if b.Active[0] == 0 && b.Active[1] == 0 {
				break
			}
			if stopErr = e.Step(actions); stopErr != nil {
				break
			}
		}
		games, panics := PanicCounts()
		t.Logf("off %v: games %d panics %d ends %d err %v", off, games, panics, ends, stopErr)
		if off {
			if stopErr != nil || panics < 3 {
				t.Fatalf("panic stop off: err %v, panics %d", stopErr, panics)
			}
			continue
		}
		if stopErr == nil || !strings.Contains(stopErr.Error(), "panic stop") || panics != 3 {
			t.Fatalf("want the panic stop at the third panic: err %v, panics %d", stopErr, panics)
		}
	}
}
