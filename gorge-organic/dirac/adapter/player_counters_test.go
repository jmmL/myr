package adapter

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/engine/view"
)

func seatView(g *Game, viewer state.PlayerID) view.View {
	return view.Project(g.board.g, g.Chars(), viewer, g.Pending())
}

// Energy never reached the page: only poison was copied to the view.
func TestEnergyIsInBothSeatsViews(t *testing.T) {
	deck := map[string]int{"Plains": 11, "Island": 11, "Riddle Gate Gargoyle": 18}
	mh3LabelGames(t, deck, map[string]int{"Forest": 40}, func(g *Game) bool {
		n := g.s.Energy(0)
		if n == 0 {
			return false
		}
		for viewer := range 2 {
			v := seatView(g, state.PlayerID(viewer))
			if got := v.Players[0].Counters["ENERGY"]; int(got) != n {
				t.Errorf("seat %d sees %v, want %d energy", viewer, v.Players[0].Counters, n)
			}
			if len(v.Players[1].Counters) != 0 {
				t.Errorf("the other seat has none, shown %v", v.Players[1].Counters)
			}
		}
		return true
	})
}
