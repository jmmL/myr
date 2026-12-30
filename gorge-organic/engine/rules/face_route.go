package rules

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

// Casting a card as its Adventure, or prototyped, by a way of casting other than
// the ordinary one from hand.
//
// The player chooses the Adventure's or the inset's characteristics as they
// cast the card, wherever they cast it from (CR 715.3, 718.3), and only the
// chosen ones decide whether the cast is legal (CR 715.3a, 718.3a). The choice
// changes the mana cost the spell has, not what the way of casting does with
// it: a permission still charges or waives it, retrace still adds its discard.
//
// Such an offer is built like a kicked one (kicked_route.go): Mode is the
// choice (decision.FaceMode) and KickRoute the way of casting beneath it.

// prototypeScope reports whether scope prices a prototyped cast.
func prototypeScope(scope costScope) bool { return scope.Prototype || scope.Mode == "prototype" }

// faceRouteFace is the face a cast in mode (a decision.FaceMode) shows the
// object with: the Adventure's, or the card's own for a prototyped cast, whose
// inset is no face. nil when the card has no such cast.
func faceRouteFace(o *state.Object, mode string) *cards.Face {
	if o == nil || o.Card == nil || o.FaceIdx != 0 || o.Face() == nil {
		return nil
	}
	if mode == "prototype" {
		if _, _, _, ok := state.PrototypeParams(o.Face()); !ok {
			return nil
		}
		return o.Face()
	}
	return adventureSpellFace(o)
}

// offerFaceRoutes offers the Adventure and the prototyped cast of o over the
// cast base describes.
func offerFaceRoutes(w *legalWalk, o *state.Object, base decision.Option) {
	for _, mode := range []string{"adventure_alt", "prototype"} {
		if f := faceRouteFace(o, mode); f != nil {
			offerFaceRoute(w, o, f, base, mode)
		}
	}
}

func offerFaceRoute(w *legalWalk, o *state.Object, f *cards.Face, base decision.Option, mode string) {
	e, p, id := w.e, w.p, o.ID
	if !w.spellTimingOK(p, id, f, w.sorcery) {
		return
	}
	scope := kickScope(base.Mode, mode)
	routes := []decision.Option{base}
	if base.Mode == "mayplay" && base.MayPlayPerm == "" {
		plain := e.mayPlayPlainGrant(p, id)
		if !plain {
			routes = routes[:0]
		}
		for i := range e.mayPlayCastAlts(p, id, plain) {
			alt := base
			alt.AltCostIndex = i + 1
			routes = append(routes, alt)
		}
	}
	// The walk's collections are filled before the object shows the other face
	// (offerCastableAsFace, castRestrictedAsFace).
	cantCast, live := w.actionStatics.get().cantCast, o.Face()
	w.costStatics.get()
	for _, r := range routes {
		cost, ok := faceRouteCost(e, p, id, r, mode)
		if !ok {
			continue
		}
		as := castAsPrinted
		if mode == "prototype" {
			as = castAsPrototype
		}
		legal := e.offerAsFace(id, f, func() bool {
			if !faceRoutePermitted(e, p, id, r) || !e.castTargetsAvailable(p, id, f.SpellAbility()) ||
				e.castRestrictedCostAs(cantCast, p, id, cost, false, castPricingPool{w: w}, as) {
				return false
			}
			credited := tapCredited(e, p, id, cost)
			if faceHasCostStatics(live) || faceHasCostStatics(f) {
				return e.offerCastableUsing(e.collectCostStatics(), p, id, &credited, scope, false, w.pricing())
			}
			return w.offerCastable(p, id, credited, scope, false)
		})
		if !legal {
			continue
		}
		label, suffix := "Cast "+f.Name, ""
		if mode == "prototype" {
			suffix = " (prototype)"
		}
		if r.AltCostIndex > 0 {
			suffix += " (alternative cost)"
		} else if r.Mode != "mayplay" {
			suffix += " (" + r.Mode + ")"
		}
		r.KickRoute = decision.KickRouteOf(&r)
		r.Index, r.Kind, r.Mode, r.AltCostIndex, r.Label = len(w.out), optCast, mode, 0, label+suffix
		w.out = append(w.out, r)
	}
}

// faceRoutePermitted reports whether base's permission still covers the card id
// now that it shows the face being cast: "creature spells" names no Adventure
// sorcery (CR 715.3a). So must a grant of retrace: Six's "nonland permanent
// cards" is not one of a sorcery, whose characteristics replace the card's for
// this (CR 601.3e).
func faceRoutePermitted(e *Engine, p state.PlayerID, id state.ObjID, base decision.Option) bool {
	if base.Mode == "retrace" {
		return e.hasKeywordH(id, kwhRetrace)
	}
	if base.Mode != "mayplay" {
		return true
	}
	if base.MayPlayPerm != "" {
		for _, off := range e.mayPlayPermissions(p, id, true) {
			if off.key == base.MayPlayPerm {
				return true
			}
		}
		return false
	}
	plain, _, _, _, _ := e.mayPlayKinds(p, id)
	return plain && (base.AltCostIndex > 0 || e.mayPlayPlainGrant(p, id))
}

// faceRouteCost is what beginCast charges, before the cost modifiers, for the
// cast base describes made in mode, a decision.FaceMode.
func faceRouteCost(e *Engine, p state.PlayerID, id state.ObjID, base decision.Option, mode string) (Cost, bool) {
	o := e.G.Obj(id)
	f := faceRouteFace(o, mode)
	if f == nil {
		return Cost{}, false
	}
	if base.Mode == "emerged" {
		return e.emergeOfferCost(p, id, f, emergePrototypeMode, func(Cost) bool { return true })
	}
	cost := ParseCost(f.ManaCost)
	if raw, _, _, ok := state.PrototypeParams(f); ok && mode == "prototype" {
		cost = ParseCost(raw)
	}
	ok := e.offerAsFace(id, f, func() bool {
		switch base.Mode {
		case "retrace":
			rx := retraceExtra()
			cost = cost.Plus(rx)
			if !pay.DiscardCostPayable(asPayer(e), p, id, rx.Discard, true) {
				return false
			}
		case "mayplay":
			free, raise, hasRaise, priced := e.mayPlayPermFreeRaise(p, id, base.MayPlayPerm)
			if base.AltCostIndex > 0 {
				alts := e.mayPlayCastAlts(p, id, e.mayPlayPlainGrant(p, id))
				if base.AltCostIndex > len(alts) {
					return false
				}
				cost = alts[base.AltCostIndex-1].cost
			} else if free {
				cost = Cost{}
			}
			if hasRaise {
				if !priced {
					return false
				}
				cost = cost.Plus(raise)
			}
		default:
			return false
		}
		return true
	})
	return pay.WithSpellAbilityExtras(f, cost), ok
}

// faceRouteCredit reports whether a cast of o in mode may be paid for with
// creatures, artifacts or the graveyard too (convoke, improvise, delve).
func faceRouteCredit(e *Engine, o *state.Object, mode string) bool {
	f := faceRouteFace(o, mode)
	return f != nil && e.offerAsFace(o.ID, f, func() bool {
		return e.hasCastConvoke(o.ID) || e.hasCastImprovise(o.ID) || e.hasCastDelve(o.ID, false)
	})
}
