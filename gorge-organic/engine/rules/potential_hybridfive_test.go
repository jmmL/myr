package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestFiveHybridPipsPlannedFromLands: Ulalek, Fused Atrocity's
// {C/W}{C/U}{C/B}{C/R}{C/G} is paid by one land of each basic type, each pip
// taking its colour (CR 107.4e), and by no four lands.
func TestFiveHybridPipsPlannedFromLands(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	ulalek := corpusCommander(t, reg, "Ulalek, Fused Atrocity")
	lands := []string{"Plains", "Island", "Swamp", "Mountain", "Forest"}
	e, _ := colourIdentityGame(t, 12901, FormatCommander, ulalek, nil,
		corpusCommander(t, reg, lands[0]), corpusCommander(t, reg, lands[1]), corpusCommander(t, reg, lands[2]),
		corpusCommander(t, reg, lands[3]), corpusCommander(t, reg, lands[4]))
	toMain1(t, e)
	id := e.G.Zone(state.ZCommand, 0)[0]
	cost := e.castOfferBase(0, id)
	if len(cost.Hybrid) != 5 {
		t.Fatalf("%d hybrid pips, want 5", len(cost.Hybrid))
	}
	for i, n := range lands {
		if got := e.planHybridCost(0, id, cost, false, false); got.Plan != nil || got.Reason != "insufficient" {
			t.Fatalf("%d lands: %+v, want insufficient", i, got)
		}
		e.G.Obj(moveToBattlefieldByName(t, e, 0, n)).Tapped = false
	}
	if got := e.planHybridCost(0, id, cost, false, false); got.Plan == nil {
		t.Fatalf("five lands: %+v, want a plan", got)
	}
}
