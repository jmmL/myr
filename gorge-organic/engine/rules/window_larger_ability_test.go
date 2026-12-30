package rules

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/engine/state"
)

// TestWindowListsTheLargerAbilityWhenTheSmallOneFallsShort: a source with {G}
// and a larger {G}{G}{G}{G} ability, paying {3}{G}. The first-listed answer
// takes the larger one; a cost of {G} alone keeps the printed order.
func TestWindowListsTheLargerAbilityWhenTheSmallOneFallsShort(t *testing.T) {
	t.Parallel()
	const source = `Name:Two Sizes
ManaCost:no cost
Types:Land
A:AB$ Mana | Cost$ T | Produced$ G | SpellDescription$ Add one.
A:AB$ Mana | Cost$ T | Produced$ G | Amount$ 4 | SpellDescription$ Add four.
Oracle:x
`
	const spell = `Name:Size Lesson
ManaCost:3 G
Types:Instant
A:SP$ Draw | NumCards$ 1
Oracle:x
`
	for _, tc := range []struct {
		cost  string
		large bool
	}{{"3 G", true}, {"G", false}} {
		e := handEngine(t, card(t, spell))
		c := e.G.Zone(state.ZHand, 0)[0]
		battlePerm(t, e, 0, source)
		e.cast = &pendingCast{player: 0, card: c, from: state.ZHand, ability: -1, cost: ParseCost(tc.cost)}
		e.continueCast()
		d := e.Pending()
		if d == nil || !strings.HasPrefix(d.Prompt, "Activate mana abilities to pay") {
			t.Fatalf("want the payment window, got %+v", d)
		}
		submitIdx(t, e, d, optionByLabel(d.Options, "Activate Two Sizes for mana"))
		d = e.Pending()
		if d == nil || !strings.HasPrefix(d.Prompt, "Choose a mana ability of Two Sizes") {
			t.Fatalf("want the mana ability choice, got %+v", d)
		}
		if got := strings.Count(d.Options[0].Label, "{G}") > 1 || strings.Contains(d.Options[0].Label, "GG"); got != tc.large {
			t.Errorf("cost %s: option 0 = %q, larger first = %v", tc.cost, d.Options[0].Label, tc.large)
		}
	}
}
