package organic

import (
	"fmt"
	"testing"
)

// Exp 254 counters: with ORGANIC_PPROF=counters on, a8's searched games (look-ahead imagined games on both seats,
// batched play-outs and looks) are exactly the games with them off, and every counter family has data: preparation
// phases for play-outs and the look, bytes copied per imagined decision, batch histograms (rows and calls add up to
// the Stats' own batched counts), and worker barriers.
func TestProf254Counters(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)()
	defer SetProf254(prof254On)
	deals := lookDeals(2, 25401)
	a8 := func(c *Config) {
		c.PlayoutLookTau = []float64{0.03, 0.03}
		c.PlayoutBatch, c.LookBatch = true, true
	}
	SetProf254(false)
	off, s0 := runLook(t, deals, 2, 8, a8)
	resetProf254()
	SetProf254(true)
	on, s1 := runLook(t, deals, 2, 8, a8)
	snap := Prof254Snapshot()
	SetProf254(false)
	if fmt.Sprint(off) != fmt.Sprint(on) || s0.PoPlayouts != s1.PoPlayouts || s0.LookDec != s1.LookDec {
		t.Fatalf("games differ with counters on:\n%v\n%v", off, on)
	}
	prep := snap["prep"].(map[string]any)
	for _, site := range []string{"playout", "look"} {
		ph := prep[site].(map[string]any)
		for _, name := range phNames {
			if ph[name].(map[string]int64)["n"] == 0 {
				t.Fatalf("%s: phase %s never timed", site, name)
			}
		}
		if ph["imagined_decisions"].(int64) == 0 || ph["copy_bytes"].(int64) == 0 {
			t.Fatalf("%s: no decisions or copies: %v", site, ph)
		}
		t.Logf("%s: %.0f bytes copied per imagined decision, phases %v", site, ph["bytes_per_imagined_decision"], ph)
	}
	if got := prep["playout"].(map[string]any)["state_copies"].(int64); got != s1.PoPlayouts {
		t.Fatalf("play-out state copies %d, play-outs %d", got, s1.PoPlayouts)
	}
	b := snap["batches"].(map[string]any)
	pb := b["playout_batch"].(map[string]any)["all"].(map[string]any)
	if pb["total_calls"].(int64) != s1.B252Calls || pb["total_rows"].(int64) != s1.B252Rows {
		t.Fatalf("play-out batches: counters %v/%v, stats %d/%d", pb["total_calls"], pb["total_rows"], s1.B252Calls, s1.B252Rows)
	}
	lb := b["look_batch"].(map[string]any)["all"].(map[string]any)
	if lb["total_calls"].(int64) != s1.Lb252Calls || lb["total_rows"].(int64) != s1.Lb252Rows {
		t.Fatalf("look batches: counters %v/%v, stats %d/%d", lb["total_calls"], lb["total_rows"], s1.Lb252Calls, s1.Lb252Rows)
	}
	pol := b["playout_batch"].(map[string]any)["policy"].(map[string]any)["total_rows"].(int64)
	val := b["playout_batch"].(map[string]any)["value"].(map[string]any)["total_rows"].(int64)
	if pol+val != s1.B252Rows || pol == 0 || val == 0 {
		t.Fatalf("policy %d + value %d rows != %d", pol, val, s1.B252Rows)
	}
	bar := snap["barriers"].(map[string]any)
	if bar["rounds"].(int64) == 0 || bar["busy_ns"].(int64) == 0 {
		t.Fatalf("no barrier rounds: %v", bar)
	}
	t.Logf("batches: play-out %v rows/call (calls by size %v), look %v; barriers %v", pb["mean_rows"], pb["calls"],
		lb["mean_rows"], bar)
}

func TestProf254Bucket(t *testing.T) {
	for n, want := range map[int]int{0: 0, 1: 0, 2: 1, 4: 3, 5: 4, 8: 4, 9: 5, 16: 5, 17: 6, 64: 7, 65: 8, 128: 8, 129: 9, 1000: 9} {
		if got := bucket(n); got != want {
			t.Errorf("bucket(%d) = %d, want %d", n, got, want)
		}
	}
	if !prof254Wanted("cpu,counters") || !prof254Wanted("all") || prof254Wanted("cpu,allocs") || prof254Wanted("") {
		t.Fatal("prof254Wanted")
	}
}
