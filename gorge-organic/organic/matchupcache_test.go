package organic

import "testing"

// TestMatchupCacheCapBigBelief (exp 202 memory): with a large belief pool the matchup cache stays small, and a capped
// cache plays the same games as an uncapped one.
func TestMatchupCacheCapBigBelief(t *testing.T) {
	look202Skip(t)
	var deals []Deal
	for k := 0; k < 96; k++ {
		deals = append(deals, Deal{A: (k * 7) % 80, B: (k*13 + 5) % 80, Seed: 50200 + uint64(k), Learner: k % 2})
	}
	run := func(capBig int) (map[int]lookEnd, int) {
		old := matchupCacheBigBelief
		matchupCacheBigBelief = capBig
		defer func() { matchupCacheBigBelief = old }()
		cfg := Config{Decks: sampleDecks(t, 80), Batch: 8, Opp: OppSelf, Deals: deals, Mulligans: 2, Search: true,
			GoNet: []string{look202Net, look202Net}, DealRng: true, MaxDecisions: 4000, OppBelief: 2000,
			OppBeliefPool: look202Pool, Workers: 8}
		e, b := newTestEnv(t, cfg)
		O, B := e.Config().Options, e.Config().Batch
		sb := &SearchBuffers{Model: make([]int32, B), Logits: make([]float32, B*O), Value: make([]float32, B)}
		if err := e.BindSearch(sb); err != nil {
			t.Fatal(err)
		}
		ends := map[int]lookEnd{}
		maxCache := 0
		if err := e.SearchReset(); err != nil {
			t.Fatal(err)
		}
		for step := 0; step < 1000000; step++ {
			for i := range b.EndGame {
				if b.EndGame[i] >= 0 {
					ends[int(b.EndDeal[i])] = lookEnd{b.EndWinner[i], b.EndTurns[i], b.EndCode[i]}
				}
			}
			maxCache = max(maxCache, len(e.cache))
			done := true
			for _, sl := range e.slots {
				done = done && sl.done
			}
			if done {
				break
			}
			if err := e.SearchStep(); err != nil {
				t.Fatal(err)
			}
		}
		return ends, maxCache
	}
	a, na := run(1 << 20)
	b, nb := run(4)
	if len(a) != len(deals) || len(b) != len(deals) {
		t.Fatalf("deals ended: %d and %d of %d", len(a), len(b), len(deals))
	}
	for d := range a {
		if a[d] != b[d] {
			t.Fatalf("deal %d: uncapped %v, capped %v", d, a[d], b[d])
		}
	}
	if nb > 4+8+1 || na <= nb {
		t.Fatalf("cache sizes: uncapped %d, capped %d", na, nb)
	}
	t.Logf("cache size: uncapped %d, capped %d; %d games identical", na, nb, len(a))
}
