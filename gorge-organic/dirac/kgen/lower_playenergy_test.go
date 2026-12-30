package kgen

import (
	"strings"
	"testing"
)

// TestAmpedRaptorLowers: the self-ETB body's "then if you cast it from your
// hand" binds into x (CastHandBound) and the Play's energy PlayCost$ rides
// the CastFree as EnergyMV (lower_casthandbound.go, lower_playenergy.go).
func TestAmpedRaptorLowers(t *testing.T) {
	c := lowerCorpusCard(t, "Amped Raptor")
	if len(c.Refusals) != 0 {
		t.Fatalf("refusals %v", c.Refusals)
	}
	ab := c.Abilities[0]
	if ab.Trigger == nil || !ab.Trigger.CastHandBound {
		t.Fatalf("the ETB trigger is not CastHandBound")
	}
	var skip, energy bool
	for _, in := range ab.Prog {
		if in.Op == "SkipIf" && in.Cond.Kind == cValue && in.Cond.A.Kind == vX {
			skip = true
		}
		if in.Op == "CastFree" && strings.Contains(in.CS, "EnergyMV") && !strings.Contains(in.CS, "Paid") {
			energy = true
		}
	}
	if !skip || !energy {
		t.Errorf("skip on x %v, energy cast %v", skip, energy)
	}
}

// TestCruelclawLowersItsDiscard: The Infamous Cruelclaw's PlayCost$
// Discard<1/Card> replaces the mana cost, so its CastFree is DiscardOne and
// not Paid; a PlayCost$ no reader knows refuses instead of being dropped.
func TestCruelclawLowersItsDiscard(t *testing.T) {
	c := lowerCorpusCard(t, "The Infamous Cruelclaw")
	if len(c.Refusals) != 0 {
		t.Fatalf("refusals %v", c.Refusals)
	}
	discard := false
	for _, in := range c.Abilities[0].Prog {
		if in.Op == "CastFree" && strings.Contains(in.CS, "DiscardOne") && !strings.Contains(in.CS, "Paid") {
			discard = true
		}
	}
	if !discard {
		t.Error("the Play is not a DiscardOne free cast")
	}
	ps := &params{m: map[string]string{"PlayCost": "Discard<2/Card>"}, used: map[string]bool{}}
	if _, err := playAltCost(ps); err == nil {
		t.Error("an unknown PlayCost$ did not refuse")
	}
}
