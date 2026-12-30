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

// Reveal-for-mana abilities (CR 605.1a): "{T}: Reveal any number of <cards> in your
// hand. Add {C}{C} for each card revealed this way" (Rosheen, Roaring Prophet;
// Metalworker; Sacellum Godspeaker). The ability's head is an AB$ Reveal, so its own
// parameters name no production and no restriction; both are read here from the chain's
// DB$ Mana node and the cards the player could reveal.

// revealManaNode is the DB$ Mana node of the reveal-for-mana ability ma, nil for any
// other ability.
func revealManaNode(ma *cards.SA) *cards.SA {
	if ma == nil || ma.API != "Reveal" || !strings.EqualFold(strings.TrimSpace(ma.ParamStr(cards.PKAnyNumber)), "True") {
		return nil
	}
	return cards.ManaChainProduction(ma)
}

// manaRestriction is the RestrictValid$ of the mana ma makes: its own, or a
// reveal-for-mana ability's node's (CR 106.6).
func manaRestriction(ma *cards.SA) string {
	if node := revealManaNode(ma); node != nil {
		return effects.ManaOf(node).RestrictValid
	}
	return effects.ManaOf(ma).RestrictValid
}

// revealManaMost is the most mana p's reveal-for-mana ability ma of source id makes: every
// matching card in hand revealed. ok is false when ma is not such an ability or its
// amount is of a shape this does not read.
func (e *Engine) revealManaMost(p state.PlayerID, id state.ObjID, ma *cards.SA) (m state.Mana, ok bool) {
	node := revealManaNode(ma)
	o := e.G.Obj(id)
	if node == nil || o == nil || o.Face() == nil {
		return m, false
	}
	mp := effects.ManaOf(node)
	per := int32(0)
	switch amt := mp.AmountTrim; strings.TrimSpace(o.Face().SVars[amt]) {
	case "Remembered$Amount":
		per = 1
	case "Remembered$Amount/Twice":
		per = 2
	}
	if per == 0 || len(mp.Produced) != 1 || !strings.Contains("WUBRGC", mp.Produced) {
		return m, false
	}
	spec := ma.ParamStr(cards.PKRevealValid)
	sc := e.manaAmountCtx(p, id).SpecContext(p)
	n := int32(0)
	for _, h := range e.G.Zone(state.ZHand, p) {
		if effects.MatchesSpecCtx(e.G, spec, h, sc) {
			n++
		}
	}
	m[state.ManaIndex(mp.Produced[0])] = per * n
	return m, true
}

// triggeredCostXReveal is what p's reveal-for-mana sources add to the announced-X supply
// (triggeredCostXSupply): the payment-window census lists none of them. Every matching
// card is revealed, by each source again; a source also in units taps once, for the larger.
func (e *Engine) triggeredCostXReveal(p state.PlayerID, units []windowManaUnit, admits func(state.ObjID, *cards.SA) bool) (n int32) {
	ids := pay.AppendBattlefieldManaSourceIDs(e.G, e.idsBorrow(), p)
	defer e.idsRelease(ids)
	for _, id := range ids {
		best := int32(0)
		for _, ma := range e.availableManaAbilities(p, id) {
			if most, ok := e.revealManaMost(p, id, ma); ok && admits(id, ma) {
				best = max(best, most.Total())
			}
		}
		if best == 0 {
			continue
		}
		listed := slices.DeleteFunc(slices.Clone(units), func(u windowManaUnit) bool { return u.ID != id })
		n += max(best-triggeredCostXSupply(0, listed, admits), 0)
	}
	return n
}

// CanRevealForMana reports whether p holds a card the reveal-for-mana ability ma of source
// id can reveal.
func (e *Engine) CanRevealForMana(p state.PlayerID, id state.ObjID, ma *cards.SA) bool {
	if !slices.Contains(e.appendAvailableManaAbilitiesGate(nil, nil, p, id, true), ma) {
		return false // the permanent lost the ability (CR 613.1f)
	}
	m, ok := e.revealManaMost(p, id, ma)
	return ok && m != state.Mana{}
}

// revealGapUseless reports that a prefix for play o gains nothing from source id, whose
// every mana ability is a reveal-for-mana one spendable only on costs that contain {X}
// (Rosheen, Roaring Prophet), because o's cost contains none (CR 106.6).
func (e *Engine) revealGapUseless(p state.PlayerID, id state.ObjID, o decision.Option) bool {
	abs := e.appendAvailableManaAbilitiesGate(nil, nil, p, id, true)
	for _, ma := range abs {
		if revealManaNode(ma) == nil || manaRestriction(ma) != "CostContainsX" {
			return false
		}
	}
	return len(abs) != 0 && !e.playCostHasX(o)
}

// playCostHasX reports whether the cost of play o contains {X}: a cast's by the card's
// mana cost, an activation's by the ability's.
func (e *Engine) playCostHasX(o decision.Option) bool {
	ob := e.G.Obj(o.Obj)
	if ob == nil || ob.Face() == nil {
		return false
	}
	switch o.Kind {
	case optCast:
		return costvocab.ParseCost(ob.Face().ManaCost).X > 0
	case optAbility:
		pa, ok := ob.PileAbilityAt(o.Ability)
		return ok && pa.SA != nil && e.abilityCompiledCost(pa.SA).Cost.X > 0
	}
	return false
}

// revealManaAsk reports whether d is the reveal of a reveal-for-mana ability.
func revealManaAsk(d *decision.Decision) bool {
	return d.ResumeKind == "reveal_pick" && revealManaNode(d.ResumeSA) != nil
}
