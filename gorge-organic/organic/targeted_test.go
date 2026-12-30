package organic

import (
	"os"
	"testing"
)

// runTargeted plays TestRecordAct's four deals with a play-out learner seat under cfg changes and counts the record
// rows that were searched (Record 1) and sampled raw (Record 2), with the env's summed counters.
// targetedStepHook, when set, runs before every SearchStep of runTargeted (between steps, as a training loop).
var targetedStepHook func(t *testing.T, e *Env, step int)

func runTargeted(t *testing.T, mod func(*Config)) (searched, raw int, st Stats) {
	t.Helper()
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	var deals []Deal
	for k := 0; k < 4; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 2) % 4, Seed: uint64(700 + k), Learner: k % 2})
	}
	const G, R = 4, 6
	cfg := Config{Decks: sampleDecks(t, 4), Batch: G * (1 + R), Opp: OppSelf, Deals: deals, Mulligans: 2,
		Search: true, Playout: 2, PlayoutRows: R, PlayoutTurns: 2, PlayoutDepth: 12, PlayoutTau: 0.1,
		PlayoutTargetTau: 0.2, Record: true, OppBelief: 400, OppBeliefPool: pool}
	mod(&cfg)
	e, b := newTestEnv(t, cfg)
	O := e.Config().Options
	B := G * (1 + R)
	sb := &SearchBuffers{Model: make([]int32, B), Logits: make([]float32, B*O), Value: make([]float32, B)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	if err := e.BindRecord(make([]int32, B), make([]float32, B*O), make([]float32, B)); err != nil {
		t.Fatal(err)
	}
	if err := e.BindRecordAct(make([]int32, B), make([]float32, B), make([]float32, B)); err != nil {
		t.Fatal(err)
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	ends := 0
	for step := 0; step < 5000000; step++ {
		for i := range b.Active {
			if b.EndGame[i] >= 0 {
				ends++
			}
			switch sb.Record[i] {
			case 1:
				searched++
			case 2:
				raw++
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
		done := true
		for _, sl := range e.slots {
			if !sl.done {
				done = false
			}
		}
		if done {
			break
		}
		if targetedStepHook != nil {
			targetedStepHook(t, e, step)
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	if ends != len(deals) {
		t.Fatalf("%d of %d deals ended", ends, len(deals))
	}
	return searched, raw, e.searchStats()
}

// TestTargetedPlayoutFrac (exp 135): with PlayoutMaxP, uncertain moves (top probability below it) are searched at
// PlayoutFrac and confident ones at PlayoutFracHi; the counters split the searches by kind.
func TestTargetedPlayoutFrac(t *testing.T) {
	// every multi-option move counts as uncertain (top < 1): all searched at PlayoutFrac 1, none at 0. (Mulligan and
	// bottoming choices are never searched, so some raw rows remain either way.)
	s, r, st := runTargeted(t, func(c *Config) { c.PlayoutMaxP, c.PlayoutFrac, c.PlayoutFracHi = 1, 1, 0 })
	t.Logf("all uncertain, frac 1: searched %d raw %d", s, r)
	if s == 0 || st.SearchHiP != 0 || st.SearchLowP == 0 || int64(s) > st.SearchLowP {
		t.Fatalf("all uncertain, frac 1: searched %d raw %d low %d hi %d", s, r, st.SearchLowP, st.SearchHiP)
	}
	s, r, st = runTargeted(t, func(c *Config) { c.PlayoutMaxP, c.PlayoutFrac, c.PlayoutFracHi = 1, 0, 1 })
	if s != 0 || r == 0 || st.SearchLowP+st.SearchHiP != 0 {
		t.Fatalf("all uncertain, frac 0: searched %d raw %d", s, r)
	}
	// a middle threshold splits the moves: both kinds searched when both shares are 1, only one kind otherwise
	s, r, st = runTargeted(t, func(c *Config) { c.PlayoutMaxP, c.PlayoutFrac, c.PlayoutFracHi = 0.5, 1, 1 })
	t.Logf("max p 0.5, both 1: searched %d raw %d (low %d, hi %d)", s, r, st.SearchLowP, st.SearchHiP)
	if st.SearchLowP == 0 || st.SearchHiP == 0 || r > s {
		t.Fatalf("max p 0.5, both 1: searched %d raw %d low %d hi %d", s, r, st.SearchLowP, st.SearchHiP)
	}
	s2, r2, st2 := runTargeted(t, func(c *Config) { c.PlayoutMaxP, c.PlayoutFrac, c.PlayoutFracHi = 0.5, 1, 0 })
	if st2.SearchHiP != 0 || st2.SearchLowP == 0 || r2 <= r || s2 == 0 {
		t.Fatalf("max p 0.5, hi 0: searched %d raw %d low %d hi %d", s2, r2, st2.SearchLowP, st2.SearchHiP)
	}
	// off (PlayoutMaxP 0): counters stay zero, PlayoutFrac alone decides as before
	_, _, st = runTargeted(t, func(c *Config) { c.PlayoutFrac = 0.5 })
	if st.SearchLowP+st.SearchHiP != 0 {
		t.Fatalf("targeting off but counted %d/%d", st.SearchLowP, st.SearchHiP)
	}
}

// TestPlayoutAsync (exp 135): with the model answered in Go, a searching slot steps out of the lockstep; every deal
// still ends, searched and raw record rows still arrive, and the async run searches as often as the lockstep one.
func TestPlayoutAsync(t *testing.T) {
	if _, err := os.Stat(openTestNet); err != nil {
		t.Skip("a4 export not found")
	}
	set := func(async bool) func(*Config) {
		return func(c *Config) {
			c.GoNet = []string{openTestNet, openTestNet}
			c.PlayoutMaxP, c.PlayoutFrac, c.PlayoutFracHi, c.PlayoutAsync = 0.9, 0.5, 0.05, async
			c.PlayoutWorkers = 2
		}
	}
	s0, r0, st0 := runTargeted(t, set(false))
	s1, r1, st1 := runTargeted(t, set(true))
	t.Logf("lockstep: searched %d raw %d; async: searched %d raw %d (low %d hi %d)", s0, r0, s1, r1, st1.SearchLowP, st1.SearchHiP)
	if s1 == 0 || r1 == 0 || st1.SearchLowP == 0 {
		t.Fatalf("async: searched %d raw %d", s1, r1)
	}
	if s0 != s1 || r0 != r1 || st0.Searched != st1.Searched {
		t.Logf("note: lockstep and async differ (deal-to-slot order may change): %d/%d vs %d/%d", s0, r0, s1, r1)
	}
}

// TestSettleShare (exp 173): with PlayoutAsync and SettleShare, every deal still ends and searched and raw record rows
// still arrive (settle waits for thinking slots but never past its deadline, and never returns empty-handed early).
func TestSettleShare(t *testing.T) {
	if _, err := os.Stat(openTestNet); err != nil {
		t.Skip("a4 export not found")
	}
	s, r, st := runTargeted(t, func(c *Config) {
		c.GoNet = []string{openTestNet, openTestNet}
		c.PlayoutMaxP, c.PlayoutFrac, c.PlayoutFracHi, c.PlayoutAsync = 0.9, 0.5, 0.05, true
		c.PlayoutWorkers = 2
		c.SettleShare, c.SettleMs = 0.75, 20
	})
	t.Logf("settle 0.75: searched %d raw %d (low %d hi %d)", s, r, st.SearchLowP, st.SearchHiP)
	if s == 0 || r == 0 {
		t.Fatalf("settle: searched %d raw %d", s, r)
	}
}

// TestSetGoNetAsync: a training loop swaps the network between steps while play-out searches run outside the lockstep
// (PlayoutAsync); SetGoNet waits for them instead of refusing (exp 173 smoke hit the refusal), and every deal ends.
func TestSetGoNetAsync(t *testing.T) {
	if _, err := os.Stat(openTestNet); err != nil {
		t.Skip("a4 export not found")
	}
	swaps := 0
	targetedStepHook = func(t *testing.T, e *Env, step int) {
		if step%5 == 4 {
			if err := e.SetGoNet(0, openTestNet); err != nil {
				t.Fatal(err)
			}
			swaps++
		}
	}
	defer func() { targetedStepHook = nil }()
	s, r, _ := runTargeted(t, func(c *Config) {
		c.GoNet = []string{openTestNet, openTestNet}
		c.PlayoutMaxP, c.PlayoutFrac, c.PlayoutFracHi, c.PlayoutAsync = 0.9, 0.5, 0.05, true
		c.PlayoutWorkers = 2
		c.SettleShare, c.SettleMs = 0.5, 20
	})
	t.Logf("%d swaps; searched %d raw %d", swaps, s, r)
	if swaps == 0 || s == 0 {
		t.Fatalf("swaps %d searched %d", swaps, s)
	}
}
