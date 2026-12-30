package oracle

import (
	"math/rand/v2"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kgen"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/state"
)

// supportCopyDeck puts support on a trigger (Aerie Auxiliary, Expedition
// Raptor) and on a spell (Shoulder to Shoulder) beside cards that copy it with
// new targets (Echo, Strionic Resonator, Twincast) or change its target (Bolt
// Bend).
var supportCopyDeck = []cardset.Entry{
	{Name: "Aerie Auxiliary", Count: 6}, {Name: "Expedition Raptor", Count: 3}, {Name: "Shoulder to Shoulder", Count: 2},
	{Name: "Echo, Perceptive Prodigy", Count: 4}, {Name: "Strionic Resonator", Count: 3}, {Name: "Twincast", Count: 2},
	{Name: "Bolt Bend", Count: 3}, {Name: "Plains", Count: 7}, {Name: "Island", Count: 6}, {Name: "Mountain", Count: 4},
}

// TestSupportCopyRedirectLockstep: support's creatures are targets (CR
// 701.41a), so a copy may choose new ones (CR 707.10c) and an effect may change
// one (CR 115.7a). Both engines must pose the same choices.
func TestSupportCopyRedirectLockstep(t *testing.T) {
	t.Parallel()
	cardsDir := corpusDirOrSkip(t)
	var names []string
	for _, e := range supportCopyDeck {
		names = append(names, e.Name)
	}
	pd, err := kgen.SynthUnionTable(names, cardsDir, "supportcopy")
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
		for _, e := range supportCopyDeck {
			c, ok := reg.Lookup(e.Name)
			if !ok {
				t.Fatalf("%s not in the corpus", e.Name)
			}
			for range e.Count {
				decks[s] = append(decks[s], c)
			}
		}
	}
	tbl, _, _, err := set.Matchup(supportCopyDeck, supportCopyDeck)
	if err != nil {
		t.Fatal(err)
	}
	var st copyabStats
	redirects := 0
	for seed := uint64(1); seed <= 24; seed++ {
		cfg := Config{GorgeAutopaySurface: seed%2 == 0}
		m, err := NewMatchup(reg, [2]string{"supportcopy-a", "supportcopy-b"}, decks, 1)
		if err != nil {
			t.Fatal(err)
		}
		k, err := SetSide(set, tbl, cfg)(m, seed)
		if err != nil {
			t.Fatal(err)
		}
		probe := &copyabProbe{st: &st, base: RandomPolicy(seed), r: rand.New(rand.NewPCG(seed, 0x73757070)), seen: map[state.ObjID]bool{}}
		res := Lockstep(m, seed, k, PolicyFunc(func(c *PickCtx) Canon {
			if d := c.G.E.Pending(); d != nil && d.ResumeSA != nil && d.ResumeSA.API == "ChangeTargets" {
				redirects++
			}
			return probe.pick(c)
		}), RunConfig{Config: cfg, MaxDecisions: 2000, MaxTurns: 20})
		CloseSide(k)
		if d := res.Div; d != nil {
			t.Fatalf("seed %d: diverged at decision %d: %s %s %v %s\nref %v\nker %v", seed, d.At, d.What, d.Field, d.Diff, d.Detail, d.RefOptions, d.KerOptions)
		}
	}
	t.Logf("%+v, %d redirects", st, redirects)
	if st.triggered < 5 || st.retargeted < 5 || redirects < 3 {
		t.Errorf("%d trigger copies, %d new targets, %d redirects; want at least 5, 5 and 3", st.triggered, st.retargeted, redirects)
	}
}
