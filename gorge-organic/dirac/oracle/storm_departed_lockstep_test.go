package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kgen"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// stormDepartedDeck puts triggers that copy the spell that fired them (printed
// storm, Thousand-Year Storm) beside counterspells, two of which let the same
// card be cast again, and a copier of the trigger itself.
var stormDepartedDeck = []cardset.Entry{
	{Name: "Grapeshot", Count: 5}, {Name: "Empty the Warrens", Count: 3}, {Name: "Thousand-Year Storm", Count: 4},
	{Name: "Remand", Count: 5}, {Name: "Memory Lapse", Count: 4}, {Name: "Counterspell", Count: 3},
	{Name: "Lightning Bolt", Count: 3}, {Name: "Opt", Count: 3}, {Name: "Strionic Resonator", Count: 2},
	{Name: "Island", Count: 9}, {Name: "Mountain", Count: 9},
}

// TestStormDepartedLockstep: a trigger that copies a spell still copies it once
// the spell was countered (CR 608.2h, 702.40a), also when its card has been cast
// again meanwhile (CR 400.7). The second pass drops the kept spells, which must
// show: it proves the games reach the case.
func TestStormDepartedLockstep(t *testing.T) {
	cardsDir := corpusDirOrSkip(t)
	var names []string
	for _, e := range stormDepartedDeck {
		names = append(names, e.Name)
	}
	pd, err := kgen.SynthUnionTable(names, cardsDir, "stormdeparted")
	if err != nil {
		t.Fatal(err)
	}
	set := cardset.Raw(cardset.NewDataSet(pd))
	reg, err := cards.SharedCorpus(cardsDir)
	if err != nil {
		t.Fatal(err)
	}
	var decks [2][]*cards.Card
	for s := range decks {
		for _, e := range stormDepartedDeck {
			c, ok := reg.Lookup(e.Name)
			if !ok {
				t.Fatalf("%s not in the corpus", e.Name)
			}
			for range e.Count {
				decks[s] = append(decks[s], c)
			}
		}
	}
	tbl, _, _, err := set.Matchup(stormDepartedDeck, stormDepartedDeck)
	if err != nil {
		t.Fatal(err)
	}
	copies := 0
	play := func(seed uint64) *Divergence {
		cfg := Config{GorgeAutopaySurface: seed%2 == 0}
		m, err := NewMatchup(reg, [2]string{"stormdeparted-a", "stormdeparted-b"}, decks, 1)
		if err != nil {
			t.Fatal(err)
		}
		k, err := SetSide(set, tbl, cfg)(m, seed)
		if err != nil {
			t.Fatal(err)
		}
		defer CloseSide(k)
		base, read := RandomPolicy(seed), 0
		return Lockstep(m, seed, k, PolicyFunc(func(c *PickCtx) Canon {
			e := c.G.E
			for ; read < len(e.L.Events); read++ {
				ev := &e.L.Events[read]
				if ev.Kind != events.StackCopy {
					continue
				}
				if o := e.G.Obj(ev.Obj); o != nil && o.Zone != state.ZStack {
					copies++
				}
			}
			return base.Pick(c)
		}), RunConfig{Config: cfg, MaxDecisions: 2500, MaxTurns: 24}).Div
	}
	const seeds = 20
	for seed := uint64(1); seed <= seeds; seed++ {
		if d := play(seed); d != nil {
			t.Fatalf("seed %d: diverged at decision %d: %s %s %v %s\nref %v\nker %v", seed, d.At, d.What, d.Field, d.Diff, d.Detail, d.RefOptions, d.KerOptions)
		}
	}
	if copies == 0 {
		t.Error("no game copied a spell that had left the stack")
	}
	dirac.DebugDepartedCopySkip = true
	defer func() { dirac.DebugDepartedCopySkip = false }()
	missed := 0
	for seed := uint64(1); seed <= seeds; seed++ {
		if play(seed) != nil {
			missed++
		}
	}
	if missed < 3 {
		t.Errorf("without the kept spells %d of %d games diverge, want at least 3", missed, seeds)
	}
}
