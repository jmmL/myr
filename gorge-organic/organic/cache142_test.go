package organic

import (
	"fmt"
	"testing"
)

// Exp 142 on a8 (rebased 20 Dec onto claude/214-a8-sel: no keyed draws there): the probe and the answer cache leave
// every game, play-out and stop-rule world unchanged with a8's look-ahead imagined games on both seats, and every cached
// answer passed the exact-input check.
func TestPlayoutCache142(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(4, 21430)
	a8 := func(c *Config) { c.PlayoutLookTau = []float64{0.03, 0.03} }
	off, s0 := runLook(t, deals, 2, 4, a8)
	on, s1 := runLook(t, deals, 2, 4, func(c *Config) { a8(c); c.PlayoutCacheProbe = true; c.PlayoutCacheMB = 4 })
	if fmt.Sprint(off) != fmt.Sprint(on) {
		t.Fatalf("games differ with the cache on:\n%v\n%v", off, on)
	}
	if s0.PoPlayouts != s1.PoPlayouts || s0.PoStopWorlds != s1.PoStopWorlds || s0.PoDecisions != s1.PoDecisions ||
		s0.PoEvals != s1.PoEvals || s0.LookDec != s1.LookDec {
		t.Fatalf("search differs: play-outs %d/%d, worlds %d/%d, decisions %d/%d, policy asks %d/%d, looks %d/%d",
			s0.PoPlayouts, s1.PoPlayouts, s0.PoStopWorlds, s1.PoStopWorlds, s0.PoDecisions, s1.PoDecisions,
			s0.PoEvals, s1.PoEvals, s0.LookDec, s1.LookDec)
	}
	calls := s1.Pc142Calls[0] + s1.Pc142Calls[1]
	hits := s1.Pc142Hits[0] + s1.Pc142Hits[1]
	if calls == 0 || hits+s1.Pc142Fwd != calls || s1.Pc142Moves != s1.PoDecisions || s1.Pc142Collide != 0 {
		t.Fatalf("calls %d, hits %d, forwards %d, moves %d/%d, collisions %d", calls, hits, s1.Pc142Fwd,
			s1.Pc142Moves, s1.PoDecisions, s1.Pc142Collide)
	}
	t.Logf("%d calls (policy %d, value %d); repeats within a worker %v, across the search %d; hits %v; look evals %d; "+
		"largest cache %d KiB; ns hash %d, compare %d, forward %d", calls, s1.Pc142Calls[0], s1.Pc142Calls[1],
		s1.Pc142RepW, s1.Pc142RepM, s1.Pc142Hits, s1.LookEvals, s1.Pc142Bytes>>10, s1.Pc142HashNs, s1.Pc142CmpNs,
		s1.Pc142FwdNs)
}

func TestEqWords142(t *testing.T) {
	if !eqWords([]uint32{1, 2}, []uint32{1, 2}) || eqWords([]uint32{1, 2}, []uint32{1, 3}) || eqWords([]uint32{1}, nil) {
		t.Fatal("eqWords")
	}
}
