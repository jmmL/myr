package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/state"
)

const energyArtifactSrc = "Name:Sun Turner\nManaCost:2\nTypes:Artifact\nA:AB$ Mana | Cost$ T | Produced$ C | SpellDescription$ x\n" +
	"A:AB$ Mana | Cost$ T PayEnergy<1> | Produced$ Any | SpellDescription$ x\nOracle:x\n"

const energyHybridSrc = "Name:Pair Bolt\nManaCost:WU WU\nTypes:Sorcery\nA:SP$ Draw | Defined$ You | NumCards$ 1\nOracle:x\n"

// TestHybridPipNeedsEnergyForEnergyMana: with {W}{U} floating and {W} announced
// for the first {W/U}, the second may be {W} only when the artifact's "{T}, Pay
// {E}: Add one mana of any color" can be paid for (CR 107.14, 601.2b).
func TestHybridPipNeedsEnergyForEnergyMana(t *testing.T) {
	t.Parallel()
	for energy, want := range []int{1, 2} {
		e, _, id := newFixtureDeck(t, 7415, energyHybridSrc, energyArtifactSrc)
		onBoard(t, e, 0, energyArtifactSrc)
		if energy > 0 {
			e.G.Players[0].Counters = append(e.G.Players[0].Counters, state.Counter{Kind: "ENERGY", N: int32(energy)})
		}
		addMana(t, e, 0, "WU")
		opt := adventureOption(t, e, id, "")
		if opt == nil {
			t.Fatalf("Pair Bolt is not offered: %+v", castOptions(t, e))
		}
		submitChoices(t, e, opt.Index)
		if d := e.Pending(); d == nil || len(d.Options) != 2 || d.Options[0].Kind != "pay_W" {
			t.Fatalf("first pip: %+v", d)
		}
		submitChoices(t, e, 0)
		if want == 1 {
			// {U} alone is left: a menu of one, or none at all
			if d := e.Pending(); d != nil && len(d.Options) > 0 && d.Options[0].Kind == "pay_W" {
				t.Errorf("no energy: {W} offered for the second pip: %+v", d.Options)
			}
			continue
		}
		if d := e.Pending(); d == nil || len(d.Options) != want {
			t.Errorf("one energy: second pip: %+v, want {W} and {U}", d)
		}
	}
}
