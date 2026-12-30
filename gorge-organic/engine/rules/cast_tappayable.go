package rules

import (
	"slices"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

// tapCandidatesKeepingMana narrows the candidates of an activation's "tap N
// untapped ..." part to those that leave its mana payable: mana abilities come
// before the costs (CR 601.2g-h), so a creature that has to make Eladamri's
// {G} is not also one of the two it taps. For N of 1 or 2, a candidate in no
// payable election is dropped, and alone names the candidates of which only
// one may be chosen. Only a planner's proof of "insufficient" counts against a
// candidate, and the list is returned as it was when nothing would be left.
func (e *Engine) tapCandidatesKeepingMana(pc *pendingCast, candidates []state.ObjID, n int) ([]state.ObjID, map[state.ObjID]bool) {
	cost := e.manaToPay(pc)
	if n < 1 || n > 2 || len(candidates) < n || cost.Generic == 0 && cost.Colored.Total() == 0 {
		return candidates, nil
	}
	sources, complete := e.tapCensusSources(pc.player)
	if !complete {
		return candidates, nil
	}
	// pairs of mana sources each take a planner run
	nSrc := 0
	for _, a := range candidates {
		if sources[a] {
			nSrc++
		}
	}
	if nSrc > maxTapFilterSources {
		return candidates, nil
	}
	desc := paymentForCast(pc, cost)
	memo := map[[2]state.ObjID]bool{}
	pays := func(taps ...state.ObjID) bool {
		// tapping a permanent that makes no mana changes nothing
		var key [2]state.ObjID
		var used []state.ObjID
		for _, id := range taps {
			if sources[id] {
				used = append(used, id)
			}
		}
		copy(key[:], used)
		if v, ok := memo[key]; ok {
			return v
		}
		taps = used
		if pc.cost.Tap {
			taps = append(taps, pc.card)
		}
		v := pay.PlanPaymentCostWithout(asPayer(e), pc.player, decision.PlannedCast{Object: pc.card}, cost, &desc, taps, nil, nil).Reason != pay.ReasonInsufficient
		memo[key] = v
		return v
	}
	var keep []state.ObjID
	if n == 1 {
		for _, a := range candidates {
			if pays(a) {
				keep = append(keep, a)
			}
		}
		if len(keep) == 0 {
			return candidates, nil
		}
		return keep, nil
	}
	bad := map[[2]state.ObjID]bool{}
	in := map[state.ObjID]bool{}
	good := map[state.ObjID]bool{}
	for i, a := range candidates {
		for _, b := range candidates[i+1:] {
			if pays(a, b) {
				good[a], good[b] = true, true
			} else {
				bad[[2]state.ObjID{a, b}] = true
			}
		}
	}
	for _, a := range candidates {
		if good[a] {
			keep = append(keep, a)
		}
	}
	if len(keep) == 0 {
		return candidates, nil
	}
	for k := range bad {
		if good[k[0]] && good[k[1]] {
			in[k[0]], in[k[1]] = true, true
		}
	}
	if len(in) == 0 {
		return keep, nil
	}
	// "at most one of these" says it only when every pair among them is bad
	for i, a := range keep {
		for _, b := range keep[i+1:] {
			if in[a] && in[b] && !bad[[2]state.ObjID{a, b}] {
				return keep, nil
			}
		}
	}
	return keep, in
}

// maxTapFilterSources bounds the tap filter's planner runs on a wide board: with
// more mana sources among the candidates the list is left whole.
const maxTapFilterSources = 12

// tapCensusSources is p's permanents with a mana ability, and whether the
// planner counts all their mana: not where one is granted to a nonland
// permanent (Cryptolith Rite) or sacrifices another one (Phyrexian Altar). A
// source that sacrifices itself (an Eldrazi Spawn, a Treasure) is counted.
func (e *Engine) tapCensusSources(p state.PlayerID) (map[state.ObjID]bool, bool) {
	sources := map[state.ObjID]bool{}
	for _, id := range e.G.Zone(state.ZBattlefield, p) {
		o := e.G.Obj(id)
		for _, ma := range e.availableManaAbilitiesForWindow(p, id, false) {
			sources[id] = true
			cc := e.manaAbilityCC(p, id, ma)
			if !o.Face().IsLand() && !slices.Contains(o.Face().Abilities, ma) ||
				len(cc.Sac) > 0 && !pay.CastWindowSelfSacCost(asPayer(e), p, id, cc.Cost) {
				return nil, false
			}
		}
	}
	return sources, true
}
