package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// facePlayDeck holds Adventure and prototype cards beside the ways to cast them
// from somewhere other than the hand, and lands of every colour.
var facePlayDeck = []cardset.Entry{
	{Name: "Ondu Knotmaster", Count: 4}, {Name: "Bonecrusher Giant", Count: 3}, {Name: "Brazen Borrower", Count: 2}, {Name: "Murderous Rider", Count: 2},
	{Name: "Frogmyr Enforcer", Count: 4}, {Name: "Combat Thresher", Count: 2}, {Name: "Phyrexian Fleshgorger", Count: 2},
	{Name: "Eladamri, Korvecdal", Count: 1}, {Name: "Laelia, the Blade Reforged", Count: 1}, {Name: "Six", Count: 1}, {Name: "Party Thrasher", Count: 1},
	{Name: "Glimpse the Impossible", Count: 2}, {Name: "Bloodsoaked Insight", Count: 3}, {Name: "Unstable Amulet", Count: 1},
	{Name: "Grizzly Bears", Count: 3}, {Name: "Counterspell", Count: 1},
	{Name: "Wastes", Count: 2}, {Name: "Forest", Count: 4}, {Name: "Mountain", Count: 5}, {Name: "Island", Count: 3},
	{Name: "Plains", Count: 5}, {Name: "Swamp", Count: 5},
}

// facePlayPerms are the starting permissions permMatchup deals in turn.
var facePlayPerms = [][]string{
	{"Laelia, the Blade Reforged"}, {"Six", "Grizzly Bears"}, {"Eladamri, Korvecdal", "Vizier of the Menagerie"},
	{"Party Thrasher", "Unstable Amulet"}, {"Muldrotha, the Gravetide"}, {"Laelia, the Blade Reforged", "Vizier of the Menagerie"},
}

// facePlayTally counts the casts of an Adventure or prototype face by where the
// card lay.
type facePlayTally struct {
	hand, elsewhere int
}

// facePlayPolicy takes the cast of a face whose card is outside the hand whenever
// one is offered, half of those from hand, and plays at random otherwise.
func facePlayPolicy(seed uint64, tally *facePlayTally) Policy {
	rnd := RandomPolicy(seed)
	return PolicyFunc(func(c *PickCtx) Canon {
		pick := rnd.Pick(c)
		for _, o := range c.D.Options {
			if o.Kind() == ActCastFace && (c.Seq%2 == 0 || kickPlayOffHand(c, o)) {
				pick = o
				break
			}
		}
		if pick.Kind() == ActCastFace {
			if kickPlayOffHand(c, pick) {
				tally.elsewhere++
			} else {
				tally.hand++
			}
		}
		return pick
	})
}

// facePlayGames plays seeds games of deck from each of perms with the policy pol
// makes for a game, and reports every divergence. It returns the stalls.
func facePlayGames(t *testing.T, deck []cardset.Entry, perms [][]string, seeds uint64, pol func(seed uint64) Policy, check func(*GorgeSide, Side) *Divergence) map[string]int {
	t.Helper()
	stalls := map[string]int{}
	for i, perm := range perms {
		m0, set, tbl := permMatchup(t, "face", deck, perm...)
		for seed := uint64(1); seed <= seeds; seed++ {
			m, cfg := *m0, Config{GorgeAutopaySurface: seed%2 == 0}
			k, err := SetSide(set, tbl, cfg)(&m, seed)
			if err != nil {
				t.Fatal(err)
			}
			res := Lockstep(&m, seed, k, pol(seed+uint64(i)<<8), RunConfig{Config: cfg, MaxDecisions: 1500, MaxTurns: 14, Check: check})
			CloseSide(k)
			if d := res.Div; d != nil {
				t.Errorf("%v seed %d: diverged at decision %d: %s %s %v %s\nref %v\nker %v\nafter %v", perm, seed, d.At, d.What, d.Field, d.Diff, d.Detail,
					d.RefOptions, d.KerOptions, actionStrings(res.Actions[max(0, len(res.Actions)-12):]))
			}
			stalls[res.Stall]++
		}
	}
	return stalls
}

