package oracle

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/cards"
)

// Three MH3 card pairs used to be refused before the first turn because one
// moment of a game that holds both cards is not modelled. They now play:
// Reiterating Bolt beside Solar Transformer and Archway of Innovation beside an
// emerge card are modelled in full, and so is Cursed Mirror entering as a copy
// of Corrupted Shapeshifter. No game may diverge from gorge.

// pairGames is what pairPlay's games came to.
type pairGames struct {
	clean, stopped, div int
	stop                map[string]int
	full                map[string]int // of the clean ones, the games a full pool ended
}

// pairPlay plays seeds games of decks in lockstep, on a table built from their
// own cards. A game the kernel stops for a reason other than want ("" = none)
// fails the test, and so does a divergence when report is set.
func pairPlay(t *testing.T, decks [2][]cardset.Entry, seeds uint64, want string, report bool, pol func(uint64) Policy) pairGames {
	t.Helper()
	corpusDirOrSkip(t)
	var names [2][]string
	for s, d := range decks {
		for _, e := range d {
			names[s] = append(names[s], e.Name)
		}
	}
	set := printedDelveSet(t, names)
	tbl, _, _, err := set.Matchup(decks[0], decks[1])
	if err != nil {
		t.Fatalf("the matchup is refused: %v", err)
	}
	reg, gd := pairDecks(t, decks)
	got := pairGames{stop: map[string]int{}, full: map[string]int{}}
	for seed := uint64(1); seed <= seeds; seed++ {
		m, err := NewMatchup(reg, [2]string{"pair-a", "pair-b"}, gd, 1)
		if err != nil {
			t.Fatal(err)
		}
		cfg := Config{GorgeAutopaySurface: seed%2 == 0}
		k, err := SetSide(set, tbl, cfg)(m, seed)
		if err != nil {
			t.Fatal(err)
		}
		res := Lockstep(m, seed, k, pol(seed), RunConfig{Config: cfg, MaxDecisions: 4000, MaxTurns: 40})
		CloseSide(k)
		switch {
		case res.Div != nil:
			got.div++
			if report {
				d := res.Div
				t.Errorf("seed %d: diverged at decision %d: %s %s %v %s\nref %v\nker %v", seed, d.At, d.What, d.Field, d.Diff, d.Detail, d.RefOptions, d.KerOptions)
			}
		case res.StallUnmodelled:
			got.stopped++
			why := strings.TrimPrefix(res.Stall, KernelStallPrefix)
			got.stop[why]++
			if why != want {
				t.Errorf("seed %d: the kernel stopped for %q, want %q", seed, why, want)
			}
		default:
			got.clean++
			if why, ok := strings.CutPrefix(res.Stall, KernelStallPrefix); ok {
				got.full[why]++
			}
		}
	}
	t.Logf("%d games: %d clean (%v at capacity), %d stopped %v, %d diverged", seeds, got.clean, got.full, got.stopped, got.stop, got.div)
	return got
}

// pairDecks is lockstepPool's gorge decks without its generated set.
func pairDecks(t *testing.T, decks [2][]cardset.Entry) (*cards.Registry, [2][]*cards.Card) {
	t.Helper()
	reg, err := cards.SharedCorpus(corpusDirOrSkip(t))
	if err != nil {
		t.Fatal(err)
	}
	var gd [2][]*cards.Card
	for s, d := range decks {
		for _, e := range d {
			c, ok := reg.Lookup(e.Name)
			if !ok {
				t.Fatalf("%s not in the corpus", e.Name)
			}
			for i := 0; i < e.Count; i++ {
				gd[s] = append(gd[s], c)
			}
		}
		if len(gd[s]) != 40 && len(gd[s]) != dirac.MaxDeck {
			t.Fatalf("deck %d: %d cards", s, len(gd[s]))
		}
	}
	return reg, gd
}

// energyBoltDecks: Reiterating Bolt (replicate {E}{E}{E}) beside Solar
// Transformer (any colour for {E}, and three {E} as it enters). One deck has a
// red source of its own, the other needs the Transformer's for its {R}.
var energyBoltDecks = [2][]cardset.Entry{
	{
		{Name: "Reiterating Bolt", Count: 10}, {Name: "Solar Transformer", Count: 8}, {Name: "Grizzly Bears", Count: 4},
		{Name: "Mountain", Count: 4}, {Name: "Forest", Count: 14},
	},
	{
		{Name: "Reiterating Bolt", Count: 10}, {Name: "Solar Transformer", Count: 8}, {Name: "Hill Giant", Count: 4},
		{Name: "Island", Count: 18},
	},
}

