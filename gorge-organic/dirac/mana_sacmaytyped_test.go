package dirac

import "testing"

// TestSacrificeThatEndsAPermission: with Muldrotha and Coram a milled creature is cast through the one of the two that the player
// names. Coram sacrificed for mana leaves only Muldrotha's, and the cast no longer names it: that is no new play, so nothing asks
// for the sacrifice.
func TestSacrificeThatEndsAPermission(t *testing.T) {
	defer func(was bool) { DebugSolver = was }(DebugSolver)
	DebugSolver = true
	const tower, coram, muldrotha = "Phyrexian Tower", "Coram, the Undertaker", "Muldrotha, the Gravetide"
	sc, _, lions := aeScen(t, PlayAllConfig(), []string{tower, coram, muldrotha, "Plains", "Plains"}, "lib", "Savannah Lions")
	s := sc.s
	s.millTop(0, 1, 0)
	untapOwn(s)
	var d Decision
	s.StepInto(&d)
	casts := 0
	for _, a := range d.Options[:d.N] {
		if a.Kind() == AkCast && a.Source() == TCode(lions) {
			casts++
		}
		if s.sacSoloAct(sc.k, a) {
			t.Errorf("a sacrifice to %s is offered for its own sake", tower)
		}
	}
	if casts != 2 {
		t.Errorf("%d ways to cast the milled Lions, want Muldrotha's and Coram's: %v", casts, d.Options[:d.N])
	}
}
