package organic

import (
	"fmt"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestStopStep319: a model's own round size equal to the shared one changes nothing; a smaller one plays fewer imagined
// games, for its own model only; both models at 4 are the shared setting at 4; settings that can't work are refused.
func TestStopStep319(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)()
	deals := lookDeals(2, 31901)
	run := func(edit func(*Config)) (map[int]lookEnd, Stats) {
		return runLook(t, deals, 2, 8, func(c *Config) {
			c.PlayoutLookTau = []float64{0.03, 0.03}
			c.Playout, c.OppPlayout, c.PlayoutStopStep = 16, 16, 8
			c.PlayoutStopZ, c.OppPlayoutStopZ, c.PlayoutStopEq, c.OppPlayoutStopEq = 2, 2, 0.005, 0.005
			c.PlayoutDropZ, c.PlayoutDropFrom = []float64{2, 2}, []int{8, 8}
			c.LookCacheMB, c.PlayoutCacheMB, c.CacheKey128, c.PlayoutBatch = 4, 4, true, true
			edit(c)
		})
	}
	same := func(what string, a, b map[int]lookEnd, s, r Stats) {
		t.Helper()
		if fmt.Sprint(a) != fmt.Sprint(b) || s.PoPlayouts != r.PoPlayouts || s.LookEvals != r.LookEvals {
			t.Fatalf("%s: the games differ, or the search does (%d and %d imagined games)", what, s.PoPlayouts, r.PoPlayouts)
		}
	}
	base, s0 := run(func(*Config) {})
	unset, s1 := run(func(c *Config) { c.PlayoutStopStep = 0 })
	same("no round size and 8", base, unset, s0, s1)
	eight, s2 := run(func(c *Config) { c.PlayoutStopSteps = []int{8, 8} })
	same("the shared 8 and 8 for each model", base, eight, s0, s2)
	four, s4 := run(func(c *Config) { c.PlayoutStopStep = 4 })
	each, s5 := run(func(c *Config) { c.PlayoutStopSteps = []int{4, 4} })
	same("the shared 4 and 4 for each model", four, each, s4, s5)
	per := func(s Stats) float64 { return float64(s.PoPlayouts) / float64(s.PoCands) }
	_, first := run(func(c *Config) { c.PlayoutStopSteps = []int{4} })
	_, second := run(func(c *Config) { c.PlayoutStopSteps = []int{0, 4} })
	t.Logf("imagined games per candidate: %.2f at 8, %.2f and %.2f with one model at 4, %.2f with both", per(s0), per(first), per(second), per(s4))
	if !(per(s4) < per(first) && per(first) < per(s0) && per(s4) < per(second) && per(second) < per(s0)) {
		t.Fatal("rounds of 4 should save imagined games, for their own model only")
	}
	_, strict := run(func(c *Config) { c.PlayoutStopSteps, c.PlayoutStopEarlyZ = []int{4, 4}, []float64{3, 3} })
	never, s7 := run(func(c *Config) { c.PlayoutStopSteps, c.PlayoutStopEarlyZ = []int{4, 4}, []float64{1e9, 1e9} })
	t.Logf("with 3 standard errors before 8 worlds: %.2f; with 1e9: %.2f", per(strict), per(s7))
	if !(per(s4) < per(strict) && per(strict) < per(s7)) {
		t.Fatal("a stricter first test should play more imagined games")
	}
	_, one := run(func(c *Config) { c.PlayoutStopSteps, c.PlayoutStopEarlyZ = []int{4, 4}, []float64{1e9} })
	if !(per(s4) < per(one) && per(one) < per(s7)) || len(never) != len(deals) {
		t.Fatal("the stricter first test should reach its own model only")
	}
	for k, c := range []Config{
		{Playout: 8, PlayoutStopZ: 2, PlayoutStopEarlyZ: []float64{3}},
		{Playout: 8, PlayoutStopZ: 2, PlayoutStopSteps: []int{4}, PlayoutStopEarlyZ: []float64{-1}},
		{Playout: 8, PlayoutStopZ: 2, PlayoutStopSteps: []int{4}, PlayoutStopEarlyZ: []float64{3, 3}},
		{Playout: 8, PlayoutStopZ: 2, PlayoutStopSteps: []int{1}},
		{Playout: 8, PlayoutStopZ: 2, PlayoutStopSteps: []int{-4}},
		{Playout: 8, PlayoutStopSteps: []int{4}},
		{Playout: 8, PlayoutStopZ: 2, PlayoutStopSteps: []int{0, 4}},
		{Playout: 8, PlayoutStopZ: 2, PlayoutHalving: true, PlayoutStopSteps: []int{4}},
		{PlayoutStopZ: 2, PlayoutStopStep: 4, PlayoutStopEarlyZ: []float64{3}},
		{Playout: 8, PlayoutStopZ: 2, PlayoutHalving: true, PlayoutStopStep: 4, PlayoutStopEarlyZ: []float64{3}},
	} {
		if c.checkStopStep319() == nil {
			t.Errorf("bad setting %d accepted", k)
		}
	}
	good := Config{Playout: 8, OppPlayout: 8, PlayoutStopZ: 2, OppPlayoutStopZ: 2, PlayoutStopSteps: []int{4, 0}, PlayoutStopEarlyZ: []float64{3, 0}}
	if err := good.checkStopStep319(); err != nil {
		t.Error(err)
	}
}

