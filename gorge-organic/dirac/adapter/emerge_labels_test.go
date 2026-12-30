package adapter

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
)

// TestEmergeCastsAreNamed: with a Herigast, Erupting Nullkite in play, one in hand has its printed emerge {6}{R}{R} and
// the granted one, its mana cost (CR 702.119a): two casts, which both read "(mayflash)".
func TestEmergeCastsAreNamed(t *testing.T) {
	const herigast = "Herigast, Erupting Nullkite"
	deck := map[string]int{herigast: 10, "Drownyard Lurker": 8, "Mountain": 22}
	mh3LabelGames(t, deck, deck, func(g *Game) bool {
		d := g.Pending()
		if d.Kind != decision.KPriority {
			return false
		}
		seen := map[string]bool{}
		for _, o := range d.Options {
			if o.Mode == "mayflash" {
				t.Fatalf("an emerge cast named %q", o.Label)
			}
			seen[o.Label] = true
		}
		for _, pa := range d.PaymentActions {
			seen[pa.Label] = true
		}
		return seen[herigast+" (emerged)"] && seen[herigast+" (emerged, granted)"]
	})
}
