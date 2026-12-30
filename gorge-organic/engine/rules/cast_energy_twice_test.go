package rules

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// TestEnergySpentOnManaPaysNoCost: a source that makes red mana for {E}, tapped inside the play, leaves too little of
// the {E} the play's own cost owes, and the play is reversed (CR 118.3, 601.2h, 733.1). Reiterating Bolt replicated once
// from an Island and Solar Transformer needs four {E}, and so does an ability that costs {1}{R} and three {E}.
func TestEnergySpentOnManaPaysNoCost(t *testing.T) {
	t.Parallel()
	const bolt = "Name:Energy Bolt\nManaCost:1 R\nTypes:Sorcery\nK:Replicate:PayEnergy<3>\n" +
		"A:SP$ DealDamage | ValidTgts$ Creature | NumDmg$ 3\nOracle:x\n"
	const engine = "Name:Energy Engine\nManaCost:2\nTypes:Artifact\nA:AB$ GainLife | Cost$ 1 R PayEnergy<3> | LifeAmount$ 3\nOracle:x\n"
	for _, tc := range []struct {
		kind   string
		energy int32
		want   bool
	}{{"cast", 3, false}, {"cast", 4, true}, {"ability", 3, false}, {"ability", 4, true}} {
		e, _, spell := newFixtureDeck(t, 9573, bolt, targetSrc)
		onBoard(t, e, 0, sharedIslandSrc)
		onBoard(t, e, 0, sharedEnergySrc)
		src := spell
		if tc.kind == "ability" {
			src = onBoard(t, e, 0, engine)
		}
		putToken(t, e, 1, targetSrc, state.ZBattlefield)
		toMain1(t, e)
		e.G.Players[0].AddCounter("ENERGY", tc.energy)
		e.pending = nil
		e.Advance()
		if !e.PoseUnpaid() {
			t.Fatal("no priority")
		}
		play := -1
		for _, o := range e.Pending().Options {
			if o.Obj == src && o.Kind == tc.kind && (tc.kind == "ability" || o.Mode == "replicated") {
				play = o.Index
			}
		}
		if play < 0 {
			t.Fatalf("%s not posed", tc.kind)
		}
		if err := e.SubmitUnpaid(decision.Intent{Player: 0, Seq: e.Pending().Seq, Choices: []int{play}}); err != nil {
			t.Fatal(err)
		}
		for n := 0; e.Pending().Kind != decision.KPriority; n++ {
			if n > 20 {
				t.Fatalf("still asking: %+v", e.Pending())
			}
			d := e.Pending()
			pick := d.Options[0].Index
			for _, o := range d.Options { // the source makes {R}, the one colour owed
				if o.Label == "Pay replicate once" || strings.HasPrefix(o.Label, "Pay 1 energy") {
					pick = o.Index
				}
			}
			if err := e.Submit(decision.Intent{Player: d.Player, Seq: d.Seq, Choices: []int{pick}}); err != nil {
				t.Fatal(err)
			}
		}
		if got := len(e.G.Stack) > 0; got != tc.want {
			t.Errorf("%s with %d energy: made %v, want %v", tc.kind, tc.energy, got, tc.want)
		}
		if left := e.G.Players[0].Counter("ENERGY"); left != 0 && tc.want || left < 2 && !tc.want {
			t.Errorf("%s with %d energy: %d left", tc.kind, tc.energy, left)
		}
	}
}
