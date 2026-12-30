package payexec

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
)

// Fanatic of Rhonas's two abilities, with {G} owed. A cast's window lists "Add GGGG" first when {G} would leave the cost short,
// and that is the answer; a trigger's window lists "Add G" first, and the answer takes that one (Springheart Nantuko's {1}{G}
// from Fanatic and a Forest).
func TestWindowAnswerTakesTheLargerAbilityOnlyWhereItIsListedFirst(t *testing.T) {
	t.Parallel()
	owed := decision.ManaAmount{}
	owed[4] = 1
	for _, labels := range [][]string{{"Add G", "Add GGGG"}, {"Add GGGG", "Add G"}} {
		d := &decision.Decision{}
		for i, l := range labels {
			d.Options = append(d.Options, decision.Option{Index: i, Kind: "mana", Label: l})
		}
		if i := WindowAnswer(d, owed); i != 0 {
			t.Errorf("%v: answered %q, want the first", labels, labels[i])
		}
	}
}
