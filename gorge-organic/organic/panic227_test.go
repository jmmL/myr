package organic

import "testing"

// TestStepRecoversEnginePanic (exp 227): an engine panic during a move ends that game as truncated, counts it, and
// the slot plays on with a new deal; the other slots are untouched.
func TestStepRecoversEnginePanic(t *testing.T) {
	resetPanicCounts(t) // exp 245: injected panics must not trip later tests\' panic stop
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 2), Batch: 4, Seed: 3, Mulligans: 2})
	calls := 0
	e.applyHook = func(i int) {
		if i == 1 {
			calls++
			if calls == 5 {
				panic("test: injected engine panic")
			}
		}
	}
	actions := make([]int32, 4)
	ended := false
	for step := 0; step < 400; step++ {
		if err := e.Step(actions); err != nil {
			t.Fatal(err)
		}
		if b.EndGame[1] >= 0 && b.EndCode[1] == EndTruncated && calls == 5 && !ended {
			ended = true
		}
	}
	st := e.Stats()
	if st.Panics != 1 || !ended {
		t.Fatalf("want one recovered panic ending slot 1's game as truncated: panics %d, ended %v", st.Panics, ended)
	}
	if len(e.slots[1].hist) == 0 {
		t.Fatal("slot 1's new game records no moves")
	}
	if calls < 20 || st.Natural == 0 {
		t.Fatalf("slot 1 must keep playing after the panic and games must still end naturally: calls %d, %+v", calls, st)
	}
	t.Logf("%+v", st)
}
