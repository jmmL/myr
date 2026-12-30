package adapter

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
)

// TestOverloadCastModeIsNotLabeledOffspring: canon's 4-bit cast-mode table
// maps overload (CastModeOther = 15) into the same wire slot as "offspring".
// The adapter must disambiguate it from the kernel action so Fangs of Kalonia
// offers "(overloaded)" rather than "(offspring)".
func TestOverloadCastModeIsNotLabeledOffspring(t *testing.T) {
	a := map[string]int{"Fangs of Kalonia": 8, "Forest": 24, "Llanowar Elves": 8}
	b := map[string]int{"Plains": 40}
	mh3LabelGames(t, a, b, func(g *Game) bool {
		d := g.Pending()
		if d.Kind != decision.KPriority {
			return false
		}
		sawPlain := false
		sawOverload := false
		for _, o := range d.Options {
			if o.Kind != "cast" || o.Obj == 0 || g.cardName(g.RefOf(o.Obj)) != "Fangs of Kalonia" {
				continue
			}
			if strings.Contains(strings.ToLower(o.Label), "offspring") || o.Mode == "offspring" {
				t.Fatalf("Fangs of Kalonia cast option mislabeled as offspring: %+v", o)
			}
			if o.Mode == "" {
				sawPlain = true
			}
			if o.Mode == "overloaded" {
				if o.Label != "Fangs of Kalonia (overloaded)" {
					t.Fatalf("overload label = %q, want %q", o.Label, "Fangs of Kalonia (overloaded)")
				}
				sawOverload = true
			}
		}
		// The ordinary cast is offered as a payment action (a cast the pool doesn't cover yet), not among the options.
		for i := range d.PaymentActions {
			p := &d.PaymentActions[i]
			if g.cardName(g.RefOf(p.Cast.Object)) != "Fangs of Kalonia" {
				continue
			}
			if p.Cast.Mode == "offspring" || strings.Contains(strings.ToLower(p.Label), "offspring") {
				t.Fatalf("Fangs of Kalonia payment action mislabeled as offspring: %+v", p.Cast)
			}
			if p.Cast.Mode == "" {
				sawPlain = true
			}
		}
		return sawPlain && sawOverload
	})
}
