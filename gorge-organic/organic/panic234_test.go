package organic

import "testing"

// TestSearchSlotRecoversEnginePanic (exp 234): in search mode (SearchReset/SearchStep, as train_a4's collectors run)
// an engine panic during a move ends that game as truncated and counts it; the slot goes on to its next deal and every
// deal still ends.
func TestSearchSlotRecoversEnginePanic(t *testing.T) {
	resetPanicCounts(t) // exp 245: injected panics must not trip later tests\' panic stop
	var deals []Deal
	for k := 0; k < 8; k++ {
		deals = append(deals, Deal{A: k % 2, B: (k + 1) % 2, Seed: uint64(500 + k/2), Learner: k % 2})
	}
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 2), Batch: 2, Deals: deals, Mulligans: 2, Search: true, Sims: 0})
	calls := 0
	e.applyHook = func(i int) {
		if i == 1 {
			calls++
			if calls == 5 {
				panic("test: injected engine panic")
			}
		}
	}
	O := e.Config().Options
	sb := &SearchBuffers{Model: make([]int32, 2), Logits: make([]float32, 2*O), Value: make([]float32, 2)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	ends, trunc := 0, 0
	for step := 0; step < 2000000; step++ {
		rows := false
		for i := range b.Active {
			if b.EndGame[i] >= 0 {
				ends++
				if b.EndCode[i] == EndTruncated {
					trunc++
				}
				rows = true
			}
			if b.Active[i] == 1 {
				rows = true
				h := e.rowHash(i)
				for k := 0; k < O; k++ {
					h = splitmix(h)
					sb.Logits[i*O+k] = float32(h%1000)/250 - 2
				}
				sb.Value[i] = 0
			}
		}
		if !rows {
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	st := e.Stats()
	if st.Panics != 1 || trunc < 1 || ends != len(deals) {
		t.Fatalf("want one recovered panic, a truncated game and every deal ended: panics %d, truncated %d, ends %d/%d (%+v)",
			st.Panics, trunc, ends, len(deals), st)
	}
	t.Logf("calls %d %+v", calls, st)
}
