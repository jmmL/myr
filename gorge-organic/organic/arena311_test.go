package organic

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestArenaDealSettings: the arena's switches for the MH3 bot (exps 134, 193 and 298) reach the seat's search, and are
// off unless asked for.
func TestArenaDealSettings(t *testing.T) {
	look202Skip(t)
	for _, on := range []bool{false, true} {
		ar, err := NewArena(ArenaConfig{Deck: sampleDecks(t, 1)[0], Belief: 28366, BeliefPool: look202Pool, PartialBelief: true, GoNet: look202Net,
			Playout: 8, StopZ: 2, StopEq: 0.005, StopStep: 8, UnbiasedDeal: on, SeenWorlds: on, StallSkip: on}, zeroEval{})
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
		if !g.Searched || g.z.po == nil || len(g.z.po.workers) == 0 {
			t.Fatal("the seat doesn't search")
		}
		if ar.e.cfg.StallSkip != on {
			t.Errorf("StallSkip %v, want %v", ar.e.cfg.StallSkip, on)
		}
		for _, w := range g.z.po.workers {
			if w.dealer.Opts.UnbiasedDeal != on || w.dealer.Opts.KeepSeen != on {
				t.Errorf("fair dealing %v, seen cards kept %v, want %v", w.dealer.Opts.UnbiasedDeal, w.dealer.Opts.KeepSeen, on)
			}
		}
	}
}
