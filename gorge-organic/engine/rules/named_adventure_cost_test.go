package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/state"
)

// Disruptor Flute's shape: "Spells with the chosen name cost {3} more to cast."
const nameTaxSrc = "Name:Tax Flute\nManaCost:2\nTypes:Artifact\n" +
	"S:Mode$ RaiseCost | EffectZone$ Battlefield | ValidCard$ Card.NamedCard | Type$ Spell | Activator$ Player | Amount$ 3\nOracle:x\n"

const nameTaxBearSrc = "Name:Tax Bear\nManaCost:1 G\nTypes:Creature Bear\nPT:2/2\nOracle:x\n"

// TestNamedAdventureCostsMoreUnderItsOwnName: a card cast as an Adventure has
// only the Adventure's characteristics, its name among them (CR 715.3b), so a
// tax on a chosen name reaches the half that has that name and not the other
// (CR 601.2f), also while the cost is planned from the hand.
func TestNamedAdventureCostsMoreUnderItsOwnName(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		named            string
		front, adventure int
	}{{"Dusk Squire", 5, 2}, {"Grim Errand", 2, 5}, {"Tax Bear", 2, 2}} {
		e, _, id := newFixtureDeck(t, 7414, taxedAdventureSrc, nameTaxSrc, nameTaxBearSrc)
		putCreature(t, e, 0, nameTaxBearSrc)
		flute := onBoard(t, e, 0, nameTaxSrc)
		e.G.Obj(flute).ChosenName = tc.named
		for range 5 {
			onBoard(t, e, 0, plannerFaceCostSwamp)
		}
		toMain1(t, e)
		if o := e.G.Obj(id); o.Zone != state.ZHand {
			t.Fatalf("precondition: the adventurer is in %s", o.Zone)
		}
		ppPriority(t, e)
		got := map[string]int{}
		for _, a := range e.PotentialActions(0) {
			if a.Obj == id && a.Kind == "cast" {
				script, why := e.PotentialPlayScript(0, a, 1000)
				if why != "" {
					t.Fatalf("%s named, mode %q: %s", tc.named, a.Mode, why)
				}
				got[a.Mode] = len(script)
			}
		}
		if got[""] != tc.front || got["adventure_alt"] != tc.adventure {
			t.Errorf("%s named: the front taps %d lands and the Adventure %d, want %d and %d",
				tc.named, got[""], got["adventure_alt"], tc.front, tc.adventure)
		}
	}
}
