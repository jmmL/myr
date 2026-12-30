package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

const (
	sharedEnergySrc = "Name:Energy Artifact\nManaCost:2\nTypes:Artifact\nA:AB$ Mana | Cost$ T | Produced$ C\n" +
		"A:AB$ Mana | Cost$ T PayEnergy<1> | Produced$ Any\nOracle:x\n"
	sharedIslandSrc = "Name:Island\nTypes:Basic Land Island\nOracle:({T}: Add {U}.)\n"
)

// TestSourcesShareEnergy: one {E} buys a colour from one of two artifacts, not from both (CR 118.3), so at 1 life Dismember's
// two Phyrexian pips need two {E}. At 3 life one pip is paid with life.
func TestSourcesShareEnergy(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		life, energy int32
		artifacts    int
		want         bool
	}{
		{1, 0, 2, false}, {1, 1, 2, false}, {1, 1, 3, false}, {1, 2, 2, true}, {1, 2, 1, false},
		{3, 0, 2, false}, {3, 1, 2, true}, {5, 0, 2, true},
	} {
		e, _, spell := newFixtureDeck(t, 9570, phyrexianDismemberSrc, targetSrc)
		for i := range tc.artifacts + 1 {
			src := sharedEnergySrc
			if i == 0 {
				src = sharedIslandSrc
			}
			e.G.Obj(onBoard(t, e, 0, src)).SummonSick = false
		}
		putToken(t, e, 1, targetSrc, state.ZBattlefield)
		toMain1(t, e)
		e.G.Players[0].Life = tc.life
		e.G.Players[0].AddCounter("ENERGY", tc.energy)
		e.pending = nil
		e.Advance()
		d := e.Pending()
		if d == nil || d.Kind != decision.KPriority {
			t.Fatalf("pending = %+v, want priority", d)
		}
		out, _ := e.potentialPlayVerdictShared(0, decision.Option{Kind: "cast", Obj: spell}, nil)
		if got := out.Reason != pay.ReasonInsufficient; got != tc.want {
			t.Errorf("life %d, energy %d, %d artifacts: Dismember offered %v, want %v", tc.life, tc.energy, tc.artifacts, got, tc.want)
		}
	}
}

// TestCostKeepsItsEnergy: the {E} a cost itself owes makes no mana for it (CR 601.2g-h).
func TestCostKeepsItsEnergy(t *testing.T) {
	t.Parallel()
	for energy, want := range []bool{false, false, true} {
		e, _, spell := newFixtureDeck(t, 9571, phyrexianDismemberSrc, targetSrc)
		e.G.Obj(onBoard(t, e, 0, sharedEnergySrc)).SummonSick = false
		toMain1(t, e)
		e.G.Players[0].AddCounter("ENERGY", int32(energy))
		pc := &pendingCast{player: 0, card: spell, ability: -1}
		if got := e.castWindowPays(pc, ParseCost("B PayEnergy<1>"), e.castWindowUnits(pc)); got != want {
			t.Errorf("%d energy: payable %v, want %v", energy, got, want)
		}
	}
}

// TestShortEnergyIsRefusedAtOnce: the colour bound knows that energy buys too few colours, so the walk doesn't try every order.
func TestShortEnergyIsRefusedAtOnce(t *testing.T) {
	t.Parallel()
	e, _, spell := newFixtureDeck(t, 9572, phyrexianDismemberSrc, targetSrc)
	for i := range 12 {
		src := sharedEnergySrc
		if i%2 == 0 {
			src = sharedIslandSrc
		}
		e.G.Obj(onBoard(t, e, 0, src)).SummonSick = false
	}
	toMain1(t, e)
	e.G.Players[0].AddCounter("ENERGY", 4)
	units := e.castWindowUnits(&pendingCast{player: 0, card: spell, ability: -1})
	for cost, want := range map[string]bool{"6 B B B B B": false, "6 B B B B": true} {
		ok, nodes := e.castWindowReachableAfter(cwDeadAfter, state.Mana{}, 0, ParseCost(cost), state.Mana{}, state.Mana{},
			[8]state.Mana{}, 20, nil, pipRider{}, units)
		if ok != want || !ok && nodes > 1 {
			t.Errorf("%s: payable %v after %d nodes, want %v", cost, ok, nodes, want)
		}
	}
}
