package rules

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// CR 118.3, 601.2b: Legion Leadership's {R/W} is offered as {W} beside a
// Mountain, an Island and Solar Transformer only when its controller has the
// {E} for "{T}, Pay {E}: Add one mana of any color". With no energy the
// Transformer makes only {C}, and a {W} announcement could not be paid.
func TestHybridFaceThroughEnergySourceNeedsTheEnergy(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		name   string
		energy int32
		want   []string
	}{
		{"no energy", 0, []string{"pay_R"}},
		{"one energy", 1, []string{"pay_W", "pay_R"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			reg := testutil.CorpusRegistry(t)
			e, _ := searchEngine(t, reg, "Legion Leadership", "Solar Transformer")
			transformer := searchMoveByName(t, e, "Solar Transformer", state.ZBattlefield)
			passUntilStackEmpty(t, e, 40)
			if e.G.Obj(transformer).Tapped {
				e.emit(events.Event{Kind: events.Untap, Obj: transformer})
			}
			if have := e.G.Players[0].Counter("ENERGY"); have != tc.energy {
				e.emit(events.Event{Kind: events.PlayerCounterChange, Player: 0, Counter: "ENERGY", Amount: tc.energy - have})
			}
			searchMoveByName(t, e, "Grizzly Bears", state.ZBattlefield)
			spell := searchMoveByName(t, e, "Legion Leadership", state.ZHand)
			addMana(t, e, 0, "UR")
			castCardByName(t, e, spell)
			d := e.Pending()
			var got []string
			for _, o := range d.Options {
				got = append(got, o.Kind)
			}
			slices.Sort(got)
			slices.Sort(tc.want)
			if !slices.Equal(got, tc.want) {
				t.Fatalf("hybrid options = %v (%s), want %v", got, d.Prompt, tc.want)
			}
		})
	}
}
