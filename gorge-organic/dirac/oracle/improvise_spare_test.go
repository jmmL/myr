package oracle

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// Which artifacts a cast taps for improvise is the player's choice (CR
// 702.126a): one that makes {C}{C}, or the only blue mana, is worth more tapped
// for it (gorge planImproviseSparing). The decks hold few lands and many such
// artifacts, so the greedy credit often can't pay a cast another credit does.

const improviseSparePool = "improvisespare"

var improviseSpareDecks = [][2][]cardset.Entry{{
	{
		{Name: "Kappa Cannoneer", Count: 6}, {Name: "Reverse Engineer", Count: 4}, {Name: "Bastion Inventor", Count: 4},
		{Name: "Worn Powerstone", Count: 5}, {Name: "Sol Ring", Count: 2}, {Name: "Mind Stone", Count: 2},
		{Name: "Seat of the Synod", Count: 6}, {Name: "Ornithopter", Count: 5}, {Name: "Sapphire Medallion", Count: 2}, {Name: "Island", Count: 4},
	},
	{
		{Name: "Sweatworks Brawler", Count: 6}, {Name: "Kappa Cannoneer", Count: 4}, {Name: "Reverse Engineer", Count: 3},
		{Name: "Worn Powerstone", Count: 4}, {Name: "Sol Ring", Count: 2}, {Name: "Great Furnace", Count: 5}, {Name: "Seat of the Synod", Count: 4},
		{Name: "Darksteel Citadel", Count: 2}, {Name: "Memnite", Count: 3}, {Name: "Sphere of Resistance", Count: 2}, {Name: "Thorn of Amethyst", Count: 1}, {Name: "Mountain", Count: 4},
	},
}, {
	// Inspiring Statuary gives improvise to spells with no generic mana but a
	// cost increase's (CR 601.2f).
	{
		{Name: "Inspiring Statuary", Count: 6}, {Name: "Ponder", Count: 6}, {Name: "Lightning Bolt", Count: 4}, {Name: "Counterspell", Count: 4},
		{Name: "Sphere of Resistance", Count: 4}, {Name: "Seat of the Synod", Count: 5}, {Name: "Great Furnace", Count: 4}, {Name: "Ornithopter", Count: 3}, {Name: "Island", Count: 4},
	},
	{
		{Name: "Inspiring Statuary", Count: 5}, {Name: "Lightning Bolt", Count: 8}, {Name: "Reverse Engineer", Count: 3},
		{Name: "Thorn of Amethyst", Count: 5}, {Name: "Great Furnace", Count: 6}, {Name: "Seat of the Synod", Count: 4}, {Name: "Worn Powerstone", Count: 3}, {Name: "Mountain", Count: 6},
	},
}}

// TestImproviseSpareLockstep plays both engines over the pool: the same casts
// are offered and the same artifacts, lands and mana pay for them, whatever the
// player announces.
func TestImproviseSpareLockstep(t *testing.T) {
	t.Parallel()
	for i, md := range improviseSpareDecks {
		improviseSpareGames(t, i, md)
	}
	if n := dirac.ImproviseSparedCasts.Load(); n == 0 {
		t.Error("no cast was made with a spared artifact")
	} else {
		t.Logf("%d casts with a spared artifact", n)
	}
}

func improviseSpareGames(t *testing.T, matchup int, md [2][]cardset.Entry) {
	reg, set, decks := lockstepPool(t, improviseSparePool, md)
	tbl, _, _, err := set.Matchup(md[0], md[1])
	if err != nil {
		t.Fatal(err)
	}
	for seed := uint64(1); seed <= 150; seed++ {
		cfg := Config{GorgeAutopaySurface: seed%2 == 0}
		m, err := NewMatchup(reg, [2]string{"improvise-spare-a", "improvise-spare-b"}, decks, 1)
		if err != nil {
			t.Fatal(err)
		}
		k, err := SetSide(set, tbl, cfg)(m, seed)
		if err != nil {
			t.Fatal(err)
		}
		policy := Policy(HeuristicPolicy(seed))
		if seed%4 < 2 {
			policy = RandomPolicy(seed)
		}
		res := Lockstep(m, seed, k, policy, RunConfig{Config: cfg, MaxDecisions: 3000, MaxTurns: 30})
		CloseSide(k)
		if strings.HasPrefix(res.Stall, KernelStallPrefix) {
			t.Errorf("matchup %d seed %d: %s", matchup, seed, res.Stall)
		}
		if d := res.Div; d != nil {
			t.Errorf("matchup %d seed %d: diverged at decision %d: %s %s %v %s\nlast %v\nref %v\nker %v", matchup, seed, d.At, d.What, d.Field, d.Diff, d.Detail,
				actionStrings(res.Actions[max(0, d.At-12):d.At]), d.RefOptions, d.KerOptions)
		}
	}
}
