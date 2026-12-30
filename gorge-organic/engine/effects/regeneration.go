package effects

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// ReplaceUmbraArmor applies umbra armor (CR 702.90): if the permanent that
// would be destroyed wears an Aura with umbra armor, instead remove all
// damage from it and destroy that Aura. Consulted at every destruction
// choke point AFTER ReplaceDestruction — a bearer with both a regeneration
// shield and an umbra Aura spends the shield first (the deterministic
// stand-in for CR 616.1's controller choice). Umbra armor is NOT
// regeneration: it is never blocked by CantRegenerate/
// RegenerationDisallowed, and it applies even when the destroyer carries
// NoRegen$ True. Unlike the shield it is one-shot: the Aura itself is the
// charge, and once it is in the graveyard the next destruction is ordinary.
// The bearer is neither tapped nor removed from combat (CR 702.90 names only
// the two clauses), and the Aura's own destruction is part of the
// replacement, not a new replaceable one — no Indestructible or shield
// consultation for the Aura.
//
// With several such Auras the bearer's controller chooses the one destroyed
// (CR 616.1); pick is that choice, or 0 for the first attached.
func ReplaceUmbraArmor(h Host, id, pick state.ObjID) bool {
	if pick == 0 {
		pick = firstAura(h.UmbraArmorAuras(id))
	}
	return replaceUmbraArmor(h, id, pick)
}

func firstAura(auras []state.ObjID) state.ObjID {
	if len(auras) == 0 {
		return 0
	}
	return auras[0]
}

// UmbraChoiceOwed returns what the controller of bearer id chooses among if it
// would be destroyed: its umbra Auras and, for a destruction that is the result
// of an effect (byEffect, CR 122.1c), its shield counter, named by the bearer
// itself and listed first. Two or more, and no replacement consulted before
// them (a destroy line, a regeneration shield) takes the destruction. Otherwise
// nil.
func UmbraChoiceOwed(h Host, id state.ObjID, regenerable, byEffect bool) []state.ObjID {
	o := h.Game().Obj(id)
	if o == nil || o.Zone != state.ZBattlefield {
		return nil
	}
	auras := h.UmbraArmorAuras(id)
	if byEffect && len(auras) > 0 && o.Counter("SHIELD") > 0 {
		auras = append([]state.ObjID{id}, auras...)
	}
	if len(auras) < 2 ||
		regenerable && o.Counter("Shield") > 0 && !h.RestrictionApplies("CantRegenerate", id) ||
		h.DestroyLineApplies(id, regenerable) {
		return nil
	}
	return auras
}

// UmbraDecision is the choice of what saves bearer: the umbra Aura destroyed in
// its place, or its shield counter (the option naming bearer itself).
func UmbraDecision(h Host, bearer state.ObjID, auras []state.ObjID) *decision.Decision {
	g := h.Game()
	p := g.Obj(bearer).Controller
	d := &decision.Decision{Player: p, Kind: decision.KChoose, Min: 1, Max: 1,
		Source: bearer, ResumeKind: "umbra_armor",
		Prompt: "Choose the Aura with umbra armor to destroy instead"}
	for i, id := range auras {
		name := "an Aura"
		if o := g.Obj(id); o != nil && o.Face() != nil {
			name = o.Face().Name
		}
		if id == bearer {
			name = "Remove a shield counter"
			d.Prompt = "Choose what is lost instead: a shield counter or an Aura with umbra armor"
		}
		d.Options = append(d.Options, decision.Option{Index: i,
			Kind: "counter_pick", Label: name, Obj: id, Player: p})
	}
	return d
}

// chooseUmbraAuras asks, for each victim of a destroy that owes the choice,
// which umbra Aura is destroyed, or its shield counter spent (the victim's own
// ID). All are asked before anything is destroyed,
// the active player's permanents first (CR 101.4).
func chooseUmbraAuras(h Host, victims []state.ObjID, regenerable bool) map[state.ObjID]state.ObjID {
	g := h.Game()
	var picks map[state.ObjID]state.ObjID
	p := g.Active
	for range g.AliveFrom(0) {
		for _, id := range victims {
			if o := g.Obj(id); o == nil || o.Controller != p {
				continue
			}
			auras := UmbraChoiceOwed(h, id, regenerable, true)
			if auras == nil {
				continue
			}
			if ans, ok := AskTape(h, UmbraDecision(h, id, auras)); ok && len(ans) == 1 {
				if picks == nil {
					picks = map[state.ObjID]state.ObjID{}
				}
				picks[id] = ans[0].Obj
			}
		}
		p = g.NextAlive(p)
	}
	return picks
}

// replaceUmbraArmor is ReplaceUmbraArmor with the Aura chosen by the caller.
// A simultaneous destroy batch reads the Aura before its first move, so the
// bearer is saved even when the Aura is itself a victim; the zone check below
// keeps that Aura from being moved twice (CR 702.89a: the same as destroying it
// once).
func replaceUmbraArmor(h Host, id, aura state.ObjID) bool {
	if aura == 0 {
		return false
	}
	o := h.Game().Obj(id)
	if o == nil || o.Zone != state.ZBattlefield {
		return false
	}
	// (a) remove all damage from the bearer, plus the deathtouch mark — at
	// zero damage with no mark the lethal-damage SBA cannot re-kill it.
	if o.Damage > 0 {
		h.Emit(events.Event{Kind: events.Damage, Obj: id, Amount: -o.Damage})
	}
	if n := o.Counter("Deathtouched"); n > 0 {
		h.Emit(events.Event{Kind: events.CounterChange, Obj: id, Counter: "Deathtouched", Amount: -n})
	}
	// (b) destroy this Aura instead (CR 702.90). A plain MoveZone with the
	// same "destroyed" text every destruction path emits. An Aura that an
	// earlier batch member already moved is not moved again.
	if a := h.Game().Obj(aura); a != nil && a.Zone == state.ZBattlefield {
		h.Emit(events.Event{Kind: events.MoveZone, Obj: aura,
			From: state.ZBattlefield, To: state.ZGraveyard, Text: "destroyed"})
	}
	return true
}

