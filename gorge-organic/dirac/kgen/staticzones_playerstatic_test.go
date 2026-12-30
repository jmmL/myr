package kgen

import (
	"strings"
	"testing"
)

// playerStaticCarriers are the `Affected$ You` player statics the kernel
// models: Defensive Formation's "You assign combat damage of each creature
// attacking you." (engine/rules/playerkeywords.go). It lowers to one
// StatDefenderAssigns static. K'rrik's PayLifeInsteadOf:B
// (engine/rules/mana.go PayLifeInsteadOfB) lowers to one StatPayLifeBlack.
var playerStaticCarriers = []struct{ card, kind string }{
	{"Defensive Formation", "DefenderAssigns"},
	{"K'rrik, Son of Yawgmoth", "PayLifeBlack"},
}

// playerStaticRefusals are the player-keyword carriers that stay refused:
// gorge has no reader for them, so lowering them would copy a gorge gap.
var playerStaticRefusals = []struct{ card, want string }{
	{"Ballot Broker", "player static"},
	{"Brago's Representative", "player static"},
	{"Thick-Skinned Goblin", "player static"},
}

func TestStaticZonesPlayerStaticForms(t *testing.T) {
	for _, p := range playerStaticCarriers {
		name := p.card
		c := lowerNamedCard(t, name)
		if len(c.Refusals) != 0 {
			t.Errorf("%s refusals = %v, want none", name, c.Refusals)
		}
		n := 0
		for _, st := range c.Statics {
			if st.Kind == p.kind {
				n++
			}
		}
		if n != 1 {
			t.Errorf("%s lowers %d %s statics, want 1", name, n, p.kind)
		}
	}
	for _, r := range playerStaticRefusals {
		c := lowerNamedCard(t, r.card)
		hit := false
		for _, rf := range c.Refusals {
			hit = hit || strings.Contains(rf.Reason, r.want)
		}
		if !hit {
			t.Errorf("%s refusals %v: none carries %q", r.card, c.Refusals, r.want)
		}
	}
}
