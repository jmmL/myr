package rules

import (
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
)

// SupportTargetAsk reports whether the pending decision asks for a Support
// ability's targets as it goes on the stack, and which ask it is
// (Decision.Seq). The oracle's replays use it for recordings made before that
// ask existed.
func (e *Engine) SupportTargetAsk() (seq uint64, ok bool) {
	d := e.Pending()
	if d == nil || d.Kind != decision.KTarget || d.ResumeKind != "" || !effects.IsPutCounter(d.ResumeSA) ||
		!effects.PutCounterOf(d.ResumeSA).Support.Present {
		return 0, false
	}
	return d.Seq, true
}
