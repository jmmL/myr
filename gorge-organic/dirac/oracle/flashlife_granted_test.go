package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/cards"
)

// flashLifeGrantDecks: Deep Analysis's flashback ("{1}{U}, Pay 3 life") on a
// board whose blue mana is mostly the ability Path of Annihilation grants to
// Snapping Voidcraw, which also has a {T}: Add {C}{C} of its own. Malevolent
// Rumble fills the graveyard.
var flashLifeGrantDecks = [2][]cardset.Entry{
	{
		{Name: "Deep Analysis", Count: 8}, {Name: "Path of Annihilation", Count: 6}, {Name: "Snapping Voidcraw", Count: 7},
		{Name: "Malevolent Rumble", Count: 4}, {Name: "Forest", Count: 11}, {Name: "Island", Count: 4},
	},
	{
		{Name: "Deep Analysis", Count: 8}, {Name: "Path of Annihilation", Count: 6}, {Name: "Snapping Voidcraw", Count: 7},
		{Name: "Malevolent Rumble", Count: 4}, {Name: "Forest", Count: 13}, {Name: "Island", Count: 2},
	},
}

// TestFlashLifeGrantedMana: a flashback cast with a life part whose mana only a
// granted ability makes is offered and paid as gorge does it, the granted
// source tapped before the cast. The cast used to be offered from the granted
// mana while the prefix search skipped the play (it read the cast planner's
// refusal of the life part), so the payment panicked "autopay found no plan".
func TestFlashLifeGrantedMana(t *testing.T) {
	corpusDirOrSkip(t)
	var names [2][]string
	var gd [2][]*cards.Card
	reg, err := cards.SharedCorpus(corpusDirOrSkip(t))
	if err != nil {
		t.Fatal(err)
	}
	for s, d := range flashLifeGrantDecks {
		for _, e := range d {
			names[s] = append(names[s], e.Name)
			c, ok := reg.Lookup(e.Name)
			if !ok {
				t.Fatalf("%s not in the corpus", e.Name)
			}
			for i := 0; i < e.Count; i++ {
				gd[s] = append(gd[s], c)
			}
		}
	}
	set := printedDelveSet(t, names)
	tbl, _, _, err := set.Matchup(flashLifeGrantDecks[0], flashLifeGrantDecks[1])
	if err != nil {
		t.Fatal(err)
	}
	casts, granted := 0, 0
	for seed := uint64(1); seed <= 40; seed++ {
		m, err := NewMatchup(reg, [2]string{"flashlife-a", "flashlife-b"}, gd, 1)
		if err != nil {
			t.Fatal(err)
		}
		cfg := Config{GorgeAutopaySurface: seed%2 == 0}
		k, err := SetSide(set, tbl, cfg)(m, seed)
		if err != nil {
			t.Fatal(err)
		}
		base := castFirstPolicy(seed)
		cast, taps := false, int64(0)
		pol := PolicyFunc(func(c *PickCtx) Canon {
			now := dirac.GrantManaStats.Taps.Load()
			if cast && now > taps {
				granted++
			}
			cast, taps = false, now
			if c.G != nil && c.D.Kind == DPriority {
				for _, a := range c.D.Options {
					if o, ok := c.G.GorgeOption(a); ok && o.Kind == "cast" && o.Mode == "flashback" {
						casts++
						cast = true
						return a
					}
				}
			}
			return base.Pick(c)
		})
		res := Lockstep(m, seed, k, pol, RunConfig{Config: cfg, MaxDecisions: 4000, MaxTurns: 40})
		CloseSide(k)
		if d := res.Div; d != nil {
			t.Errorf("seed %d: diverged at decision %d: %s %s %v %s\nref %v\nker %v", seed, d.At, d.What, d.Field, d.Diff, d.Detail, d.RefOptions, d.KerOptions)
		}
		if res.Stall != "" {
			t.Errorf("seed %d: the kernel stopped: %s", seed, res.Stall)
		}
	}
	t.Logf("%d flashback casts, %d paid with granted mana", casts, granted)
	if granted == 0 {
		t.Error("no flashback cast was paid with a granted ability's mana")
	}
}
