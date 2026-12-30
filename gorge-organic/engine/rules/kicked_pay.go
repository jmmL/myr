package rules

import (
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
	costvocab "github.com/adams-shaun/gorge/engine/rules/cost"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

// What a cast an effect makes can pay for its kicker (playKickAsk): the pool,
// the sources the cast's mana window activates, those among them whose cost
// sacrifices another permanent or removes counters, and the permanents that
// convoke, improvise or delve take off the total (CR 601.2f-h).

// playKickPays reports whether some way through the payment finishes the pending
// cast at its present cost. At most one ability that sacrifices another
// permanent is counted (Phyrexian Tower).
func playKickPays(e *Engine, pc *pendingCast) bool {
	units, sacs := playKickUnits(e, pc)
	if playKickCreditsPay(e, pc, units, 0) {
		return true
	}
	for _, sc := range sacs {
		for _, victim := range pay.ManaSacrificeCandidates(asPayer(e), pc.player, sc.id, sc.part) {
			if playKickCreditsPay(e, pc, windowUnitsSacrificing(units, sc, victim), victim) {
				return true
			}
		}
	}
	return false
}

// playKickSac is a mana ability of source id that sacrifices one permanent
// matching part, with an alternative for each colour it can make.
type playKickSac struct {
	id   state.ObjID
	part costvocab.CostPart
	alts []windowManaAlt
}

// playKickUnits is castWindowUnits with the counter-removal sources it leaves
// unpriced (Ramos, Dragon Engine), and beside it the sacrifice ones.
func playKickUnits(e *Engine, pc *pendingCast) ([]windowManaUnit, []playKickSac) {
	units := playKickEnergyUnits(e, pc, e.castWindowUnits(pc))
	var sacs []playKickSac
	for _, id := range pay.BattlefieldManaSourceIDs(e.G, pc.player) {
		o := e.G.Obj(id)
		if o == nil || o.Face() == nil || e.convokeCommitted(pc, id) {
			continue
		}
		for _, ma := range e.castWindowProbeAbilities(pc.player, id) {
			cost := e.manaAbilityCC(pc.player, id, ma).Cost
			if manaRestriction(ma) != "" || pay.ActivationTapCostUnavailable(o, &cost) {
				continue
			}
			rest := cost
			rest.Sac, rest.SubCounter = nil, nil
			if !pay.ManaFreeCost(rest) {
				continue
			}
			switch {
			case len(cost.Sac) == 1 && len(cost.SubCounter) == 0 && cost.Sac[0].N == 1 && cost.Sac[0].Dyn == "" &&
				!pay.IsSelfDiscardSpec(pay.SacrificeMatchSpec(cost.Sac[0].Spec)):
				if alts := playKickAlts(e, pc.player, id, ma); len(alts) > 0 {
					sacs = append(sacs, playKickSac{id: id, part: cost.Sac[0], alts: alts})
				}
			case len(cost.Sac) == 0 && len(cost.SubCounter) == 1 && cost.SubCounter[0].Dyn == "" &&
				costvocab.SubCounterTargetsSource(cost.SubCounter[0].Target) &&
				pay.SubCounterAvailable(o, cost.SubCounter[0].Spec) >= cost.SubCounter[0].N:
				units = windowUnitWith(units, id, playKickAlts(e, pc.player, id, ma))
			}
		}
	}
	return units, sacs
}

// playKickEnergyUnits is units with the abilities that pay energy (Solar
// Transformer's) kept while the energy the cast itself doesn't owe lasts: Amped
// Raptor's cast needs its own (CR 601.2g-h).
func playKickEnergyUnits(e *Engine, pc *pendingCast, units []windowManaUnit) []windowManaUnit {
	left := e.G.Players[pc.player].Counter("ENERGY") - pc.cost.EnergyCostTotal()
	out := units
	for i, u := range units {
		owed := func(a windowManaAlt) int32 {
			if a.Ma == nil {
				return 0
			}
			cost := e.manaAbilityCC(pc.player, u.ID, a.Ma).Cost
			return cost.EnergyCostTotal()
		}
		most := int32(0)
		for _, a := range u.Alts {
			most = max(most, owed(a))
		}
		if most <= left {
			left -= most
			continue
		}
		if &out[0] == &units[0] {
			out = slices.Clone(units)
		}
		out[i].Alts = slices.DeleteFunc(slices.Clone(u.Alts), func(a windowManaAlt) bool { return owed(a) > 0 })
	}
	return out
}

// playKickUnpriced reports whether the kicker of a cast an effect makes was
// offered counting a source castWindowUnits does not price beside its plain
// ability (Phyrexian Tower's {B}{B}), so that census is no proof for the cast.
func playKickUnpriced(e *Engine, pc *pendingCast) bool {
	if pc.kick == "" || pc.mode != "play" {
		return false
	}
	_, sacs := playKickUnits(e, pc)
	return slices.ContainsFunc(sacs, func(sc playKickSac) bool {
		return len(pay.ManaSacrificeCandidates(asPayer(e), pc.player, sc.id, sc.part)) > 0
	})
}

// playKickAlts is the mana ma makes: its fixed production, or one alternative
// for each colour its controller may choose.
func playKickAlts(e *Engine, p state.PlayerID, id state.ObjID, ma *cards.SA) []windowManaAlt {
	mp := effects.ManaOf(ma)
	amt, ok := e.castWindowAmount(p, id, e.G.Obj(id), ma)
	if !ok || amt <= 0 || mp.NeedsChosen || mp.AnyDifferent {
		return nil
	}
	if !mp.CountsAny {
		if mp.Counts == ([6]int32{}) {
			return nil
		}
		return []windowManaAlt{{Ma: ma, Counts: mp.Counts, Amt: amt}}
	}
	var alts []windowManaAlt
	for colour, n := range mp.Counts {
		if n > 0 {
			a := windowManaAlt{Ma: ma, Amt: amt}
			a.Counts[colour] = 1
			alts = append(alts, a)
		}
	}
	return alts
}

// windowUnitWith is units with alts among source id's alternatives: it taps for
// one of them. units is not written to.
func windowUnitWith(units []windowManaUnit, id state.ObjID, alts []windowManaAlt) []windowManaUnit {
	if len(alts) == 0 {
		return units
	}
	out := slices.Clone(units)
	i := slices.IndexFunc(out, func(u windowManaUnit) bool { return u.ID == id })
	if i < 0 {
		return append(out, windowManaUnit{ID: id, Alts: alts})
	}
	out[i].Alts = slices.Concat(out[i].Alts, alts)
	return out
}

// windowUnitsSacrificing is units with sc's production, paid for with victim,
// which may still tap for mana first but not sacrifice itself for any.
func windowUnitsSacrificing(units []windowManaUnit, sc playKickSac, victim state.ObjID) []windowManaUnit {
	out := windowUnitWith(units, sc.id, sc.alts)
	for i := range out {
		if out[i].ID == victim {
			out[i].Extras = nil
			out[i].Alts = slices.DeleteFunc(slices.Clone(out[i].Alts), func(a windowManaAlt) bool { return a.SelfSac })
		}
	}
	return out
}

// playKickCreditsPay reports whether units pay the pending cast once the
// permanents that can convoke or improvise, sacrificed aside, and the graveyard
// a delve exiles have paid their part. A permanent that makes no mana always
// helps; one that does taps for the one or the other, so those join in turn.
func playKickCreditsPay(e *Engine, pc *pendingCast, units []windowManaUnit, sacrificed state.ObjID) bool {
	cost := e.castPaymentMana(pc)
	delve := int32(0)
	if e.hasCastDelve(pc.card, false) {
		delve = int32(len(e.G.Zone(state.ZGraveyard, pc.player)))
	}
	pays := func() bool { return e.castWindowPays(pc, flooredGeneric(cost, delve), units) }
	if pays() {
		return true
	}
	convoke, improvise := e.hasCastConvoke(pc.card), e.hasCastImprovise(pc.card)
	if !convoke && !improvise {
		return false
	}
	units = slices.Clone(units)
	for _, source := range [...]bool{false, true} {
		for _, id := range e.G.Zone(state.ZBattlefield, pc.player) {
			i := slices.IndexFunc(units, func(u windowManaUnit) bool { return u.ID == id })
			if id == sacrificed || i >= 0 != source || !tapCredit(e, id, &cost, convoke, improvise) || !source {
				continue
			}
			units = slices.Delete(units, i, i+1)
			if pays() {
				return true
			}
		}
		if !source && pays() {
			return true
		}
	}
	return false
}

// tapCredit takes from c what tapping permanent id for convoke or improvise
// pays: a creature a coloured mana of its own colour, else {1}; an artifact {1}
// (CR 702.51a, 702.126a). It reports whether it pays anything.
func tapCredit(e *Engine, id state.ObjID, c *Cost, convoke, improvise bool) bool {
	o := e.G.Obj(id)
	if o == nil || o.Tapped || o.PhasedOut || o.Face() == nil || o.BestowedAttached() || o.ReconfiguredAttached() {
		return false
	}
	convoke = convoke && e.IsCreature(id)
	if convoke {
		for _, col := range []byte("WUBRG") {
			if i := state.ManaIndex(col); c.Colored[i] > 0 && strings.Contains(e.objColors(o), string(col)) {
				c.Colored[i]--
				return true
			}
		}
	}
	if c.Generic <= 0 || !convoke && !(improvise && slices.Contains(e.derivedTypesOf(id), "Artifact")) {
		return false
	}
	c.Generic--
	return true
}

// kickedPlayOnly reports whether p can cast id by an effect only kicked: the
// plain spell has no legal target, and a kicked version has one and can be paid
// for on top of what beginPlay would charge (CR 601.2b-c).
func kickedPlayOnly(e *Engine, p state.PlayerID, id state.ObjID, free bool, playCost, manaConversion string) bool {
	o := e.G.Obj(id)
	f := o.Face()
	if !printedHeadsOf(f).has(phKicker) {
		return false
	}
	cost := pay.RawBaseCost(asPayer(e), p, id)
	if free {
		cost = Cost{}
	} else if playCost != "" {
		alt, ok := pricePlayCost(f, playCost)
		if !ok {
			return false
		}
		cost = alt
	}
	cost, ok := pay.FixLifeXCost(asPayer(e), p, id, pay.WithSpellAbilityExtras(f, cost))
	if !ok {
		return false
	}
	pc := &pendingCast{player: p, card: id, from: o.Zone, mode: "play", ability: -1, playManaConversion: manaConversion}
	pc.mods = e.costModifiers(p, id, spellScope(""))
	if len(pc.mods.Extra.Withheld) > 0 {
		return false // beginPlay declines it, with a Note this read may not write
	}
	if pc.cost, ok = e.foldRaiseExtra(p, id, cost, &pc.mods); !ok {
		return false
	}
	pc.taxGeneric = e.commanderTaxAmount(p, id)
	saved := e.cast
	defer func() { e.cast = saved }()
	e.cast = pc
	return e.offerAsSpellOnStack(id, func() bool { return len(playKickVersions(e, pc, f)) > 0 })
}

// playKickVersions are the kicked versions of the pending cast an effect makes
// that have their targets and can be paid.
func playKickVersions(e *Engine, pc *pendingCast, f *cards.Face) []decision.Option {
	var out []decision.Option
	for i, k := range kickerParts(f) {
		if kickedTargetsAvailable(e, pc.player, pc.card, f, k.mode) && playKickPayable(e, pc, k) {
			out = append(out, decision.Option{Kind: optKicker, Label: capitaliseFirst(k.label), Amount: i + 1})
		}
	}
	return out
}