// TestFacesElsewhereLockstep plays decks of Adventure and prototype cards beside
// the permissions and retrace that can cast them: both engines offer the same
// faces and agree on every game.
func TestFacesElsewhereLockstep(t *testing.T) {
	t.Parallel()
	var tally facePlayTally
	stalls := facePlayGames(t, facePlayDeck, facePlayPerms, facePlaySeeds, func(seed uint64) Policy { return facePlayPolicy(seed, &tally) }, nil)
	t.Logf("%+v, stalls %v", tally, stalls)
	if tally.elsewhere == 0 || tally.hand == 0 {
		t.Errorf("the games never cast a face from outside the hand: %+v", tally)
	}
}

// faceEffectDeck holds Adventure and prototype cards beside the effects that have
// a player cast a card as they resolve: cascade, discover, free casts, a cast for
// energy, and one that bounds the spell's mana value.
var faceEffectDeck = []cardset.Entry{
	{Name: "Ondu Knotmaster", Count: 4}, {Name: "Bonecrusher Giant", Count: 3}, {Name: "Brazen Borrower", Count: 2}, {Name: "Murderous Rider", Count: 2},
	{Name: "Frogmyr Enforcer", Count: 4}, {Name: "Combat Thresher", Count: 3}, {Name: "Phyrexian Fleshgorger", Count: 2},
	{Name: "Annoyed Altisaur", Count: 2}, {Name: "Amped Raptor", Count: 4}, {Name: "Crabomination", Count: 3},
	{Name: "Etali, Primal Storm", Count: 1}, {Name: "Monstrous Vortex", Count: 1}, {Name: "Powerbalance", Count: 1},
	{Name: "Bloodbraid Elf", Count: 2}, {Name: "Geological Appraiser", Count: 2}, {Name: "Grizzly Bears", Count: 3},
	{Name: "Wastes", Count: 2}, {Name: "Forest", Count: 4}, {Name: "Mountain", Count: 5}, {Name: "Island", Count: 3},
	{Name: "Plains", Count: 5}, {Name: "Swamp", Count: 5},
}

// faceEffectPerms are the permanents the games of faceEffectDeck start with.
var faceEffectPerms = [][]string{
	{"Etali, Primal Storm"}, {"Monstrous Vortex", "Grizzly Bears"}, {"Powerbalance"}, {"Etali, Primal Storm", "Powerbalance"}, {"Vaan, Street Thief"},
}

// faceAskCopies checks that a copy of a position at the question which spell a
// cast an effect makes is poses the same question. n counts the questions.
func faceAskCopies(n *int) func(*GorgeSide, Side) *Divergence {
	return askCopies("the face question", func(s *dirac.State) bool { _, _, ok := s.FeatPlayFaceAsk(); return ok }, n)
}

// TestFacesOnResolutionLockstep plays decks of Adventure and prototype cards
// beside the effects that cast a card as they resolve: both engines ask the same
// question which spell it is, and agree on every game.
func TestFacesOnResolutionLockstep(t *testing.T) {
	t.Parallel()
	var picks [2]int
	asks := 0
	pol := func(seed uint64) Policy {
		rnd := RandomPolicy(seed)
		return PolicyFunc(func(c *PickCtx) Canon {
			pick := rnd.Pick(c)
			if c.G.E.PlayFaceAsk() {
				picks[pick.Mode()&1]++
			}
			return pick
		})
	}
	stalls := facePlayGames(t, faceEffectDeck, faceEffectPerms, facePlaySeeds, pol, faceAskCopies(&asks))
	t.Logf("%v, stalls %v, %d questions copied", picks, stalls, asks)
	if picks[0] == 0 || picks[1] == 0 || asks == 0 {
		t.Errorf("the games never chose both spells of a card an effect casts: %v", picks)
	}
}

// TestFacesOnResolutionMutation: a kernel that never offers the other face of a
// card an effect casts diverges.
func TestFacesOnResolutionMutation(t *testing.T) {
	dirac.DebugPlayFaceOff = true
	defer func() { dirac.DebugPlayFaceOff = false }()
	m0, set, tbl := permMatchup(t, "face", faceEffectDeck, "Etali, Primal Storm")
	for seed := uint64(1); seed <= facePlaySeeds; seed++ {
		m, cfg := *m0, Config{}
		k, err := SetSide(set, tbl, cfg)(&m, seed)
		if err != nil {
			t.Fatal(err)
		}
		res := Lockstep(&m, seed, k, RandomPolicy(seed), RunConfig{Config: cfg, MaxDecisions: 1500, MaxTurns: 14})
		CloseSide(k)
		if res.Div != nil {
			return
		}
	}
	t.Error("no game diverged")
}

// facePlaySeeds is how many games each starting permission plays.
const facePlaySeeds = 12
