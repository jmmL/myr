package kgen

import (
	"maps"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
)

// selfBlink rewrites a trigger body "exile this permanent. If you do, return it
// to the battlefield" (Estrid's Invocation's upkeep trigger) from Forge's
// identity-corrected spelling, DB$ ChangeZone Defined$ Self Battlefield to
// Exile with a DB$ ChangeZone Defined$ CorrectedSelf Origin$ All return, to the
// remembered one the lowering reads: the exile remembers the card it moved and
// the return takes that card from exile. The card is a new object after its own
// exile (CR 400.7), which is what CorrectedSelf's "corrected" says; when the
// exile moved nothing there is nothing to return ("if you do"). Any other body
// is returned as it is.
func selfBlink(sa *cards.SA) *cards.SA {
	if sa == nil || sa.Sub == nil || sa.Sub.Sub != nil || sa.API != "ChangeZone" || sa.Sub.API != "ChangeZone" {
		return sa
	}
	is := func(n *cards.SA, k, v string) bool { return strings.TrimSpace(n.Params[k]) == v }
	ret := sa.Sub
	if !is(sa, "Defined", "Self") || !is(sa, "Origin", "Battlefield") || !is(sa, "Destination", "Exile") ||
		!is(ret, "Defined", "CorrectedSelf") || !is(ret, "Origin", "All") && !is(ret, "Origin", "Exile") || !is(ret, "Destination", "Battlefield") {
		return sa
	}
	if _, ok := sa.Params["RememberChanged"]; ok {
		return sa
	}
	out, back := *sa, *ret
	out.Params, back.Params = maps.Clone(sa.Params), maps.Clone(ret.Params)
	out.Params["RememberChanged"] = "True"
	back.Params["Defined"], back.Params["Origin"] = "Remembered", "Exile"
	out.Sub = &back
	return &out
}
