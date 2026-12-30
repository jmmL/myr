package rules

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
)

// TestPriceLockedBeforeMana: the total cost is fixed before mana abilities are activated (CR 601.2f, then 601.2g), so a
// permanent that changes it still counts when Phyrexian Tower takes it inside the play. The Tower's {B}{B} pays a {2}{B}
// spell made {1} cheaper by the creature it takes, and not a {1}{B} spell made {1} dearer. A cost with an announced X
// ("pay X life", Toxic Deluge) was priced again on the board after the sacrifice.
func TestPriceLockedBeforeMana(t *testing.T) {
	t.Parallel()
	const tower = "Name:Tower\nManaCost:no cost\nTypes:Land\nA:AB$ Mana | Cost$ T Sac<1/Creature> | Produced$ B | Amount$ 2\nOracle:x\n"
	mage := func(mode string) string {
		return "Name:Mage\nManaCost:1 R\nTypes:Creature Wizard\nPT:1/3\nS:Mode$ " + mode +
			" | ValidCard$ Instant,Sorcery | Type$ Spell | Activator$ You | Amount$ 1\nOracle:x\n"
	}
	for _, tc := range []struct {
		name, static, cost string
		want               bool
	}{
		{"cheaper, X life", "ReduceCost", "2 B PayLife<X>", true},
		{"cheaper", "ReduceCost", "2 B", true},
		{"dearer, X life", "RaiseCost", "1 B PayLife<X>", false},
		{"dearer", "RaiseCost", "1 B", false},
	} {
		mana := strings.TrimSuffix(tc.cost, " PayLife<X>")
		spellSrc := "Name:Spell\nManaCost:" + mana + "\nTypes:Sorcery\nA:SP$ GainLife | Cost$ " + tc.cost + " | LifeAmount$ 1\nSVar:X:Count$xPaid\nOracle:x\n"
		e, _, spell := newFixtureDeck(t, 9574, spellSrc, targetSrc)
		onBoard(t, e, 0, tower)
		onBoard(t, e, 0, mage(tc.static))
		toMain1(t, e)
		e.pending = nil
		e.Advance()
		if !e.PoseUnpaid() {
			t.Fatal("no priority")
		}
		play := -1
		for _, o := range e.Pending().Options {
			if o.Obj == spell && o.Kind == "cast" {
				play = o.Index
			}
		}
		if play < 0 {
			t.Fatalf("%s: not posed", tc.name)
		}
		if err := e.SubmitUnpaid(decision.Intent{Player: 0, Seq: e.Pending().Seq, Choices: []int{play}}); err != nil {
			t.Fatal(err)
		}
		for n := 0; e.Pending().Kind != decision.KPriority; n++ {
			if n > 9 {
				t.Fatalf("%s: still asking %q", tc.name, e.Pending().Prompt)
			}
			d := e.Pending() // the first answer: X=0, the Tower, the creature; then Done
			if err := e.Submit(decision.Intent{Player: d.Player, Seq: d.Seq, Choices: []int{d.Options[0].Index}}); err != nil {
				t.Fatal(err)
			}
		}
		if got := len(e.G.Stack) > 0; got != tc.want {
			t.Errorf("%s: made %v, want %v", tc.name, got, tc.want)
		}
	}
}
