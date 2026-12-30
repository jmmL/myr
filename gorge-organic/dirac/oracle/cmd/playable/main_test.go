package main

import (
	"errors"
	"slices"
	"strings"
	"testing"
)

// TestSweepFindsPlantedRefusals: a card refused alone, one refused only in both decks, a pair refused in one deck, one refused
// only with a given card going first, and a table that is too large only when every card is in it.
func TestSweepFindsPlantedRefusals(t *testing.T) {
	cards := []string{"a", "b", "c", "d", "e", "f"}
	no := errors.New("no")
	for _, tc := range []struct {
		name  string
		fails func(a, b []string) bool
		want  string
		bad   int
	}{
		{"nothing", func(a, b []string) bool { return false }, "6 cards: 0 refused by themselves, 0 of 15 pairs refused; 6 cards at once in both decks: accepted", 0},
		{"a card", func(a, b []string) bool { return slices.Contains(a, "b") || slices.Contains(b, "b") }, "REFUSED b: no", 1},
		{"in both decks", func(a, b []string) bool { return slices.Contains(a, "c") && slices.Contains(b, "c") }, "REFUSED c in both decks: no", 1},
		{"in one deck", func(a, b []string) bool { return slices.Contains(a, "a") && slices.Contains(a, "d") }, "REFUSED a + d in one deck: no", 1},
		{"one going first", func(a, b []string) bool {
			return slices.Contains(a, "d") && slices.Contains(b, "a") && !slices.Contains(a, "a")
		}, "REFUSED d against a: no", 1},
		{"too many", func(a, b []string) bool { return len(b) == 6 && slices.IsSorted(a) && slices.IsSorted(b) }, "0 of 20000 random match-ups of 45 different cards each refused", 0},
		{"too many for a draft", func(a, b []string) bool { return len(a)+len(b) > 5 }, "20000 of 20000 random match-ups", 5},
	} {
		var w strings.Builder
		n := sweep(&w, cards, func(a, b []string) error {
			if tc.fails(a, b) {
				return no
			}
			return nil
		})
		if n != tc.bad || !strings.Contains(w.String(), tc.want) {
			t.Errorf("%s: %d refusals, want %d and %q:\n%s", tc.name, n, tc.bad, tc.want, w.String())
		}
	}
}
