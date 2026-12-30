package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// grantCostPlay plays 60 lockstep games of deck against itself, casting name
// whenever it is offered, and wants every game clean and at least one of the
// casts paid with a granted ability's mana.
func grantCostPlay(t *testing.T, name string, deck []cardset.Entry) {
	t.Helper()
	casts, granted := 0, 0
	got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 60, "", true, func(seed uint64) Policy {
		base := castFirstPolicy(seed)
		cast, taps := false, int64(0)
		return PolicyFunc(func(c *PickCtx) Canon {
			now := dirac.GrantManaStats.Taps.Load()
			if cast && now > taps {
				granted++
			}
			cast, taps = false, now
			if c.G != nil && c.D.Kind == DPriority {
				for _, a := range c.D.Options {
					if o, ok := c.G.GorgeOption(a); ok && o.Kind == "cast" {
						if ob := c.G.E.G.Obj(o.Obj); ob != nil && ob.Face() != nil && ob.Face().Name == name {
							casts++
							cast = true
							return a
						}
					}
				}
			}
			return base.Pick(c)
		})
	})
	if got.clean != 60 {
		t.Errorf("%d of 60 games clean", got.clean)
	}
	t.Logf("%d casts of %s, %d paid with granted mana", casts, name, granted)
	if granted == 0 {
		t.Errorf("no cast of %s was paid with a granted ability's mana", name)
	}
}

// TestLifeCostGrantedMana: a spell with a life part (Toxic Deluge's "pay X
// life") whose black only Path of Annihilation's Eldrazi make taps one before
// the cast. The cast was offered from that mana while the prefix search
// skipped it, and its payment panicked "autopay found no plan" (exp 298).
func TestLifeCostGrantedMana(t *testing.T) {
	grantCostPlay(t, "Toxic Deluge", []cardset.Entry{
		{Name: "Toxic Deluge", Count: 7}, {Name: "Path of Annihilation", Count: 7}, {Name: "Snapping Voidcraw", Count: 8},
		{Name: "Forest", Count: 11}, {Name: "Island", Count: 6}, {Name: "Swamp", Count: 1},
	})
}

// TestComposedShapesGrantedMana: a card played from Glimpse the Impossible's
// exile whose shape only gorge's cast planner declines -- Collective
// Resistance's escalate, Consign to Memory's replicate -- taps the granted
// source its colour needs. Both panicked "autopay found no plan".
func TestComposedShapesGrantedMana(t *testing.T) {
	for _, name := range []string{"Collective Resistance", "Consign to Memory"} {
		t.Run(name, func(t *testing.T) {
			grantCostPlay(t, name, []cardset.Entry{
				{Name: name, Count: 9}, {Name: "Glimpse the Impossible", Count: 7}, {Name: "Path of Annihilation", Count: 5},
				{Name: "Writhing Chrysalis", Count: 3}, {Name: "Forest", Count: 5}, {Name: "Mountain", Count: 11},
			})
		})
	}
}
