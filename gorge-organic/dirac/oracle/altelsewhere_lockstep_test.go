package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// altElsewhereDeck holds evoke and emerge cards beside the ways to cast them
// from somewhere other than the hand.
var altElsewhereDeck = []cardset.Entry{
	{Name: "Nulldrifter", Count: 5}, {Name: "Twisted Riddlekeeper", Count: 3}, {Name: "Endurance", Count: 2},
	{Name: "Solitude", Count: 2}, {Name: "Subtlety", Count: 2}, {Name: "Herigast, Erupting Nullkite", Count: 1},
	{Name: "Abstruse Appropriation", Count: 3}, {Name: "Llanowar Elves", Count: 4}, {Name: "Serra Angel", Count: 3},
	{Name: "Eladamri, Korvecdal", Count: 1}, {Name: "Muldrotha, the Gravetide", Count: 1}, {Name: "Six", Count: 1},
	{Name: "Wastes", Count: 4}, {Name: "Forest", Count: 5}, {Name: "Mountain", Count: 4}, {Name: "Island", Count: 5},
	{Name: "Plains", Count: 4}, {Name: "Swamp", Count: 4},
}

var altElsewherePerms = [][]string{
	{"Eladamri, Korvecdal"}, {"Muldrotha, the Gravetide"}, {"Eladamri, Korvecdal", "Herigast, Erupting Nullkite"},
	{"Muldrotha, the Gravetide", "Eladamri, Korvecdal"}, {"Six"},
}

// otherCostDeck holds the cards with another way to be cast, or an additional
// cost beside a kicker: bestow, overload, a Flare's sacrifice, entwine and
// replicate, with ways to cast them from exile, the library and the graveyard.
var otherCostDeck = []cardset.Entry{
	{Name: "Nyxborn Hydra", Count: 2}, {Name: "Nyxborn Unicorn", Count: 2}, {Name: "Trickster's Elk", Count: 2}, {Name: "Indebted Spirit", Count: 2},
	{Name: "Fangs of Kalonia", Count: 2}, {Name: "Vandalblast", Count: 1},
	{Name: "Flare of Denial", Count: 1}, {Name: "Flare of Cultivation", Count: 2}, {Name: "Flare of Malice", Count: 1}, {Name: "Flare of Duplication", Count: 1},
	{Name: "Twisted Reflection", Count: 1}, {Name: "Barbed Lightning", Count: 2}, {Name: "One Dozen Eyes", Count: 1},
	{Name: "Reiterating Bolt", Count: 3}, {Name: "Consign to Memory", Count: 1}, {Name: "Train of Thought", Count: 1},
	{Name: "Glimpse the Impossible", Count: 3}, {Name: "Amped Raptor", Count: 2}, {Name: "Llanowar Elves", Count: 3}, {Name: "Annoyed Altisaur", Count: 1},
	{Name: "Urza's Incubator", Count: 1}, {Name: "Bloodsoaked Insight", Count: 1},
	{Name: "Wastes", Count: 4}, {Name: "Forest", Count: 4}, {Name: "Mountain", Count: 5}, {Name: "Island", Count: 4},
	{Name: "Plains", Count: 3}, {Name: "Swamp", Count: 4},
}

var otherCostPerms = [][]string{
	{"Laelia, the Blade Reforged", "Party Thrasher"}, {"Unstable Amulet", "Solar Transformer"}, {"Eladamri, Korvecdal", "Muldrotha, the Gravetide"},
	{"Etali, Primal Storm"}, {"Laelia, the Blade Reforged", "Solar Transformer"}, {"Six", "Vizier of the Menagerie"},
}

// TestAltElsewhereLockstep: both engines offer the same evoked and emerged casts
// of cards outside the hand, and agree on every one (CR 118.9a, 702.74a,
// 702.119a).
func TestAltElsewhereLockstep(t *testing.T) {
	t.Parallel()
	playElsewhere(t, "alt", altElsewhereDeck, altElsewherePerms, 8)
}

// TestOtherCostElsewhereLockstep: the same for bestow, overload, a card's own
// alternative cost, entwine and replicate (CR 118.8, 118.9a, 702.42a, 702.56a,
// 702.96a, 702.103a).
func TestOtherCostElsewhereLockstep(t *testing.T) {
	t.Parallel()
	cast := playElsewhere(t, "other", otherCostDeck, otherCostPerms, 10)
	bestowed, _ := canon.CastModeCode("bestowed")
	mayplay, _ := canon.CastModeCode("mayplay")
	for name, mode := range map[string]uint8{"bestowed": bestowed, "overloaded, entwined or replicated": canon.CastModeOther, "for its own alternative cost": mayplay | 1<<4} {
		if cast[mode] == 0 {
			t.Errorf("no card from elsewhere was cast %s", name)
		}
	}
}

// playElsewhere plays seeds games from each start in lockstep, with a policy
// that takes every cast of a card outside the hand in a mode of its own. It
// returns how many of each mode there were.
func playElsewhere(t *testing.T, name string, deck []cardset.Entry, perms [][]string, seeds uint64) map[uint8]int {
	t.Helper()
	byMode := map[uint8]int{}
	casts, stalls := 0, map[string]int{}
	plain, _ := canon.CastModeCode("mayplay")
	for i, perm := range perms {
		m0, set, tbl := permMatchup(t, name, deck, perm...)
		for seed := uint64(1); seed <= seeds; seed++ {
			m, cfg := *m0, Config{GorgeAutopaySurface: seed%2 == 0}
			k, err := SetSide(set, tbl, cfg)(&m, seed)
			if err != nil {
				t.Fatal(err)
			}
			rnd := RandomPolicy(seed + uint64(i)<<8)
			res := Lockstep(&m, seed, k, PolicyFunc(func(c *PickCtx) Canon {
				pick := rnd.Pick(c)
				for _, o := range c.D.Options {
					// an evoked (mode "evoked") or emerged cast of a card outside the hand
					if o.Kind() == ActCast && o.Mode() != 0 && o.Mode() != plain && kickPlayOffHand(c, o) {
						casts++
						byMode[o.Mode()]++
						return o
					}
				}
				return pick
			}), RunConfig{Config: cfg, MaxDecisions: 1500, MaxTurns: 14})
			CloseSide(k)
			if d := res.Div; d != nil {
				t.Errorf("%v seed %d: diverged at decision %d: %s %s %v %s\nref %v\nker %v\nafter %v", perm, seed, d.At, d.What, d.Field, d.Diff, d.Detail,
					d.RefOptions, d.KerOptions, actionStrings(res.Actions[max(0, len(res.Actions)-12):]))
			}
			stalls[res.Stall]++
		}
	}
	t.Logf("%d casts from elsewhere by mode %v, stalls %v", casts, byMode, stalls)
	if casts == 0 {
		t.Error("the games never cast a card from elsewhere in a mode of its own")
	}
	return byMode
}
