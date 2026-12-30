package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/state"
)

// TestSetsEmergeLowers: Emerge (CR 702.119a, "you may cast this spell by
// sacrificing a creature and paying the emerge cost reduced by that
// creature's mana value"; MH3's Twisted Riddlekeeper and the Eldritch Moon
// Emerge cards) lowers as the kernel's emerge cast (kw_emerge.go), in
// lockstep with gorge's emerge.go: the offer under the plain cast's timing,
// the sacrifice ask before the targets and the generic-only reduction.
//
// Each deck floats mana with Channel the Suns (and the listed Dark Ritual)
// while it holds an Emerge card and controls a creature, so the emerge casts
// are paid from a floating pool as well as from lands (gorge's planner prices
// the "emerged" cast since exp 281; TestSetsEmergeLandsLower). Precondition: gorge's games take the emerge cast of
// the named cards (counted by the probe).
func TestSetsEmergeLowers(t *testing.T) {
	t.Parallel()
	setsEmergeRun(t, setsEmergeDecks, 300, []string{"Wretched Gryff", "Vexing Scuttler", "Mockery of Nature", "Cresting Mosasaurus"})
}

func setsEmergeRun(t *testing.T, decks [2][]cardset.Entry, seeds uint64, want []string) {
	t.Helper()
	st := &setsOfferingStats{n: map[string]int{}}
	pol := func(seed uint64) Policy { return setsEmergeProbe(castFirstPolicy(seed), st) }
	if div := lockstepRunPolicy(t, "setsemerge", decks, seeds, true, nil, nil, pol); div != 0 {
		return // each divergence is already a test error
	}
	t.Logf("emerge casts taken: %v", st.n)
	for _, name := range want {
		if st.n[name] < 2 {
			t.Errorf("%s: %d emerge casts, want at least 2: the pool does not exercise it", name, st.n[name])
		}
	}
}

// TestSetsEmergeMutation: the kernel pricing the emerge cast at the full
// emerge cost must diverge. Not parallel: it sets a kernel debug switch.
func TestSetsEmergeMutation(t *testing.T) {
	dirac.DebugEmergeNoReduce = true
	defer func() { dirac.DebugEmergeNoReduce = false }()
	st := &setsOfferingStats{n: map[string]int{}}
	pol := func(seed uint64) Policy { return setsEmergeProbe(castFirstPolicy(seed), st) }
	if div := lockstepRunPolicy(t, "setsemerge", setsEmergeDecks, 200, false, nil, nil, pol); div == 0 {
		t.Fatal("DebugEmergeNoReduce: the emerge reduction dropped, yet no divergence")
	}
}

// setsEmergeProbe wraps base: when gorge leads and offers an emerge cast, it
// takes it, counting each. While its player holds an Emerge card and
// controls a creature, it casts a ritual whenever offered.
func setsEmergeProbe(base Policy, st *setsOfferingStats) Policy {
	return PolicyFunc(func(c *PickCtx) Canon {
		a := base.Pick(c)
		if c.G == nil || c.D.Kind != DPriority {
			return a
		}
		g := c.G.E.G
		name := func(x Canon) string {
			if o, ok := c.G.GorgeOption(x); ok {
				if ob := g.Obj(o.Obj); ob != nil && ob.Face() != nil {
					return ob.Face().Name
				}
			}
			return ""
		}
		var ritual Canon
		for _, x := range c.D.Options {
			o, ok := c.G.GorgeOption(x)
			if !ok || o.Kind != "cast" {
				continue
			}
			if o.Mode == "emerged" {
				st.mu.Lock()
				st.n[name(x)]++
				st.mu.Unlock()
				return x
			}
			if setsOfferingRituals[name(x)] {
				ritual = x
			}
		}
		if ritual != 0 && setsEmergePlausible(g, state.PlayerID(c.D.Player)) {
			return ritual
		}
		return a
	})
}

// setsEmergePlausible reports whether p holds an Emerge card and controls a
// creature.
func setsEmergePlausible(g *state.Game, p state.PlayerID) bool {
	held := false
	for _, id := range g.Zone(state.ZHand, p) {
		if o := g.Obj(id); o != nil && o.Face() != nil {
			if _, ok := o.Face().KeywordParam("Emerge"); ok {
				held = true
				break
			}
		}
	}
	if !held {
		return false
	}
	for _, bid := range g.Zone(state.ZBattlefield, p) {
		if b := g.Obj(bid); b != nil && b.Controller == p && b.Face() != nil && b.Face().HasTypeWord("Creature") {
			return true
		}
	}
	return false
}

