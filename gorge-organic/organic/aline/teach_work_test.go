package aline

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/organic"
)

func blockAt(turn int) *TeachChoice {
	return &TeachChoice{Kind: string(decision.KBlockers), Pos: organic.TeachPos{Turn: turn}, Own: []organic.TeachMove{{Kind: dirac.AkPass}}}
}

// A first hundred deals that go badly don't drop a choice that looked good, but do one that looked little better.
func TestPoorCandidatesAreDropped(t *testing.T) {
	w := DefaultTeachWork
	for _, c := range []struct {
		g, se  float64
		n      int
		looked float64
		poor   bool
	}{{.04, .045, 100, .20, false}, {.04, .045, 100, .11, true}, {.10, .03, 200, .05, true}, {.12, .02, 300, .05, false}, {-.08, .045, 100, .50, true}} {
		if got := w.poor(c.g, c.se, c.n, c.looked); got != c.poor {
			t.Errorf("%+v: %v", c, got)
		}
	}
}

// A turn in which the person only waited is looked at when asked for, once, from its first choice.
func TestATurnOfPasses(t *testing.T) {
	pass := func(turn int, seat uint8) *TeachChoice { // on player 0's turn
		return &TeachChoice{Kind: "priority", Pos: organic.TeachPos{Turn: turn, Seat: seat}, Own: []organic.TeachMove{{Kind: dirac.AkPass}}}
	}
	all := []*TeachChoice{pass(1, 0), pass(1, 0), pass(2, 1), pass(3, 0)}
	w := DefaultTeachWork
	if n := len(w.turns(all)); n != 0 {
		t.Errorf("%d turns without Passes", n)
	}
	w.Passes = true
	if got := w.turns(all); len(got) != 2 || len(got[0]) != 1 || got[0][0] != all[0] || got[1][0] != all[3] {
		t.Errorf("%d turns: %v", len(got), got)
	}
}

// The person's turns open at their first main phase, as on the page that goes back through them.
func TestWhereTurnsOpen(t *testing.T) {
	at := func(turn int, seat uint8, step state.Step) *TeachChoice { // on player 0's turn
		return &TeachChoice{Pos: organic.TeachPos{Turn: turn, Seat: seat}, Step: step}
	}
	all := []*TeachChoice{at(1, 0, state.StepUpkeep), at(1, 0, state.StepMain1), at(1, 0, state.StepMain2), at(2, 1, state.StepMain1), at(3, 0, state.StepDraw)}
	if got := TurnsOf(all); len(got) != 2 || got[0] != all[1] || got[1] != all[4] {
		t.Errorf("turns: %v", got)
	}
	if got := InTurn(all, 1); len(got) != 2 || got[0] != all[1] || got[1] != all[2] {
		t.Errorf("turn 1: %v", got)
	}
	if got := InTurn(all, 3); len(got) != 1 {
		t.Errorf("turn 3: %v", got)
	}
	if InTurn(all, 2) != nil || InTurn(nil, 1) != nil {
		t.Error("choices in a turn that is not the person's")
	}
}

// The time given beforehand grows with the game, and never past what the search may spend.
func TestRangeOfASearch(t *testing.T) {
	w := DefaultTeachWork
	few := []*TeachChoice{blockAt(1), blockAt(1), blockAt(3)}
	if n := len(w.turns(few)); n != 2 {
		t.Fatalf("%d turns, want 2", n)
	}
	least, most := w.Range(few)
	if want := int64(2*lookAsks + settleAsks); least != want {
		t.Errorf("least %d, want %d", least, want)
	}
	if want := int64(3*lookAsks + w.Top*settleAsks*3/2); most != want {
		t.Errorf("most %d, want %d", most, want)
	}
	w.Pause = func() bool { return true }
	if _, most := w.Range(few); most != int64(2*lookAsks+w.Top*settleAsks) {
		t.Errorf("up to the pause: %d", most)
	}
	w.Pause = nil
	var many []*TeachChoice
	for i := range 200 {
		many = append(many, blockAt(i/10+1))
	}
	if _, most = w.Range(many); most != w.Asks+int64(w.Top*settleAsks*3/2) {
		t.Errorf("a long game: %d, over the limit", most)
	}
}
