package rules

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// replacementMatchesDestroy is an R:Event$ Destroy line against a destruction
// proposal: ValidCard$ names the permanent, and a Regeneration$ line needs a
// permanent that can be regenerated, which excludes a NoRegen$ destruction, a
// CantRegenerate restriction and a creature with no toughness left (as Forge's
// ReplaceDestroy reads it).
func (e *Engine) replacementMatchesDestroy(r cards.Repl, source state.ObjID, ev events.Event, you state.PlayerID, remembered []state.ObjID) bool {
	if ev.Kind != events.DestroyProposal {
		return false
	}
	if v, ok := r.Param(cards.PKValidCard); ok && !e.matchesSpec(v, ev.Obj, e.rememberedSpecContext(you, source, remembered)) {
		return false
	}
	if _, ok := r.Param(cards.PKRegeneration); ok {
		if ev.Amount != 1 || e.RestrictionApplies("CantRegenerate", ev.Obj) {
			return false
		}
		if e.IsCreature(ev.Obj) && e.Toughness(ev.Obj) <= 0 {
			return false
		}
	}
	return true
}

// DestroyLineApplies implements effects.Host: the collection
// applyReplacements makes for a destruction proposal, without applying it.
func (e *Engine) DestroyLineApplies(id state.ObjID, regenerable bool) bool {
	ev := events.Event{Kind: events.DestroyProposal, Obj: id}
	if regenerable {
		ev.Amount = 1
	}
	if e.effectReplacementsPossible() {
		ceL := e.active()
		for i := range ceL {
			ce := &ceL[i]
			if ce.ReplacementEvent != "Destroy" {
				continue
			}
			if with := replacementBodySA(ce.ReplacementBody); with != nil {
				r := cards.Repl{Event: ce.ReplacementEvent, Params: ce.ReplacementParams, With: with}
				cc := chosenCapture{ids: ce.Chosen, bound: ce.ChosenBound}
				if e.replacementMatchesEffectCreatedByCap(r, ce.Source, ev, ce.Remembered, ce.RememberedPlayers, ce.Controller, cc) {
					return true
				}
			}
		}
	}
	found := false
	e.forEachReplacementSourceFor(replEventBits[cards.ReplDestroy], func(src state.ObjID) {
		if f := e.replacementFace(src, ev); f != nil && !found {
			for i := range f.Repls {
				if replacementEventNameMatches(f.Repls[i].Event, "Destroy") && e.replacementMatches(f.Repls[i], src, ev) {
					found = true
				}
			}
		}
	})
	return found || len(e.grantedStaticReplacementMatches(ev, "Destroy")) != 0
}

// continueDestroyReplacements runs the first matching line's body in place of
// the destruction. CR 616.1 gives the choice among several to the permanent's
// controller; scan order is the deterministic stand-in the shield family uses,
// and no corpus body asks.
func (e *Engine) continueDestroyReplacements(ev events.Event, matches []replMatch) (events.Event, bool) {
	m := matches[0]
	if m.repl.With != nil {
		e.runReplaceWith(e.replCtx(m, ev), ev.Obj, m.repl.With, nil)
	}
	return ev, true
}