// umbraBatchAuras reads every victim's umbra Aura before a simultaneous
// destroy batch's first move. A destroy batch destroys the Aura and the
// creature it enchants at the same time; CR 702.89a still saves the creature,
// and the Aura is destroyed once rather than twice. Without the pre-read, the
// answer would depend on whether the Aura came first in the victim order (the
// Relic Crush repro).
func umbraBatchAuras(h Host, victims []state.ObjID) map[state.ObjID][]state.ObjID {
	if len(victims) < 2 {
		return nil
	}
	var out map[state.ObjID][]state.ObjID
	for _, id := range victims {
		if auras := h.UmbraArmorAuras(id); len(auras) != 0 {
			if out == nil {
				out = make(map[state.ObjID][]state.ObjID, len(victims))
			}
			out[id] = auras
		}
	}
	return out
}

// ReplaceShieldCounter applies CR 122.1c's destruction half: "If this
// permanent would be destroyed as the result of an effect, instead remove a
// shield counter from it." Consulted by the Destroy effects only
// (a state-based destruction is no effect's result), after the Indestructible
// skip and the regeneration shield -- the deterministic stand-in for CR 616.1's
// controller choice: the this-turn regeneration shield is spent before the
// lasting counter. Beside umbra armor the controller chooses
// (UmbraChoiceOwed): pick is that choice, the permanent itself for the counter,
// an Aura for umbra armor, 0 when none was posed. NoRegen$ does not gate it: it is not
// regeneration. The counter kind is "SHIELD", never the engine's "Shield"
// regeneration marker.
func ReplaceShieldCounter(h Host, id, pick state.ObjID) bool {
	o := h.Game().Obj(id)
	if pick != 0 && pick != id || o == nil || o.Zone != state.ZBattlefield || o.Counter("SHIELD") <= 0 {
		return false
	}
	h.Emit(events.Event{Kind: events.CounterChange, Obj: id, Counter: "SHIELD", Amount: -1})
	return true
}

// ReplaceDestroyLine offers a destruction to the R:Event$ Destroy lines, before
// the shield-like replacements below: the same deterministic stand-in for CR
// 616.1's controller choice they use among themselves. regenerable is false for
// a destruction that can't be regenerated from, which a Regeneration$ line
// doesn't apply to.
func ReplaceDestroyLine(h Host, id state.ObjID, regenerable bool) bool {
	ev := events.Event{Kind: events.DestroyProposal, Obj: id}
	if regenerable {
		ev.Amount = 1
	}
	return h.ActionReplaced(ev)
}

// effRegeneration is the body of a "would be destroyed, regenerate it" line: the
// regeneration itself (CR 701.19a), with no shield involved.
func effRegeneration(h Host, c *Ctx, sa *cards.SA) {
	for _, t := range Defined(h, c, sa) {
		if o := h.Game().Obj(t.Obj); !t.IsPlayer && o != nil && o.Zone == state.ZBattlefield {
			regenerate(h, o)
		}
	}
}

// ReplaceDestruction consumes one regeneration shield (CR 701.16). Call only
// for regenerable destruction, after checking indestructible and NoRegen,
// never for other zone moves.
// Shield is the engine's regeneration marker, not the shield-counter mechanic.
func ReplaceDestruction(h Host, id state.ObjID) bool {
	o := h.Game().Obj(id)
	if o == nil || o.Zone != state.ZBattlefield || o.Counter("Shield") <= 0 {
		return false
	}
	// An Effect-registered CantRegenerate restriction (Incinerate)
	// forbids regeneration outright, so even a shield in place is never
	// consumed. This is the single choke point every destruction path
	// (effDestroy, effDestroyAll and engine/rules/sba.go's lethal-damage sweep) funnels
	// through, so one check covers all of them rather than a bespoke per-caller
	// guard that a future destructor could quietly miss.
	if h.RestrictionApplies("CantRegenerate", id) {
		return false
	}
	h.Emit(events.Event{Kind: events.CounterChange, Obj: id, Counter: "Shield", Amount: -1})
	regenerate(h, o)
	return true
}

// regenerate heals o, taps it and removes it from combat (CR 701.19a).
func regenerate(h Host, o *state.Object) {
	id := o.ID
	if o.Damage > 0 {
		h.Emit(events.Event{Kind: events.Damage, Obj: id, Amount: -o.Damage})
	}
	if n := o.Counter("Deathtouched"); n > 0 {
		h.Emit(events.Event{Kind: events.CounterChange, Obj: id, Counter: "Deathtouched", Amount: -n})
	}
	if !o.Tapped {
		// The regenerated permanent's controller taps it (CR 701.19a; Forge
		// RegenerationEffect passes the card's controller as the tapper).
		h.EmitTap(id, o.Controller, false)
	}
	h.Emit(events.Event{Kind: events.EndCombatReset, Obj: id, Text: events.RegeneratedNotice})
}
