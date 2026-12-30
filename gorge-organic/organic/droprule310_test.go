package organic

import (
	"fmt"
	"testing"
)

// TestDropRule310: a drop rule that never fires changes nothing; one that fires plays fewer imagined games; a limit on asks ends each search after a round; each setting reaches only its own model; both need the stop rule.
func TestDropRule310(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)()
	deals := lookDeals(2, 31001)
	run := func(edit func(*Config)) (map[int]lookEnd, Stats) {
		return runLook(t, deals, 2, 8, func(c *Config) {
			c.PlayoutLookTau = []float64{0.03, 0.03}
			c.Playout, c.OppPlayout, c.PlayoutStopStep = 16, 16, 2
			c.PlayoutStopZ, c.OppPlayoutStopZ, c.PlayoutStopEq, c.OppPlayoutStopEq = 2, 2, 0.005, 0.005
			c.LookCacheMB, c.PlayoutCacheMB, c.CacheKey128, c.PlayoutBatch = 4, 4, true, true
			if edit != nil {
				edit(c)
			}
		})
	}
	base, s0 := run(nil)
	never, s1 := run(func(c *Config) {
		c.PlayoutDropZ, c.PlayoutDropFrom, c.PlayoutMaxAsks = []float64{2, 2}, []int{16, 16}, []int64{1 << 40, 1 << 40}
	})
	if fmt.Sprint(base) != fmt.Sprint(never) || s0.PoPlayouts != s1.PoPlayouts || s0.LookEvals != s1.LookEvals {
		t.Fatalf("a rule that can't fire before the last world changed the search: %d/%d imagined games", s0.PoPlayouts, s1.PoPlayouts)
	}
	per := func(s Stats) float64 { return float64(s.PoPlayouts) / float64(s.PoCands) } // imagined games per candidate
	_, both := run(func(c *Config) { c.PlayoutDropZ, c.PlayoutDropFrom = []float64{2, 2}, []int{4, 4} })
	_, one := run(func(c *Config) { c.PlayoutDropZ, c.PlayoutDropFrom = []float64{2}, []int{4} })
	t.Logf("imagined games per candidate: %.2f without, %.2f for one model, %.2f for both", per(s0), per(one), per(both))
	if !(per(both) < per(one) && per(one) < per(s0)) {
		t.Fatal("the drop rule should save imagined games, more with both models than with one")
	}
	_, cut := run(func(c *Config) { c.PlayoutMaxAsks = []int64{1, 1} })
	if cut.PoStopWorlds != 2*cut.PoStopDecisions {
		t.Fatalf("a limit of one ask should end every search after its first round: %d worlds in %d searches", cut.PoStopWorlds, cut.PoStopDecisions)
	}
	net := []string{"x", "x"}
	good := Config{Playout: 8, PlayoutStopZ: 2, GoNet: net, PlayoutDropZ: []float64{2}, PlayoutMaxAsks: []int64{5}}
	if err := good.checkDropRule310(); err != nil {
		t.Error(err)
	}
	for k, c := range []Config{
		{Playout: 8, GoNet: net, PlayoutDropZ: []float64{2}},
		{Playout: 8, GoNet: net, PlayoutStopZ: 2, PlayoutMaxAsks: []int64{0, 5}},
		{Playout: 8, GoNet: net, PlayoutStopZ: 2, PlayoutDropZ: []float64{-1}},
		{Playout: 8, PlayoutStopZ: 2, PlayoutDropZ: []float64{2}},
		{Playout: 8, GoNet: net, PlayoutStopZ: 2, PlayoutHalving: true, PlayoutMaxAsks: []int64{5}},
		{Playout: 8, GoNet: net, PlayoutStopZ: 2, PlayoutDropZ: []float64{2}, Record: true},
		{Playout: 8, GoNet: net, PlayoutStopZ: 2, PlayoutDropZ: []float64{2}, PoStage2: []bool{true}},
	} {
		if c.checkDropRule310() == nil {
			t.Errorf("bad setting %d accepted", k)
		}
	}
}
