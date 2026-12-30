package organic

import (
	"fmt"
	"testing"
)

// Exp 251: the look cache leaves every game, play-out, stop-rule world and look unchanged with a8's look-ahead
// imagined games on both seats, alone and stacked with 252's batching and 142's cache; its counts add up (every look
// call is a hit or a forward) with no collisions.
func TestLookCache251(t *testing.T) {
	look202Skip(t)
	// the C loop forward: one at a time and batched are bit-identical there (Accelerate's products are not, so
	// games could differ in a last bit; TestGoNetRows bounds those differences)
	defer withImpl(t, GoNetCLoop)()
	deals := lookDeals(2, 25101)
	a8 := func(c *Config) { c.PlayoutLookTau = []float64{0.03, 0.03} }
	off, s0 := runLook(t, deals, 2, 8, a8)
	on, s1 := runLook(t, deals, 2, 8, func(c *Config) { a8(c); c.LookCacheMB = 4 })
	all, s2 := runLook(t, deals, 2, 8, func(c *Config) {
		a8(c)
		c.LookCacheMB, c.PlayoutBatch, c.PlayoutCacheMB = 4, true, 4
	})
	for k, run := range []struct {
		g map[int]lookEnd
		s Stats
	}{{on, s1}, {all, s2}} {
		s := run.s
		if fmt.Sprint(off) != fmt.Sprint(run.g) {
			t.Fatalf("run %d: games differ with the look cache on:\n%v\n%v", k, off, run.g)
		}
		if s0.PoPlayouts != s.PoPlayouts || s0.PoStopWorlds != s.PoStopWorlds || s0.PoDecisions != s.PoDecisions ||
			s0.PoEvals != s.PoEvals || s0.LookDec != s.LookDec || s0.LookEvals != s.LookEvals {
			t.Fatalf("run %d: search differs: play-outs %d/%d, worlds %d/%d, decisions %d/%d, policy asks %d/%d, looks %d/%d, look evals %d/%d",
				k, s0.PoPlayouts, s.PoPlayouts, s0.PoStopWorlds, s.PoStopWorlds, s0.PoDecisions, s.PoDecisions,
				s0.PoEvals, s.PoEvals, s0.LookDec, s.LookDec, s0.LookEvals, s.LookEvals)
		}
		if s.Lc251Calls == 0 || s.Lc251Calls != s.LookEvals || s.Lc251Hits+s.Lc251Fwd != s.Lc251Calls || s.Lc251Collide != 0 {
			t.Fatalf("run %d: look cache: calls %d (look evals %d), hits %d, forwards %d, collisions %d", k, s.Lc251Calls,
				s.LookEvals, s.Lc251Hits, s.Lc251Fwd, s.Lc251Collide)
		}
		t.Logf("run %d: look calls %d, hits %d (%.1f%%), largest cache %d KiB", k, s.Lc251Calls, s.Lc251Hits,
			100*float64(s.Lc251Hits)/float64(s.Lc251Calls), s.Lc251Bytes>>10)
	}
}
