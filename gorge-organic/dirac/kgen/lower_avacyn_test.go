package kgen

import "testing"

// TestCreationOfAvacynLowers: the face-down search remembers implicitly and
// clears, chapter II turns the exiled-with card up, chapter III's Optional$
// move asks under MayGuardMoveExw (lower_avacyn.go).
func TestCreationOfAvacynLowers(t *testing.T) {
	c := lowerCorpusCard(t, "The Creation of Avacyn")
	if len(c.Refusals) != 0 {
		t.Fatalf("refusals %v", c.Refusals)
	}
	want := [][]string{
		{"Search", "ExileFaceDown", "ClearRemembered"},
		{"ExileTurnUpExw", "SkipIf", "LoseLife"},
		{"SkipIf", "MayAsk", "ChangeZoneAll", "ChangeZoneAll"},
	}
	if len(c.Abilities) != len(want) {
		t.Fatalf("%d abilities, want %d", len(c.Abilities), len(want))
	}
	for i, w := range want {
		got := c.Abilities[i].Prog
		if len(got) != len(w) {
			t.Fatalf("ab[%d]: %d ops, want %v", i, len(got), w)
		}
		for j := range w {
			if got[j].Op != w[j] {
				t.Errorf("ab[%d] op %d = %s, want %s", i, j, got[j].Op, w[j])
			}
		}
	}
}
