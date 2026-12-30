package rules

import (
	"slices"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// Emerge, evoke, bestow and overload on a card cast from somewhere else.
//
// All are alternative costs (CR 702.119a, 702.74a, 702.103a, 702.96a), so they may
// be paid wherever the card may be cast from, unless the effect that lets it be cast is
// itself an alternative cost or "without paying its mana cost" (CR 118.9a,
// 601.2b). The cast is that permission's: its use limit, mana riders, surcharge
// and the card's later destination all apply. Nothing on the option names it:
// such a cast of a card outside the hand and the command zone is one through a
// may-play permission, or else with retrace. Two exceptions: bestow with retrace
// has its own mode (bestowRetraceMode), and a card that lets itself be cast for
// its bestow cost alone (Detective's Phoenix) adds nothing to that cost.

// elsewhereAlt is what a cast of id in mode, an alternative cost of its own, adds to
// that cost where the card now lies, and whether it rides a may-play
// permission (perm names a typed one). ok is false when nothing lets the card be
// cast for another cost there. From the hand or the command zone nothing is
// added.
func (e *Engine) elsewhereAlt(p state.PlayerID, id state.ObjID, perm, mode string) (add Cost, mayPlay, ok bool) {
	o := e.G.Obj(id)
	if o == nil || o.Face() == nil {
		return Cost{}, false, false
	}
	if o.Zone == state.ZHand || o.Zone == state.ZCommand {
		return Cost{}, false, true
	}
	if mode == altMode(altBestow) {
		defer e.openBestowProbe(id)()
		if perm != "" && !slices.ContainsFunc(e.mayPlayPermissions(p, id, true), func(off mayPlaySpellOffer) bool { return off.key == perm }) {
			return Cost{}, false, false // Muldrotha's permission for a creature spell
		}
	}
	if perm != "" {
		free, raise, hasRaise, priced := e.mayPlayPermFreeRaise(p, id, perm)
		if free || hasRaise && !priced {
			return Cost{}, false, false
		}
		return raise, true, true
	}
	plain, _, _, _, bestow := e.mayPlayKinds(p, id)
	if bestow && mode == altMode(altBestow) {
		return Cost{}, false, true
	}
	if plain && e.mayPlayPlainGrant(p, id) && !e.mayPlayFreeCast(p, id) {
		raise, hasRaise, priced := e.mayPlayRaiseCost(p, id)
		return raise, true, !hasRaise || priced
	}
	if mode == altMode(altBestow) || mode == altMode(altOverload) {
		return Cost{}, false, false
	}
	if o.Zone == state.ZGraveyard && e.hasKeywordH(id, kwhRetrace) {
		return retraceExtra(), false, true
	}
	return Cost{}, false, false
}

// altModeElsewhere reports whether mode is one elsewhereAlt applies to.
func altModeElsewhere(mode string) bool {
	switch mode {
	case altMode(altEvoke), "emerged", emergeGrantMode, altMode(altBestow), altMode(altOverload):
		return true
	}
	return false
}

// elsewhereScope is scope with the may-play permission o rides.
func (e *Engine) elsewhereScope(p state.PlayerID, o decision.Option, scope costScope) costScope {
	if base, _ := decision.KickBase(o); altModeElsewhere(base.Mode) {
		_, scope.MayPlay, _ = e.elsewhereAlt(p, o.Obj, o.MayPlayPerm, base.Mode)
	}
	return scope
}

// elsewhereHeads are the keywords whose casts offerElsewhereAlts makes.
const elsewhereHeads = phEvoke | phEmerge | phBestow | phOverload

// offerElsewhereAlts offers the evoked, emerged, bestowed and overloaded casts of
// a card outside the hand, through the permission perm names ("" for an untyped
// one, or retrace). targets is the plain cast's census: a bestowed cast targets a
// creature instead (CR 702.103a) and an overloaded one nothing (CR 702.96b).
func (w *legalWalk) offerElsewhereAlts(id state.ObjID, f *cards.Face, perm string, targets bool) {
	e, p := w.e, w.p
	offer := func(mode, label string, alt int) {
		w.out = append(w.out, decision.Option{Index: len(w.out), Kind: "cast", Obj: id, Mode: mode,
			AltCostIndex: alt, MayPlayPerm: perm, Label: "Cast " + f.Name + " (" + label + ")"})
	}
	for _, m := range [...]struct {
		head printedHeads
		alt  altCastID
	}{{phEvoke, altEvoke}, {phOverload, altOverload}, {phBestow, altBestow}} {
		if !w.printedHeads(f).has(m.head) {
			continue
		}
		row := &altCastModes[m.alt]
		add, mayPlay, ok := e.elsewhereAlt(p, id, perm, row.mode)
		if !ok {
			continue
		}
		switch m.alt {
		case altBestow:
			if !mayPlay || !e.castTargetsAvailable(p, id, bestowedAttachSA()) {
				continue // without a permission, the walk that knows the card's own offers it
			}
			if _, _, _, _, own := e.mayPlayKinds(p, id); own && perm != "" && e.G.Obj(id).Controller == p {
				// the card's own permission, which has no limit and is its owner's alone, offers this cast
				// (Detective's Phoenix under Muldrotha, not one in the opponent's graveyard under Coram)
				continue
			}
		case altEvoke:
			if !targets {
				continue
			}
		}
		scope := spellScope(row.mode)
		scope.MayPlay = mayPlay
		for i, c := range altRowCosts(e, row, id, f) {
			if total := c.Plus(add); !w.castRestrictedCost(p, id, total) && w.addCostCastable(p, id, total, scope) {
				offer(row.mode, row.mode, i)
			}
		}
	}
	if !targets && !w.printedHeads(f).has(phKicker) || !w.printedHeads(f).has(phEmerge) && !e.stackKeywordPossibleH(id, kwhEmerge) {
		return
	}
	add, mayPlay, ok := e.elsewhereAlt(p, id, perm, "emerged")
	if !ok {
		return
	}
	scope := spellScope("emerged")
	scope.MayPlay = mayPlay
	for _, mode := range [...]string{"emerged", emergeGrantMode} {
		offerKickedEmerge(w, f, decision.Option{Obj: id, Mode: mode, MayPlayPerm: perm}, add, mayPlay)
		if _, ok := e.emergeOfferCost(p, id, f, mode, func(c Cost) bool {
			return w.addCostCastable(p, id, c.Plus(add), scope)
		}); ok && targets {
			label := "emerged"
			if mode == emergeGrantMode {
				label += ", granted"
			}
			offer(mode, label, 0)
		}
	}
}
