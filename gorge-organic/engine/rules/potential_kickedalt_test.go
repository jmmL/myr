package rules

import "testing"

// TestPotentialPlansPriceTwoPartKicker: the and/or Kicker's per-part casts
// (kicked1, kicked2, kickedboth) are planned from the untapped lands like the
// single Kicker's kicked cast (CR 601.2b, 702.33b). Before the
// potentialModeBaseCostKickedAlt row the planner answered "shape" for each and
// a player could kick Wastescape Battlemage only from a floating pool.
func TestPotentialPlansPriceTwoPartKicker(t *testing.T) {
	t.Parallel()
	e := handEngine(t, corpusCard(t, "Wastescape Battlemage"))
	putOnBattlefield(t, e, 0, corpusCard(t, "Wastes"))
	for i := 0; i < 2; i++ {
		putOnBattlefield(t, e, 0, corpusCard(t, "Forest"))
		putOnBattlefield(t, e, 0, corpusCard(t, "Island"))
	}
	putOnBattlefield(t, e, 1, corpusCard(t, "Grizzly Bears"))
	got := map[string]string{}
	for _, pp := range e.PotentialPaymentPlans(0) {
		if pp.Action.Kind == "cast" {
			got[pp.Action.Mode] = pp.Reason
			if pp.Reason == "" && pp.Plan == nil {
				t.Errorf("mode %q payable with no plan", pp.Action.Mode)
			}
		}
	}
	for _, m := range []string{"", "kicked1", "kicked2", "kickedboth"} {
		r, ok := got[m]
		if !ok {
			t.Errorf("no potential cast in mode %q (got %v)", m, got)
		} else if r != "" {
			t.Errorf("mode %q: reason %q, want payable", m, r)
		}
	}
}
