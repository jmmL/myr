package rules

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// A plotted spree card whose mode costs can't be paid starts to be cast and is
// taken back (CR 733.1: the game returns to the moment before the cast), so it
// is still plotted and its free cast is still offered once the mana is there.
func TestReversedPlotCastKeepsTheCardPlotted(t *testing.T) {
	t.Parallel()
	e := handEngine(t, corpusAlternativeCard(t, "Caught in the Crossfire"))
	id := e.G.Zone(state.ZHand, 0)[0]
	e.emit(events.Event{Kind: events.MoveZone, Obj: id, From: state.ZHand, To: state.ZExile})
	e.emit(events.Event{Kind: events.AlterAttribute, Obj: id, Text: "Plotted", Amount: 1})
	plotted := e.G.Obj(id).PlottedTurn
	e.beginTurn(0)
	plotDriveToStep(t, e, e.G.Turn, 0, state.StepMain1)
	castMode(t, e, id, "plot_cast") // each mode costs {1} and there is no mana
	aborted := false
	for _, ev := range e.L.Events {
		aborted = aborted || ev.Kind == events.Note && strings.HasPrefix(ev.Text, "cast aborted")
	}
	o := e.G.Obj(id)
	if !aborted || o.Zone != state.ZExile {
		t.Fatalf("precondition: the unpayable cast was not taken back (aborted=%v zone=%s)", aborted, o.Zone)
	}
	if o.PlottedTurn != plotted || plotted == 0 {
		t.Fatalf("PlottedTurn = %d after the reversal, want %d", o.PlottedTurn, plotted)
	}
	e.G.Players[0].Pool[state.MR] = 1
	if findMode(e.legalActions(0), "plot_cast") < 0 {
		t.Fatal("the free cast is no longer offered")
	}
	castMode(t, e, id, "plot_cast")
	if o := e.G.Obj(id); o.Zone != state.ZStack || o.PlottedTurn != 0 {
		t.Fatalf("the paid cast left zone=%s PlottedTurn=%d", o.Zone, o.PlottedTurn)
	}
}