// TestArenaStopStep319: the arena's three settings of exp 319 reach its seat's search, and without them the seat has
// today's rounds of 8, one test for every round and first drop at 16.
func TestArenaStopStep319(t *testing.T) {
	look202Skip(t)
	base := ArenaConfig{Deck: sampleDecks(t, 1)[0], Belief: 400, BeliefPool: look202Pool, GoNet: look202Net, Playout: 8, StopZ: 2, StopEq: 0.005, DropZ: 2}
	for _, on := range []bool{false, true} {
		c, step, z, from := base, 8, 0.0, 16
		if on {
			c.StopStep, c.StopEarlyZ, c.DropFrom = 4, 3, 8
			step, z, from = 4, 3, 8
		}
		ar, err := NewArena(c, zeroEval{})
		if err != nil {
			t.Fatal(err)
		}
		d := ar.e.belief[0]
		tbl, _, _, err := ar.e.set.Matchup(d, d)
		if err != nil {
			t.Fatal(err)
		}
		dirac.Register(tbl)
		g, err := ar.NewGame(tbl, 1, 7)
		if err != nil {
			t.Fatal(err)
		}
		po := g.z.po
		if po.stopStep != step || po.earlyZ != z || po.dropFrom != from {
			t.Errorf("rounds of %d, %g standard errors before 8, first drop at %d; want %d, %g, %d", po.stopStep, po.earlyZ, po.dropFrom, step, z, from)
		}
	}
	c := base
	c.StopEarlyZ = 3
	if _, err := NewArena(c, zeroEval{}); err == nil {
		t.Error("a stricter first test accepted with rounds of 8, where it does nothing")
	}
}

// TestEarlyTest319: the exact cases of the first test. Two options after 4 and 8 worlds: a lead of about 2.4 standard
// errors, or a small gap within the "about equal" limit at 2 but not at 3, ends the search at 8 worlds and not at 4, and
// drops the beaten option at 8 and not at 4. Without the stricter test both count at 4. Every world alike: certain at once.
func TestEarlyTest319(t *testing.T) {
	lead, equal, alike := []float64{0.5, 0.5, 0, 0.2}, []float64{0.02, -0.02, 0.02, -0.01}, []float64{0.4, 0.4, 0.4, 0.4}
	for _, c := range []struct {
		what        string
		gap         []float64
		earlyZ      float64
		m           int
		clear, drop bool
	}{
		{"a lead, no stricter test", lead, 0, 4, true, true},
		{"a lead, stricter test", lead, 3, 4, false, false},
		{"a lead, stricter test, 8 worlds", lead, 3, 8, true, true},
		{"about equal, no stricter test", equal, 0, 4, true, false},
		{"about equal, stricter test", equal, 3, 4, false, false},
		{"about equal, stricter test, 8 worlds", equal, 3, 8, true, false},
		{"every world alike", alike, 1e9, 4, true, true},
	} {
		po := &playout{earlyZ: c.earlyZ, curStopEq: 0.028, qn: []int{c.m, c.m}, dropped: make([]bool, 2)}
		sum := 0.0
		for k := range c.m {
			po.wv = append(po.wv, 0.5+c.gap[k%4], 0.5)
			sum += c.gap[k%4]
		}
		score := func(o int) float64 { return []float64{0.5 + sum/float64(c.m), 0.5}[o] }
		if got := po.clear(c.m, 2, 0, po.atLeast319(c.m, 2), score); got != c.clear {
			t.Errorf("%s: search ends %v, want %v", c.what, got, c.clear)
		}
		if got := len(po.drop310([]int{0, 1}, c.m, 2, 0, po.atLeast319(c.m, 2), score)) == 1; got != c.drop {
			t.Errorf("%s: beaten option dropped %v, want %v", c.what, got, c.drop)
		}
	}
}
