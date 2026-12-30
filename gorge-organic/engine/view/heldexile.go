package view

import (
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
)

// holdsExiled reports whether face f keeps hold of the cards it exiles: they come back
// when it leaves (Banishing Light), or it reads them later (Ugin's Labyrinth). Cards a
// permanent only sent to exile (Boggart Trawler's graveyard) are not its to show.
func holdsExiled(f *cards.Face) bool {
	if f == nil {
		return false
	}
	holds := func(text string) bool {
		return strings.Contains(text, "UntilHostLeavesPlay") || strings.Contains(text, "ExiledWith") || strings.Contains(text, "ExiledCards")
	}
	inParams := func(params map[string]string) bool {
		for _, v := range params {
			if holds(v) {
				return true
			}
		}
		return false
	}
	if inParams(f.SVars) || slices.ContainsFunc(f.Keywords, holds) ||
		slices.ContainsFunc(f.Triggers, func(t cards.Trigger) bool { return inParams(t.Params) }) ||
		slices.ContainsFunc(f.Statics, func(s cards.Static) bool { return inParams(s.Params) }) ||
		slices.ContainsFunc(f.Repls, func(r cards.Repl) bool { return inParams(r.Params) }) {
		return true
	}
	return slices.ContainsFunc(f.Abilities, func(sa *cards.SA) bool {
		for ; sa != nil; sa = sa.Sub {
			if inParams(sa.Params) {
				return true
			}
		}
		return false
	})
}
