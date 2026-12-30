package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestSetsExileThenFlashback: Eviscerator's Insight cast from exile through
// Party Thrasher's dig permission, then flashed back from the graveyard.
// Party Thrasher grants convoke to noncreature spells cast FROM EXILE only, so
// the flashback (CR 702.34a: cast from the graveyard) has no convoke credit
// and gorge's potential planner prices it from the lands. The kernel read
// the card's earlier cast from exile off the cast ring (castCameFromExile),
// saw a live convoke grant, and its autopay credit gate dropped the
// flashback: exp 281's one dirac divergence (xengine MH3, seed 13 chunk 9
// game 2; reproduced in the container on seed 151 chunk 0 game 6).
// Precondition: the games flash back an Insight that was cast from exile.
func TestSetsExileThenFlashback(t *testing.T) {
	t.Parallel()
	st := &setsOfferingStats{n: map[string]int{}}
	pol := func(seed uint64) Policy { return setsExileFlashbackProbe(castFirstPolicy(seed), st) }
	if div := lockstepRunPolicy(t, "setsexileflashback", setsExileFlashbackDecks, 300, true, nil, nil, pol); div != 0 {
		return // each divergence is already a test error
	}
	t.Logf("casts taken: %v", st.n)
	if st.n["flashback"] < 5 {
		t.Errorf("%d flashback casts of Eviscerator's Insight, want at least 5", st.n["flashback"])
	}
}

// TestSetsExileThenFlashbackMutation: the old cast-ring read must diverge.
// Not parallel: it sets a kernel debug switch.
func TestSetsExileThenFlashbackMutation(t *testing.T) {
	dirac.DebugCastRingOrigin = true
	defer func() { dirac.DebugCastRingOrigin = false }()
	st := &setsOfferingStats{n: map[string]int{}}
	pol := func(seed uint64) Policy { return setsExileFlashbackProbe(castFirstPolicy(seed), st) }
	if div := lockstepRunPolicy(t, "setsexileflashback", setsExileFlashbackDecks, 300, false, nil, nil, pol); div == 0 {
		t.Fatal("DebugCastRingOrigin: the flashback read its earlier exile cast, yet no divergence")
	}
}

// setsExileFlashbackProbe wraps base: when gorge leads and offers a cast of
// Eviscerator's Insight, it takes it, counting the flashback casts.
func setsExileFlashbackProbe(base Policy, st *setsOfferingStats) Policy {
	return PolicyFunc(func(c *PickCtx) Canon {
		a := base.Pick(c)
		if c.G == nil || c.D.Kind != DPriority {
			return a
		}
		g := c.G.E.G
		for _, x := range c.D.Options {
			o, ok := c.G.GorgeOption(x)
			if !ok || o.Kind != "cast" {
				continue
			}
			if ob := g.Obj(o.Obj); ob != nil && ob.Face() != nil && ob.Face().Name == "Eviscerator's Insight" {
				st.mu.Lock()
				if o.Mode == "flashback" {
					st.n["flashback"]++
				} else {
					st.n["other"]++
				}
				st.mu.Unlock()
				return x
			}
		}
		return a
	})
}

// setsExileFlashbackDecks: Party Thrasher digs Eviscerator's Insight into
// exile; the creatures are its sacrifice and convoke fodder.
var setsExileFlashbackDecks = [2][]cardset.Entry{
	{
		{Name: "Party Thrasher", Count: 6}, {Name: "Eviscerator's Insight", Count: 8}, {Name: "Retrofitted Transmogrant", Count: 4},
		{Name: "Ornithopter", Count: 2}, {Name: "Grizzly Bears", Count: 3}, {Name: "Swamp", Count: 9}, {Name: "Mountain", Count: 8},
	},
	{
		{Name: "Party Thrasher", Count: 6}, {Name: "Eviscerator's Insight", Count: 8}, {Name: "Grizzly Bears", Count: 4},
		{Name: "Ornithopter", Count: 4}, {Name: "Swamp", Count: 9}, {Name: "Mountain", Count: 9},
	},
}
