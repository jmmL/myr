package rules

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/state"
)

// departedSpellKey keys the records of the spell that ability keeps for its
// copies after the spell left the stack (state.Object.CopySource): apart from
// the spell's own id, which a new cast of the card reuses, and from the
// ability's own records. No object has an id this high.
func departedSpellKey(ability state.ObjID) state.ObjID { return ability | 1<<30 }

// keepDepartedRecords moves the records of the spell id, which has just left
// the stack, to the abilities that kept it for their copies.
func (e *Engine) keepDepartedRecords(id state.ObjID) {
	o := e.G.Obj(id)
	if o == nil || o.Card == nil {
		return
	}
	for _, a := range e.G.Stack {
		if w := e.G.Obj(a); w != nil && w.CopySource != nil && w.CopySource.ID == id && w.CopySource.ZoneGen+1 == o.ZoneGen {
			e.inheritStackRecords(id, departedSpellKey(a), true)
		}
	}
}

// inheritStackRecords gives the stack object copyID its own copy of every
// record the stack object from has. ownTargets is false when the copy's
// targets are not from's (a DefinedTarget$ copy).
func (e *Engine) inheritStackRecords(from, copyID state.ObjID, ownTargets bool) {
	// StackCopy inherits the flat targets in events.Apply; preserve the
	// cast-time declaration split too. Current legality cannot reconstruct
	// which half owned an inherited target after the board has changed.
	if stages, ok := e.fuseTargets[from]; ok && ownTargets {
		if e.fuseTargets == nil {
			e.fuseTargets = make(map[state.ObjID][][]state.Target)
		}
		cp := make([][]state.Target, len(stages))
		for i, targets := range stages {
			cp[i] = append([]state.Target(nil), targets...)
		}
		e.fuseTargets[copyID] = cp
	}
	inheritSplice(e.spliceFor, e.spliceTargets, from, copyID)
	// A charm's per-mode target groups are the same split: each mode of the
	// copy acts on its own group (CR 707.10 copies modes and targets).
	if groups, ok := e.charmTargets[from]; ok && ownTargets {
		cp := make([][]state.Target, len(groups))
		for i, targets := range groups {
			cp[i] = append([]state.Target(nil), targets...)
		}
		e.charmTargets[copyID] = cp
	}
	// CR 707.10: "If an effect of the copy refers to objects used to pay
	// its costs, it uses the objects used to pay the costs of the
	// original spell or ability" (a copied Fling deals the ORIGINAL's
	// sacrificed creature's power). The copy takes its own copy of each
	// cost-paid record the original's resolution Ctx reads (Forge
	// SpellAbility.copy shares the paid hash the same way).
	// CR 707.10: a copy copies the chain's announced targets too, each link's
	// under the copy's id. An electing copy overwrites a link as its
	// copy_targets answer arrives (finishCopyTargets).
	for line, ts := range e.castSubTargets[from] {
		e.recordCastSub(copyID, line, append([]state.Target{}, ts...))
	}
	inheritCopyRecord(e.sacrificedLKI, from, copyID)
	inheritCopyRecord(e.castExiled, from, copyID)
	inheritCopyRecord(e.castRevealed, from, copyID)
	inheritCopyRecord(e.castDiscarded, from, copyID)
	inheritCopyRecord(e.castCounterPut, from, copyID)
	inheritCopyRecord(e.castTapped, from, copyID)
	inheritCopyRecord(e.castReturned, from, copyID)
	if n, ok := e.castCountersRemoved[from]; ok {
		e.castCountersRemoved[copyID] = n
	}
	if tc, ok := e.triggerContexts[from]; ok {
		e.triggerContexts[copyID] = tc
	}
	if ef, ok := e.triggerEffectFrames[from]; ok {
		e.triggerEffectFrames[copyID] = ef
	}
	if line, ok := e.triggerLines[from]; ok {
		if e.triggerLines == nil {
			e.triggerLines = make(map[state.ObjID]cards.Trigger)
		}
		e.triggerLines[copyID] = line
		if svars, ok := e.triggerLineSVars[from]; ok {
			if e.triggerLineSVars == nil {
				e.triggerLineSVars = make(map[state.ObjID]map[string]string)
			}
			e.triggerLineSVars[copyID] = svars
		}
	}
	if lki, ok := e.triggerLKI[from]; ok {
		if e.triggerLKI == nil {
			e.triggerLKI = make(map[state.ObjID]triggerObjectLKI)
		}
		if lki.object != nil {
			cp := lki.object.CloneDeep()
			lki.object = &cp
		}
		e.triggerLKI[copyID] = lki
	}
	if link, ok := e.sourceLifelinkLKI[from]; ok {
		if e.sourceLifelinkLKI == nil {
			e.sourceLifelinkLKI = make(map[state.ObjID]bool)
		}
		e.sourceLifelinkLKI[copyID] = link
	}
	if controller, ok := e.sourceControllerLKI[from]; ok {
		if e.sourceControllerLKI == nil {
			e.sourceControllerLKI = make(map[state.ObjID]state.PlayerID)
		}
		e.sourceControllerLKI[copyID] = controller
	}
	if snap, ok := e.sourceCharLKI[from]; ok {
		e.setSourceCharLKI(copyID, snap)
	}
	if lki := e.damageSourceLKI[from]; lki != nil {
		if e.damageSourceLKI == nil {
			e.damageSourceLKI = make(map[state.ObjID]map[state.ObjID]effects.DamageSourceLKI)
		}
		e.damageSourceLKI[copyID] = cloneDamageSourceLKI(lki)
	}
}

// dropStackRecords forgets the records of the object id, which left the stack.
func (e *Engine) dropStackRecords(id state.ObjID) {
	delete(e.triggerContexts, id)
	delete(e.triggerEffectFrames, id)
	delete(e.triggerLines, id)
	delete(e.triggerLineSVars, id)
	delete(e.triggerLKI, id)
	delete(e.sacrificedLKI, id)
	delete(e.castExiled, id)
	delete(e.castRevealed, id)
	delete(e.castDiscarded, id)
	delete(e.castCounterPut, id)
	delete(e.castTapped, id)
	delete(e.castReturned, id)
	delete(e.castCountersRemoved, id)
	delete(e.fuseTargets, id)
	delete(e.spliceFor, id)
	delete(e.spliceTargets, id)
	delete(e.castSubTargets, id)
	delete(e.resolutionTargets, id)
	delete(e.tpCtlChooser, id)
	delete(e.charmTargets, id)
	delete(e.sourceLifelinkLKI, id)
	delete(e.sourceControllerLKI, id)
	delete(e.sourceCharLKI, id)
	delete(e.damageSourceLKI, id)
	delete(e.reflexiveRememberedPT, id)
}
