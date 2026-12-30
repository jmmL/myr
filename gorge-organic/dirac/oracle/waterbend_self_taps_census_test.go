package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// The pair-328 fixture exists for the waterbend announcement at decision 484:
// Great Divide Guide's granted {T} on Compassionate Healer fires the Healer's
// own Taps watcher, which gorge's census cannot price, so the announcement
// offers Done. The game goes on past decision 542, where six delayed programs
// were once the most the kernel held and it stopped.
func TestWaterbendSelfTapsWatcherCensusPlaysOn(t *testing.T) {
	t.Parallel()
	res := replayReproRes(t, synthReg(t), cardsettest.Synth(t, "std-tla"), "waterbend_self_taps_watcher_census", false)
	if res.Stall != "" || res.Decisions <= 542 {
		t.Fatalf("stall %q at %d decisions, want none, past 542", res.Stall, res.Decisions)
	}
}
