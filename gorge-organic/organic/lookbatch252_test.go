package organic

import (
	"fmt"
	"testing"
)

// Exp 252 (look): scoring a look's (world, option) copies in one batched call leaves every game, play-out, world and
// look unchanged with a8's look-ahead imagined games on both seats, alone and with every speed switch on (play-out
// batching, 142's cache, 251's look cache).
func TestLookBatch252(t *testing.T) {
	look202Skip(t)
	// the C loop forward: one at a time and batched are bit-identical there (Accelerate's products are not, so
	// games could differ in a last bit; TestGoNetRows bounds those differences)
	defer withImpl(t, GoNetCLoop)()
	deals := lookDeals(2, 25201)
	a8 := func(c *Config) { c.PlayoutLookTau = []float64{0.03, 0.03} }
	off, s0 := runLook(t, deals, 2, 8, a8)
	on, s1 := runLook(t, deals, 2, 8, func(c *Config) { a8(c); c.LookBatch = true })
	all, s2 := runLook(t, deals, 2, 8, func(c *Config) {
		a8(c)
		c.LookBatch, c.LookCacheMB, c.PlayoutBatch, c.PlayoutCacheMB = true, 4, true, 4
	})
	for k, run := range []struct {
		g map[int]lookEnd
		s Stats
	}{{on, s1}, {all, s2}} {
		s := run.s
		if fmt.Sprint(off) != fmt.Sprint(run.g) {
			t.Fatalf("run %d: games differ with look batching on:\n%v\n%v", k, off, run.g)
		}
		if s0.PoPlayouts != s.PoPlayouts || s0.PoStopWorlds != s.PoStopWorlds || s0.PoDecisions != s.PoDecisions ||
			s0.PoEvals != s.PoEvals || s0.LookDec != s.LookDec || s0.LookEvals != s.LookEvals ||
			s0.LookEnds != s.LookEnds || s0.LookMiss != s.LookMiss {
			t.Fatalf("run %d: search differs: play-outs %d/%d, worlds %d/%d, decisions %d/%d, policy asks %d/%d, looks %d/%d, look evals %d/%d",
				k, s0.PoPlayouts, s.PoPlayouts, s0.PoStopWorlds, s.PoStopWorlds, s0.PoDecisions, s.PoDecisions,
				s0.PoEvals, s.PoEvals, s0.LookDec, s.LookDec, s0.LookEvals, s.LookEvals)
		}
		if s.Lb252Calls == 0 {
			t.Fatalf("run %d: no batched look calls", k)
		}
		if k == 1 && (s.Lc251Hits+s.Lc251Fwd != s.Lc251Calls || s.Lc251Fwd != s.Lb252Rows || s.Lc251Collide != 0) {
			t.Fatalf("look cache with batching: calls %d, hits %d, forwards %d, batched rows %d, collisions %d",
				s.Lc251Calls, s.Lc251Hits, s.Lc251Fwd, s.Lb252Rows, s.Lc251Collide)
		}
		t.Logf("run %d: %d batched look calls, %.1f positions each; play-out batches %d (%.1f rows); look hits %d/%d", k,
			s.Lb252Calls, float64(s.Lb252Rows)/float64(s.Lb252Calls), s.B252Calls,
			float64(s.B252Rows)/max(float64(s.B252Calls), 1), s.Lc251Hits, s.Lc251Calls)
	}
}
