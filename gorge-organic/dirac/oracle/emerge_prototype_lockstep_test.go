package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// emergeProtoDeck holds prototype cards to emerge under Herigast, creatures of
// several mana values to sacrifice and artifacts for Frogmyr Enforcer's affinity.
var emergeProtoDeck = []cardset.Entry{
	{Name: "Frogmyr Enforcer", Count: 6}, {Name: "Combat Thresher", Count: 3}, {Name: "Phyrexian Fleshgorger", Count: 3},
	{Name: "Grizzly Bears", Count: 4}, {Name: "Hill Giant", Count: 3}, {Name: "Ornithopter", Count: 2}, {Name: "Counterspell", Count: 2},
	{Name: "Malevolent Rumble", Count: 3}, {Name: "Wastes", Count: 2}, {Name: "Island", Count: 3}, {Name: "Forest", Count: 5}, {Name: "Mountain", Count: 6},
	{Name: "Plains", Count: 5}, {Name: "Swamp", Count: 5},
}

// emergeProtoPerms are the permanents the games start with: Herigast, alone or
// beside mana the planner's census does not hold, or convoke for the artifacts.
var emergeProtoPerms = [][]string{
	{"Herigast, Erupting Nullkite", "Ornithopter"}, {"Herigast, Erupting Nullkite", "Path of Annihilation"}, {"Herigast, Erupting Nullkite", "Solar Transformer"},
	{"Herigast, Erupting Nullkite", "Chief Engineer"},
}

// emergeProtoPolicy takes a prototyped emerge cast whenever one is offered,
// counting them, and plays at random otherwise.
func emergeProtoPolicy(n *int) func(seed uint64) Policy {
	return func(seed uint64) Policy {
		rnd := RandomPolicy(seed)
		return PolicyFunc(func(c *PickCtx) Canon {
			pick := rnd.Pick(c)
			for _, o := range c.D.Options {
				if o.Kind() == ActCastFace && o.Mode() == canon.FaceCastPrototypeEmerged {
					*n++
					return o
				}
			}
			return pick
		})
	}
}

// TestEmergePrototypeLockstep: a card cast for a granted emerge cost may be
// prototyped (CR 718.3), and the cost is then its prototype cost less the
// sacrificed creature's mana value (CR 718.3b, 702.119a). Both engines offer it
// and agree on every game.
func TestEmergePrototypeLockstep(t *testing.T) {
	t.Parallel()
	n := 0
	stalls := facePlayGames(t, emergeProtoDeck, emergeProtoPerms, facePlaySeeds, emergeProtoPolicy(&n), nil)
	t.Logf("%d casts, stalls %v", n, stalls)
	if n < 10 {
		t.Errorf("%d prototyped emerge casts, want at least 10", n)
	}
}

// TestEmergePrototypeMutation: a kernel without the offer diverges. Not parallel:
// it sets a kernel debug switch.
func TestEmergePrototypeMutation(t *testing.T) {
	dirac.DebugEmergeFaceOff = true
	defer func() { dirac.DebugEmergeFaceOff = false }()
	m0, set, tbl := permMatchup(t, "face", emergeProtoDeck, emergeProtoPerms[0]...)
	for seed := uint64(1); seed <= facePlaySeeds; seed++ {
		m, cfg, n := *m0, Config{GorgeAutopaySurface: seed%2 == 0}, 0
		k, err := SetSide(set, tbl, cfg)(&m, seed)
		if err != nil {
			t.Fatal(err)
		}
		res := Lockstep(&m, seed, k, emergeProtoPolicy(&n)(seed), RunConfig{Config: cfg, MaxDecisions: 1500, MaxTurns: 14})
		CloseSide(k)
		if res.Div != nil {
			return
		}
	}
	t.Fatal("no prototyped emerge cast offered, yet no divergence")
}
