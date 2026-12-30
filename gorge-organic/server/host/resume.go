package host

import (
	"fmt"

	"github.com/adams-shaun/gorge/bots/botpolicy"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/seat"
)

// ResumeIntents and SaveIntents let an embedder whose process can vanish keep a game: SaveIntents is told a table's
// answered intents as they change (nil once the match is over), and ResumeIntents gives them back to a table made again
// with the same seed and options. Both are nil in the arena server.
var (
	ResumeIntents func(tableSeed uint64) []decision.Intent
	SaveIntents   func(tableSeed uint64, intents []decision.Intent)
	// ResumeLegacy reports a saved game from before 25 Dec 2026, whose people were asked fewer questions (no lands tapped
	// by hand, no open damage divisions, lands tapped by the old rule). Its answers only fit a game made that way.
	ResumeLegacy func(tableSeed uint64) bool
	// ResumeOldTrample reports a saved game from before a trampler's controller was asked to divide against a sole blocker.
	ResumeOldTrample func(tableSeed uint64) bool
	// ResumePlain reports a saved game made before bots' seats could ask for the engine's switches (bots.Info.AllOptions,
	// KeepHand): it is remade without them. A game ResumeLegacy reports is one too.
	ResumePlain func(tableSeed uint64) bool
)

// replay submits saved intents before the match loop starts, with the same bookkeeping an answered decision gets. It
// stops at the first one the game refuses, and the match carries on from there.
func (r *Registry) replay(t *table, m *match, seats []seat.Seat, brd *botpolicy.Board, saved []decision.Intent) error {
	for i, in := range saved {
		if m.g.Board().Over {
			return nil
		}
		if err := m.locked(func() error {
			projectNext(m, seats, brd)
			d := m.g.Pending()
			if d == nil {
				return fmt.Errorf("no decision pending")
			}
			if in.Payment != nil || in.Announce != nil {
				m.ensurePaymentActions()
			}
			drec := d.Clone()
			before := len(m.g.Log().Events)
			if err := m.g.Submit(in); err != nil {
				return err
			}
			m.afterSubmit(before)
			m.ledgerAppend(false, false)
			m.feeds.record(drec, in)
			return r.afterBurst(t, m, before)
		}); err != nil {
			return fmt.Errorf("replay stopped at intent %d of %d: %w", i+1, len(saved), err)
		}
	}
	return nil
}
