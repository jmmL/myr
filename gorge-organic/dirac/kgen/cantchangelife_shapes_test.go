package kgen

import "testing"

// TestCantChangeLifeShapes: "your life total can't change" lowers as a
// CantChangeLife static on the Effect's emblem, bound to the emblem's player
// (BanYou): until the next turn for Teferi's Protection, until end of turn for
// Flare of Fortitude, whose player gets no protection (damage is still dealt,
// CR 120.3a).
func TestCantChangeLifeShapes(t *testing.T) {
	for name, next := range map[string]bool{"Teferi's Protection": true, "Flare of Fortitude": false} {
		c := lowerCorpusCard(t, name)
		if len(c.Refusals) != 0 {
			t.Fatalf("%s refused: %v", name, c.Refusals)
		}
		found := 0
		for _, e := range c.Emblems {
			for _, st := range e.Statics {
				if st.Kind != "CantChangeLife" {
					continue
				}
				found++
				if e.UntilNextTurn != next || e.UntilEOT == next {
					t.Errorf("%s: the CantChangeLife emblem's duration is wrong: %+v", name, e)
				}
				if len(st.Flags) != 1 || st.Flags[0] != "BanYou" {
					t.Errorf("%s: CantChangeLife flags %v, want [BanYou]", name, st.Flags)
				}
			}
		}
		if found != 1 {
			t.Fatalf("%s: %d CantChangeLife statics on its emblems, want 1 (emblems %+v)", name, found, c.Emblems)
		}
	}
}