// TestEnergyReplicateBesideEnergyManaLockstep: three {E} fund a Transformer's
// {R} or the replicate payment, never both (cost_energypair.go).
func TestEnergyReplicateBesideEnergyManaLockstep(t *testing.T) {
	got := pairPlay(t, energyBoltDecks, 60, "", true, castFirstPolicy)
	if got.clean != 60 {
		t.Errorf("%d of 60 games clean", got.clean)
	}
}

// TestEnergyReplicateDoubleCountMutation: with the energy counted for both uses
// the games diverge. Not parallel: it sets a kernel debug switch.
func TestEnergyReplicateDoubleCountMutation(t *testing.T) {
	dirac.DebugEnergyKickNoHold = true
	defer func() { dirac.DebugEnergyKickNoHold = false }()
	if got := pairPlay(t, energyBoltDecks, 40, "", false, castFirstPolicy); got.div == 0 {
		t.Fatal("DebugEnergyKickNoHold: the energy double-counted, yet no divergence")
	}
}

// TestThrasherGrantNeverStopsRiddlekeeper: Party Thrasher grants convoke to
// noncreature spells cast from exile, which Twisted Riddlekeeper is not, so no
// game stops.
func TestThrasherGrantNeverStopsRiddlekeeper(t *testing.T) {
	deck := []cardset.Entry{
		{Name: "Twisted Riddlekeeper", Count: 6}, {Name: "Party Thrasher", Count: 6}, {Name: "Hill Giant", Count: 4},
		{Name: "Craw Wurm", Count: 2}, {Name: "Lightning Bolt", Count: 3}, {Name: "Wastes", Count: 6}, {Name: "Island", Count: 7}, {Name: "Mountain", Count: 6},
	}
	st := &setsOfferingStats{n: map[string]int{}}
	got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 80, "", true, func(seed uint64) Policy { return setsEmergeProbe(castFirstPolicy(seed), st) })
	if got.clean != 80 {
		t.Errorf("%d of 80 games clean", got.clean)
	}
	if st.n["Twisted Riddlekeeper"] < 5 {
		t.Errorf("%d emerge casts, want at least 5: the decks do not exercise the pair", st.n["Twisted Riddlekeeper"])
	}
}

// TestArchwayGrantPlaysTheEmergeCast: an emerge cast made while Archway of
// Innovation's improvise is live is offered at its full emerge cost, announces
// the artifacts and then the sacrifice, in lockstep.
func TestArchwayGrantPlaysTheEmergeCast(t *testing.T) {
	deck := []cardset.Entry{
		{Name: "Twisted Riddlekeeper", Count: 4}, {Name: "Archway of Innovation", Count: 4}, {Name: "Ornithopter", Count: 4},
		{Name: "Hill Giant", Count: 4}, {Name: "Craw Wurm", Count: 4}, {Name: "Wastes", Count: 6}, {Name: "Island", Count: 7}, {Name: "Mountain", Count: 4}, {Name: "Forest", Count: 3},
	}
	st := &setsOfferingStats{n: map[string]int{}}
	got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 80, "", true, func(seed uint64) Policy { return setsEmergeProbe(castFirstPolicy(seed), st) })
	if got.clean != 80 {
		t.Errorf("%d of 80 games clean", got.clean)
	}
	if st.n["Twisted Riddlekeeper"] < 5 {
		t.Errorf("%d emerge casts, want at least 5", st.n["Twisted Riddlekeeper"])
	}
}

// TestCursedMirrorCopiesTheShapeshifter: Cursed Mirror enters as a copy of
// Corrupted Shapeshifter, makes the Shapeshifter's choice itself and keeps its
// own haste under it (CR 707.9b). No game stops.
func TestCursedMirrorCopiesTheShapeshifter(t *testing.T) {
	deck := []cardset.Entry{
		{Name: "Cursed Mirror", Count: 6}, {Name: "Corrupted Shapeshifter", Count: 4}, {Name: "Hill Giant", Count: 6},
		{Name: "Grizzly Bears", Count: 6}, {Name: "Island", Count: 6}, {Name: "Mountain", Count: 7}, {Name: "Forest", Count: 5},
	}
	got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 60, "", true, castFirstPolicy)
	if got.clean != 60 {
		t.Errorf("%d of 60 games clean", got.clean)
	}
}
