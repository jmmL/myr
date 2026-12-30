package rules

import "testing"

// TestPotentialPlansPriceTwoPartKickerBesideTaps: improvise is an option the
// caster may leave unused (CR 702.126a), so a kicked cast the lands pay alone is
// planned under Inspiring Statuary ("Nonartifact spells you cast have
// improvise") as without it; one they do not pay is no plan.
func TestPotentialPlansPriceTwoPartKickerBesideTaps(t *testing.T) {
	t.Parallel()
	e := handEngine(t, corpusCard(t, "Wastescape Battlemage"))
	for _, n := range []string{"Wastes", "Forest", "Forest", "Inspiring Statuary"} {
		putOnBattlefield(t, e, 0, corpusCard(t, n))
	}
	putOnBattlefield(t, e, 1, corpusCard(t, "Grizzly Bears"))
	got := map[string]string{}
	for _, pp := range e.PotentialPaymentPlans(0) {
		if pp.Action.Kind == "cast" {
			got[pp.Action.Mode] = pp.Reason
		}
	}
	if r, ok := got["kicked1"]; !ok || r != "" {
		t.Errorf("kicked with {G}: reason %q (listed %v), want payable", r, ok)
	}
	for _, m := range []string{"kicked2", "kickedboth"} {
		if r, ok := got[m]; ok && r == "" {
			t.Errorf("mode %q is planned without a blue source", m)
		}
	}
}
