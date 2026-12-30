package rules

import (
	"slices"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/state"
)

// mayPlayModalSpellWalk offers casting the nonland back face of a modal
// double-faced card that a play permission covers in exile, a graveyard or on
// top of the library (CR 712.11b: the player chooses the face as they cast it,
// and only that face is judged, CR 601.3e). The option is the hand's
// "modal_spell"; beginCast reads it as a may-play cast away from the hand. The
// front face is mayPlaySpellWalk's offer and a land back mayPlayModalLandIds'.
// A printed static's limited permission (Muldrotha) is not covered.
func (w *legalWalk) mayPlayModalSpellWalk() {
	e, p := w.e, w.p
	var cand []state.ObjID
	note := func(id state.ObjID) {
		if o := e.G.Obj(id); modalBackSpellFace(o) != nil {
			cand = append(cand, id)
		}
	}
	for _, z := range [...]state.Zone{state.ZGraveyard, state.ZExile} {
		for _, q := range e.G.AliveFrom(e.G.Active) {
			for _, id := range e.G.Zone(z, q) {
				note(id)
			}
		}
	}
	if lib := e.G.Zone(state.ZLibrary, p); len(lib) > 0 {
		note(lib[0])
	}
	if len(cand) == 0 {
		return
	}
	limited := lazyMayPlays{e: e, p: p}
	var done []state.ObjID
	for ceI, ceL := 0, e.active(); ceI < len(ceL); ceI++ {
		ce := &ceL[ceI]
		if !ce.MayPlay || ce.MayPlayNoZone || !mayPlayEffectSeatOpen(ce, p) || ce.MayPlayPlayerTurn && e.G.Active != p ||
			ce.MayPlayLimit > 0 && !ce.FromEffect || !e.mayPlayCapOpen(ce, &limited) {
			continue
		}
		if _, adventureOnly := effects.MayPlayAdventureSpec(ce.Affects); adventureOnly {
			continue
		}
		zones, all, ok := effects.ParseZones(ce.AffectedZone)
		if !ok && !all {
			continue
		}
		keep := mayPlayEffectKeep(ce, p, func(o *state.Object) bool { return true })
		for _, id := range cand {
			o := e.G.Obj(id)
			if slices.Contains(done, id) || !all && !slices.Contains(zones, o.Zone) || !keep(o) {
				continue
			}
			face := modalBackSpellFace(o)
			if !e.offerAsFace(id, face, func() bool { return e.effectGrantMatches(ce, id) }) {
				continue
			}
			done = append(done, id)
			if e.castSuppressed(p, id) || !w.spellTimingOK(p, id, face, w.sorcery) ||
				!castFaceTargetsAvailableOnStack(e, p, id, face.SpellAbility()) || w.castRestrictedAsFace(p, id, face) {
				continue
			}
			if e.offerAsFace(id, face, func() bool {
				if plain, _, _, _, _ := e.mayPlayKinds(p, id); !plain || !e.mayPlayPlainGrant(p, id) {
					return false
				}
				base := e.castOfferBase(p, id)
				if e.mayPlayFreeCast(p, id) {
					base = Cost{}
				}
				if raise, hasRaise, priced := e.mayPlayRaiseCost(p, id); hasRaise {
					if !priced {
						return false
					}
					base = base.Plus(raise)
				}
				return mayPlayCastable(w, p, id, face, base)
			}) {
				w.out = append(w.out, decision.Option{Index: len(w.out), Kind: "cast",
					Label: "Cast " + face.Name, Obj: id, Mode: "modal_spell"})
			}
		}
	}
}