// setsEmergeDecks: two green-blue Emerge decks, one with Wretched Gryff,
// Vexing Scuttler, Elder Deep-Fiend (at flash speed) and Abundant Maw, the
// other with Mockery of Nature, Cresting Mosasaurus and Lashweed Lurker, each
// beside Channel the Suns ({3}{G}: WUBRG floating) and creatures of mana value
// 0 to 6 to sacrifice (Ornithopter's 0 reduces nothing).
var setsEmergeDecks = [2][]cardset.Entry{
	{
		{Name: "Wretched Gryff", Count: 4}, {Name: "Vexing Scuttler", Count: 4}, {Name: "Elder Deep-Fiend", Count: 3},
		{Name: "Abundant Maw", Count: 2}, {Name: "Channel the Suns", Count: 6}, {Name: "Ornithopter", Count: 2},
		{Name: "Ambush Viper", Count: 3}, {Name: "Spined Wurm", Count: 3}, {Name: "Chittering Rats", Count: 1},
		{Name: "Island", Count: 6}, {Name: "Forest", Count: 6},
	},
	{
		{Name: "Mockery of Nature", Count: 4}, {Name: "Cresting Mosasaurus", Count: 4}, {Name: "Lashweed Lurker", Count: 2},
		{Name: "Channel the Suns", Count: 4}, {Name: "Llanowar Elves", Count: 3}, {Name: "Ambush Viper", Count: 3},
		{Name: "Craw Wurm", Count: 3}, {Name: "Spined Wurm", Count: 3},
		{Name: "Forest", Count: 7}, {Name: "Island", Count: 7},
	},
}

// TestSetsEmergeLandsLower: MH3's Twisted Riddlekeeper emerges from untapped
// lands, no ritual floating the mana. gorge's potential planner prices the
// "emerged" cast since exp 281 (potentialModeBaseCostEmerged), so the
// lowered witness taps the lands and the kernel offers the cast from its
// sources (kw_emerge.go offerEmerge). Before, the cast existed under the
// oracle's surfaces only when the floating pool paid it: exp 281's xengine sweep
// and phase 2's offer counters never saw it on a lands-only board.
// Precondition: gorge's games take the emerge cast.
func TestSetsEmergeLandsLower(t *testing.T) {
	t.Parallel()
	st := &setsOfferingStats{n: map[string]int{}}
	pol := func(seed uint64) Policy { return setsEmergeProbe(castFirstPolicy(seed), st) }
	if div := lockstepRunPolicy(t, "setsemergemh3", setsEmergeMH3Decks, 200, true, nil, nil, pol); div != 0 {
		return // each divergence is already a test error
	}
	t.Logf("emerge casts taken: %v", st.n)
	if st.n["Twisted Riddlekeeper"] < 5 {
		t.Errorf("Twisted Riddlekeeper: %d emerge casts from lands, want at least 5", st.n["Twisted Riddlekeeper"])
	}
}

// setsEmergeMH3Decks: Twisted Riddlekeeper ({5}{C}{U} emerge) beside Wastes
// for its {C}, Islands, and creatures of mana value 0 to 6 to sacrifice; no
// ritual, so every emerge is paid from the lands.
var setsEmergeMH3Decks = [2][]cardset.Entry{
	{
		{Name: "Twisted Riddlekeeper", Count: 6}, {Name: "Hill Giant", Count: 4}, {Name: "Craw Wurm", Count: 3},
		{Name: "Grizzly Bears", Count: 4}, {Name: "Ornithopter", Count: 2}, {Name: "Llanowar Elves", Count: 3},
		{Name: "Wastes", Count: 6}, {Name: "Island", Count: 8}, {Name: "Forest", Count: 4},
	},
	{
		{Name: "Twisted Riddlekeeper", Count: 6}, {Name: "Spined Wurm", Count: 4}, {Name: "Hill Giant", Count: 4},
		{Name: "Grizzly Bears", Count: 4}, {Name: "Llanowar Elves", Count: 2},
		{Name: "Wastes", Count: 6}, {Name: "Island", Count: 8}, {Name: "Forest", Count: 6},
	},
}
