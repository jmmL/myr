package organic

import (
	"fmt"
	"testing"
)

// Exp 252: batching a worker's play-out asks into one network call leaves every game, play-out and stop-rule world
// unchanged with a8's look-ahead imagined games on both seats, alone and with the 142 cache in front (whose stats
// still add up: every ask is a hit, a repeat within the batch, or a forward). Run it with ORGANIC_GONET=cloop too
// (the C batch forward against the C one-at-a-time forward).
func TestPlayoutBatch252(t *testing.T) {
	look202Skip(t)
	// the C loop forward: one at a time and batched are bit-identical there (Accelerate's products are not, so
	// games could differ in a last bit; TestGoNetRows bounds those differences)
	defer withImpl(t, GoNetCLoop)()
	deals := lookDeals(2, 25001)
	a8 := func(c *Config) { c.PlayoutLookTau = []float64{0.03, 0.03} }
	off, s0 := runLook(t, deals, 2, 8, a8)
	on, s1 := runLook(t, deals, 2, 8, func(c *Config) { a8(c); c.PlayoutBatch = true })
	both, s2 := runLook(t, deals, 2, 8, func(c *Config) { a8(c); c.PlayoutBatch = true; c.PlayoutCacheMB = 4 })
	for k, run := range []struct {
		g map[int]lookEnd
		s Stats
	}{{on, s1}, {both, s2}} {
		if fmt.Sprint(off) != fmt.Sprint(run.g) {
			t.Fatalf("run %d: games differ with batching on:\n%v\n%v", k, off, run.g)
		}
		s := run.s
		if s0.PoPlayouts != s.PoPlayouts || s0.PoStopWorlds != s.PoStopWorlds || s0.PoDecisions != s.PoDecisions ||
			s0.PoEvals != s.PoEvals || s0.LookDec != s.LookDec || s0.GoEvals != s.GoEvals {
			t.Fatalf("run %d: search differs: play-outs %d/%d, worlds %d/%d, decisions %d/%d, policy asks %d/%d, looks %d/%d, go evals %d/%d",
				k, s0.PoPlayouts, s.PoPlayouts, s0.PoStopWorlds, s.PoStopWorlds, s0.PoDecisions, s.PoDecisions,
				s0.PoEvals, s.PoEvals, s0.LookDec, s.LookDec, s0.GoEvals, s.GoEvals)
		}
		if s.B252Calls == 0 {
			t.Fatalf("run %d: no batched calls", k)
		}
		t.Logf("run %d: %d batched calls, %.1f rows each", k, s.B252Calls, float64(s.B252Rows)/float64(s.B252Calls))
	}
	calls := s2.Pc142Calls[0] + s2.Pc142Calls[1]
	hits := s2.Pc142Hits[0] + s2.Pc142Hits[1]
	if calls == 0 || hits+s2.Pc142Fwd != calls || s2.Pc142Collide != 0 || s2.Pc142Fwd != s2.B252Rows {
		t.Fatalf("cache: calls %d, hits %d, forwards %d, batched rows %d, collisions %d", calls, hits, s2.Pc142Fwd,
			s2.B252Rows, s2.Pc142Collide)
	}
	t.Logf("cache: %d calls, %d hits, %d forwards", calls, hits, s2.Pc142Fwd)
}
