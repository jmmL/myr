package organic

import (
	"fmt"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestSearchRowsUseTheSearchersLayout: every row encoded inside a search is read by the searching model's network, for
// both seats, so its "I started" flag must be the one of that model's input layout. Checked in the imagined games of a
// play-out search, in the look-ahead's rows and in the tree search, on the opening decisions of games that seat 1
// starts (in the others both layouts write the same flag).
func TestSearchRowsUseTheSearchersLayout(t *testing.T) {
	for _, lay := range [][2]int{{1, 1}, {2, 2}, {2, 1}, {1, 2}} {
		t.Run(fmt.Sprintf("%dv%d/playout", lay[0], lay[1]), func(t *testing.T) { readerRows(t, lay, false) })
		t.Run(fmt.Sprintf("%dv%d/tree", lay[0], lay[1]), func(t *testing.T) { readerRows(t, lay, true) })
	}
}

func readerRows(t *testing.T, lay [2]int, tree bool) {
	look202Skip(t)
	resetPanicCounts(t)
	var rows, wrong [2]int // by searching model
	var looks, lookWrong int
	looker := [2]*lookScratch{}
	runLookEnv = func(e *Env) {
		e.cfg.Inputs, e.cfg.OppInputs = lay[0], lay[1] // the same network either way: only the rows are read
		busy := false
		e.leafHook = func(i int, s *dirac.State, d *dirac.Decision) {
			sl := e.slots[0]
			if busy || s == &sl.s || sl.s.StartingPlayer() != 1 {
				return
			}
			m := sl.seatModel(sl.d.Player) // the model that is searching
			want := func(me uint8) float32 {
				if lay[m] == InputsV2 {
					return b2f(me == 1)
				}
				return b2f(me == 0)
			}
			rows[m]++
			if e.b.GloF[i*GloNF+3] != want(d.Player) {
				wrong[m]++
			}
			if tree || rows[m]%10 != 0 || lookSkip(d) {
				return
			}
			busy = true
			defer func() { busy = false }()
			if looker[m] == nil {
				looker[m] = e.newLookScratch(m)
			}
			ls := looker[m]
			e.lookValues(ls, sl, i, s, d, d.Options[:1], e.gonets[m], 1, 7, &Stats{})
			if ls.d.N >= 2 {
				looks++
				if e.b.GloF[i*GloNF+3] != want(ls.d.Player) {
					lookWrong++
				}
			}
			e.encodeAt(e.rowSlot[i], s, d, i, &Stats{}) // the look wrote over the row
		}
	}
	defer func() { runLookEnv = nil }()
	nrow := 4
	if tree {
		nrow = 0
	}
	runLook(t, lookDeals(4, 29900), 1, nrow, func(c *Config) {
		c.MaxDecisions, c.GoThreads, c.PanicStopFrac = 40, 1, -1
		if tree {
			c.Sims, c.OppModelSims = 8, 8
		} else {
			c.PlayoutDepth, c.PlayoutWorkers = 8, 1
		}
	})
	t.Logf("imagined rows %v (wrong %v), look-ahead rows %d (wrong %d)", rows, wrong, looks, lookWrong)
	if min(rows[0], rows[1]) < 50 || !tree && looks < 10 {
		t.Fatal("too few rows to check")
	}
	if wrong != [2]int{} || lookWrong > 0 {
		t.Fatal("rows written for a layout the searching model does not read")
	}
}
