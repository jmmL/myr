package rules

import (
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/state"
)

// Bestow (CR 702.103) — the alternative-cost cast of a card printed with
// K:Bestow. The three pieces live here:
//
//   - bestowCost resolves the printed bestow cost (the replicateCost
//     convention: an unpriceable token withholds the offer, never charges a
//     degraded generic).
//   - bestowedAttachSA is the Aura spell-ability a bestowed cast resolves
//     with, hand-built because the creature face carries no SP of its own.
//     It is substituted for f.SpellAbility() at the target ask
//     (engine/rules/cast.go) and at resolution (engine/rules/stack.go), keyed on the
//     pendingCast mode and the pay-time FlagBestowed provenance — never
//     added to the face itself, which would make the PLAIN creature cast
//     target-bearing and route its resolution to Attach.
//   - the bestowed type switch (CR 702.114e) is derived from live state on
//     state.Object.BestowedAttached and consulted at the filter grammar
//     (engine/effects/filter.go hasType), the layer-4 type derivation
//     (engine/rules/layers.go typeCharacteristics), the combat/SBA creature reads
//     and the attachment SBAs (engine/rules/attach.go).

// bestowCost resolves the Bestow keyword's alternative cost (CR 702.103a,
// Forge's K:Bestow:<cost>), the replicateCost shape: the cost is paid
// INSTEAD of the printed mana cost. A cost carrying a token ParseCost
// cannot model is withheld rather than charged as degraded generic mana (the
// replicate fail-closed convention).
//
// Two shapes are priced rather than withheld:
//
//   - An {X} cost (nyxborn_hydra's "X G G") announces X through the ordinary
//     cast-time X machinery, exactly as a printed {X} mana cost does
//     (CR 601.2b): bestowCost no longer withholds on Cost.X.
//   - CollectEvidence<N> (detectives_phoenix's "R CollectEvidence<6>") is a
//     real modelled cost part (engine/rules/mana.go's evidenceCost), settled by the
//     shared CollectEvidence payment stage, so ParseCost no longer reports it
//     as Unknown.
//
// The keyword parameter is occasionally followed by Forge's trailing fields;
// only the first colon-free field is the cost (hypnotic_siren's
// "5 U U:GainControl", where ":GainControl" is Forge metadata for the card's
// own S:Mode$ Continuous GainControl$ static, not cost text). This is the
// same colon cut mutateCost practices.
func bestowCost(f *cards.Face) (Cost, bool) {
	s, ok := f.KeywordParam("Bestow")
	if !ok {
		return Cost{}, false
	}
	cost, _, _ := strings.Cut(s, ":")
	c := ParseCost(strings.TrimSpace(cost))
	if len(c.Unknown) > 0 {
		return Cost{}, false
	}
	return c, true
}

// bestowedAttachSA is the attach spell-ability a bestowed cast targets and
// resolves with (effects.BestowedAttachSA).
func bestowedAttachSA() *cards.SA { return effects.BestowedAttachSA() }

// bestowRetraceMode is the offer mode of a graveyard card's bestowed cast through
// retrace: retrace's discard is an additional cost, paid beside the bestow cost (CR
// 118.9d, 702.81a, 702.103a). It is a mode of its own because the card may have a
// permission of its own for the same cast with no discard (Detective's Phoenix).
// beginCast makes it "bestowed" once the discard is on the cost.
const bestowRetraceMode = "bestowed_retrace"

// offerRetraceBestow offers graveyard card id's bestowed cast through retrace. The
// caller has checked its timing, its prohibitions and the discard.
func (w *legalWalk) offerRetraceBestow(id state.ObjID, f *cards.Face) {
	if !w.printedHeads(f).has(phBestow) {
		return
	}
	bc, ok := bestowCost(f)
	if !ok {
		return
	}
	if bc = bc.Plus(retraceExtra()); !w.castRestrictedCost(w.p, id, bc) && castFaceTargetsAvailableOnStack(w.e, w.p, id, bestowedAttachSA()) &&
		w.addCostCastable(w.p, id, bc, spellScope(altMode(altBestow))) {
		w.out = append(w.out, decision.Option{Index: len(w.out), Kind: "cast",
			Label: "Cast " + f.Name + " (" + altMode(altBestow) + ", retrace)", Obj: id, Mode: bestowRetraceMode})
	}
}

// openBestowProbe makes card id read as the Aura spell its bestowed cast is, and no
// creature, until end is called. Only those characteristics decide whether it
// may be cast, and with what mana (CR 702.103d): a permission to cast creature
// spells from the library does not cover it. A scoped read, as offerAsFace is.
func (e *Engine) openBestowProbe(id state.ObjID) (end func()) {
	o := e.G.Obj(id)
	if o == nil || o.CastFlags&state.FlagBestowed != 0 {
		return func() {}
	}
	done, flags := e.openCardProbe(), o.CastFlags
	o.CastFlags |= state.FlagBestowed
	return func() {
		o.CastFlags = flags
		done()
	}
}

// castingBestowed reports whether id is the spell being cast, bestowed.
func (e *Engine) castingBestowed(id state.ObjID) bool {
	return e.cast != nil && e.cast.card == id && altCastIs(e.cast.mode, altBestow)
}

// bestowTargetIllegal is CR 702.103e's resolution-start check for a
// bestowed Aura spell: true when none of its targets is still legal for the
// synthesized enchant-creature attach SA, revalidated with the same
// legalTargets helper resolveTop's CR 608.2b recheck uses for every spell.
func (e *Engine) bestowTargetIllegal(o *state.Object, sa *cards.SA) bool {
	return len(e.legalTargets(o.Targets, sa, targetZones(sa), o.Controller, o.ID, o.ID)) == 0
}

func init() {
	// Coverage: the keyword head engine/cards/primitive.go derives for every
	// K:Bestow line is now engine-supported (the bestowed cast, the attached
	// type switch and the detach transition all live in rules).
	effects.RegisterNonAPI("kw:Bestow")
}
