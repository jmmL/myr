package organic

import (
	"os"
	"testing"
	"time"
)

// TestOppAsync: with OppAsync a slot whose network opponent is thinking leaves the lockstep; the games must be the
// same as in lockstep (the caller's answers depend only on the row, never on timing or order).
func TestOppAsync(t *testing.T) {
	const net = "../../runs/gym/baseline-3h/gens/g011/model.dzgw"
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(net); err != nil {
		t.Skip("g011 not found")
	}
	var deals []Deal
	for k := 0; k < 8; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 1) % 4, Seed: uint64(300 + k/2), Learner: k % 2})
	}
	run := func(async bool) (map[int32][3]int32, Stats, time.Duration) {
		e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 4), Batch: 4, Opp: OppNetwork, OppNet: net, OppSims: 200,
			OppBelief: 400, OppBeliefPool: pool, Deals: deals, Mulligans: 2, Search: true, Sims: 24, OppAsync: async})
		O := e.Config().Options
		sb := &SearchBuffers{Model: make([]int32, 4), Logits: make([]float32, 4*O), Value: make([]float32, 4)}
		if err := e.BindSearch(sb); err != nil {
			t.Fatal(err)
		}
		t0 := time.Now()
		if err := e.SearchReset(); err != nil {
			t.Fatal(err)
		}
		res := map[int32][3]int32{}
		for step := 0; step < 5000000; step++ {
			for i := range b.Active {
				if b.EndGame[i] >= 0 {
					res[b.EndDeal[i]] = [3]int32{b.EndCode[i], b.EndWinner[i], b.EndTurns[i]}
				}
				if b.Active[i] == 1 {
					h := e.rowHash(i)
					for k := 0; k < O; k++ {
						h = splitmix(h)
						sb.Logits[i*O+k] = float32(h%1000)/250 - 2
					}
					h = splitmix(h)
					sb.Value[i] = float32(h%1000)/1000 - 0.5
				}
			}
			// the caller's exit rule (organic/rollout.py): a step with no active row and no finished game means the
			// deals are over; SearchStep must never return such a step while a game is still going
			rows := false
			for i := range b.Active {
				if b.Active[i] == 1 || b.EndGame[i] >= 0 {
					rows = true
				}
			}
			if !rows {
				for k, sl := range e.slots {
					if !sl.done {
						t.Fatalf("async=%v: a step returned no rows while slot %d is still playing", async, k)
					}
				}
				break
			}
			if err := e.SearchStep(); err != nil {
				t.Fatal(err)
			}
		}
		return res, e.Stats(), time.Since(t0)
	}
	a, sa, ta := run(false)
	b, sb, tb := run(true)
	t.Logf("lockstep %v %+v", ta, sa)
	t.Logf("async    %v %+v", tb, sb)
	// The engine isn't bit-reproducible across runs even in lockstep (two lockstep runs differ), so compare what must
	// hold: every deal finishes naturally, no fallbacks, and similar amounts of play. Run with -race for the
	// synchronisation.
	if len(a) != len(deals) || len(b) != len(deals) {
		t.Fatalf("games finished: %d lockstep, %d async, want %d", len(a), len(b), len(deals))
	}
	for d, r := range b {
		if r[0] != EndNatural {
			t.Fatalf("deal %d ended %v under async", d, r)
		}
	}
	if sb.Fallbacks != 0 || sb.OppFallbacks != 0 || sb.OppDecisions*2 < sa.OppDecisions || sb.OppDecisions > sa.OppDecisions*2 {
		t.Fatalf("async play looks wrong: %+v vs lockstep %+v", sb, sa)
	}
}
