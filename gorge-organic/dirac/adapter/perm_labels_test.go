package adapter

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
)

// TestTypedPermissionLabels: a card two of Muldrotha's permissions cover is
// listed once for each, and each names its own; neither is an alternative cost.
func TestTypedPermissionLabels(t *testing.T) {
	a := map[string]int{"Muldrotha, the Gravetide": 10, "Gleaming Barrier": 14, "Forest": 6, "Island": 5, "Swamp": 5}
	b := map[string]int{"Mountain": 20, "Burst Lightning": 20}
	mh3LabelGames(t, a, b, func(g *Game) bool {
		d := g.Pending()
		if d.Kind != decision.KPriority {
			return false
		}
		seen := map[string]int{}
		for _, p := range g.board.PotentialActions(d.Player) {
			if p.Mode == "mayplay" && g.cardName(g.RefOf(p.Obj)) == "Gleaming Barrier" {
				seen[p.Label[strings.LastIndex(p.Label, " ")+1:]]++
			}
		}
		// The entries to choose from are told apart too.
		clicks := map[string]bool{}
		click := func(label string) {
			if strings.HasPrefix(label, "Gleaming Barrier") {
				if clicks[label] {
					t.Errorf("two choices read %q", label)
				}
				clicks[label] = true
			}
		}
		for _, o := range d.Options {
			if o.Mode == "mayplay" {
				click(o.Label)
			}
		}
		for _, a := range d.PaymentActions {
			if a.Cast.CastMode() == "mayplay" {
				click(a.Label)
			}
		}
		if len(seen) == 0 || seen["Barrier"] > 0 && len(seen) == 1 {
			return false
		}
		for _, o := range d.Options {
			if o.Mode == "mayplay" && o.AltCostIndex != 0 {
				t.Errorf("%+v names an alternative cost", o)
			}
		}
		if seen["(Artifact)"] > 0 && seen["(Artifact)"] == seen["(Creature)"] {
			return len(clicks) > 1
		}
		if seen["(Artifact)"] != seen["(Creature)"] && seen["(Artifact)"] > 0 && seen["(Creature)"] > 0 {
			t.Errorf("labels %v", seen)
		}
		return false
	})
}
