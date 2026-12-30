package organic

import (
	"fmt"
	"testing"
)

// TestPlayoutFairShare279 (exp 279): capping each worker's concurrent play-outs at its share of the round plays exactly
// the games, searches and looks of filling every idle row, with batched play-outs, caches and the look on (a8 crown
// speed path). Loop kernel: a row's answer does not depend on its batch.
func TestPlayoutFairShare279(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)()
	deals := lookDeals(2, 27901)
	a8 := func(c *Config) {
		c.PlayoutLookTau, c.PlayoutBatch, c.PlayoutCacheMB, c.LookCacheMB = []float64{0.03, 0.03}, true, 4, 4
		c.PlayoutWorkers = 4
	}
	off, s0 := runLook(t, deals, 2, 16, a8)
	for _, tc := range []struct {
		name string
		edit func(*Config)
	}{
		{"d1", func(c *Config) { a8(c); c.PlayoutFairShare = 1 }},
		{"d2", func(c *Config) { a8(c); c.PlayoutFairShare = 2 }},
	} {
		on, s1 := runLook(t, deals, 2, 16, tc.edit)
		if fmt.Sprint(off) != fmt.Sprint(on) {
			t.Fatalf("%s: games differ:\n%v\n%v", tc.name, off, on)
		}
		if s0.PoPlayouts != s1.PoPlayouts || s0.PoStopWorlds != s1.PoStopWorlds || s0.PoDecisions != s1.PoDecisions ||
			s0.PoEvals != s1.PoEvals || s0.LookDec != s1.LookDec || s0.LookEvals != s1.LookEvals || s0.LookMiss != s1.LookMiss {
			t.Fatalf("%s: search differs: play-outs %d/%d, decisions %d/%d, looks %d/%d, look evals %d/%d", tc.name,
				s0.PoPlayouts, s1.PoPlayouts, s0.PoDecisions, s1.PoDecisions, s0.LookDec, s1.LookDec, s0.LookEvals, s1.LookEvals)
		}
		t.Logf("%s: %d play-outs, %d looks identical; play-out batches %.1f rows (was %.1f)", tc.name, s1.PoPlayouts,
			s1.LookDec, float64(s1.B252Rows)/max(float64(s1.B252Calls), 1), float64(s0.B252Rows)/max(float64(s0.B252Calls), 1))
	}
}
