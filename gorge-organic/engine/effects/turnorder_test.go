package effects

import (
	"fmt"
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// TestEachPlayerSetsStartWithTheActivePlayer: at four seats, with seat 2's
// effect resolving on seat 1's turn, every "each player" set starts with seat 1
// (CR 101.4). A set of opponents alone still walks from the controller under both
// of its spellings, as dirac's does: CR 101.4 would start it with the active
// player too, which differs only at three seats or more. And "starting with you" rotates to the controller.
func TestEachPlayerSetsStartWithTheActivePlayer(t *testing.T) {
	h := newHost(t, 4)
	h.g.Active = 1
	c := &Ctx{Source: 7, Controller: 2}
	seats := func(ts []state.Target) (out []state.PlayerID) {
		for _, x := range ts {
			out = append(out, x.Player)
		}
		return out
	}
	for spec, want := range map[string]string{
		"Player": "[1 2 3 0]", "Opponent": "[3 0 1]", "Player.Opponent": "[3 0 1]",
	} {
		got, ok := repeatPlayers(h, c, spec)
		if !ok || fmt.Sprint(got) != want {
			t.Errorf("RepeatPlayers$ %s: %v, want %s", spec, got, want)
		}
	}
	for spec, want := range map[string]string{
		"Player": "[1 2 3 0]", "Opponent": "[3 0 1]", "NonRememberedController": "[1 2 3 0]", "NonRememberedOwner": "[1 2 3 0]",
	} {
		if got := seats(DefinedSpec(h, c, spec)); fmt.Sprint(got) != want {
			t.Errorf("Defined$ %s: %v, want %s", spec, got, want)
		}
	}
	for line, want := range map[string]string{
		"DB$ Vote | Defined$ Player | Choices$ Alpha,Beta":                  "[2 3 0 1]",
		"DB$ Vote | Defined$ Player | VoteCard$ Creature":                   "[2 3 0 1]",
		"DB$ Vote | Defined$ Player | VotePlayer$ Player":                   "[2 3 0 1]",
		"DB$ Vote | Defined$ Player | Choices$ Alpha,Beta | Secretly$ True": "[1 2 3 0]",
	} {
		h.log = nil
		effVote(h, c, sa(t, line))
		var got []state.PlayerID
		for _, ev := range h.log {
			if ev.Kind == events.Note {
				got = append(got, ev.Player)
			}
		}
		got = got[max(0, len(got)-4):] // the asks' own notes come first
		if fmt.Sprint(got) != want {
			t.Errorf("%q: votes from %v, want %s", line, got, want)
		}
	}
	for line, want := range map[string]string{
		"DB$ ChooseCard | Defined$ Player | Choices$ Creature | ControlledByPlayer$ Left":    "[1 2 3 0]",
		"DB$ ChooseCard | Defined$ Player | Choices$ Creature | StartingWith$ You":           "[2 3 0 1]", // The Horus Heresy
		"DB$ ChooseCard | Defined$ Player | ChooseEach$ Artifact | ControlledByPlayer$ Left": "[2 3 0 1]", // Grenzo's Rebuttal
	} {
		if got := chooseCardChoosers(h, c, sa(t, line)); fmt.Sprint(got) != want {
			t.Errorf("choosers of %q: %v, want %s", line, got, want)
		}
	}
}
