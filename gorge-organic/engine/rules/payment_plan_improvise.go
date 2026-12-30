package rules

import (
	"slices"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

// planImprovise plans the mana a plain Improvise cast still owes after the
// artifacts in taps pay generic mana (CR 702.126a): mana is the credited
// price (improviseCost over the printed cost, then the cost statics), and
// the artifacts are withheld from the plan's sources because one permanent
// pays one cost (CR 601.2g-h). The coloured pips an artifact cannot pay are
// paid by the lands' mana abilities, so a cast the floating pool alone cannot
// pay still gets a witness (CR 601.2h).
//
// The credit is greedy (the offer's), so an "insufficient" answer is not a
// proof: a mana artifact the credit tapped might have paid a pip a different
// announcement leaves it free for. That outcome is declined as an unknown
// credit shape instead of reported as unpayable.
func planImprovise(pe pay.Engine, p state.PlayerID, cast decision.PlannedCast, mana Cost, desc *pay.Descriptor, taps []state.ObjID) PaymentPlanOutcome {
	got := pay.PlanPaymentCostWithout(pe, p, cast, mana, desc, taps, nil, nil)
	if got.Plan == nil && got.Reason == "insufficient" {
		return PaymentPlanOutcome{Reason: "unsupported", Detail: "cost:credit"}
	}
	return got
}

// improviseSpareTries bounds the credits planImproviseSparing plans. The usual
// cast needs one or two; a board past the bound keeps the greedy credit's
// answer.
const improviseSpareTries = 256

// planImproviseSparing plans an Improvise cast the greedy credit of
// improviseCost cannot pay. Which artifacts to tap for improvise is the
// player's choice (CR 702.126a), and an artifact that makes mana may be worth
// more tapped for it: a Worn Powerstone makes {C}{C} where it improvises {1},
// and a Mox may be the only source of a coloured pip. The credits are tried
// from the fewest mana artifacts spared: artifacts that make no mana improvise
// first, then the mana artifacts not spared, in battlefield order. The first
// credit whose remaining sources pay is the plan.
//
// total is the cast's whole cost (CR 601.2f), which improvise pays: a cost
// increase is part of it (Disruptor Flute), where improviseCost credits the
// printed cost only. greedy is improviseCost's own outcome: it is the answer
// when no credit pays, since the tries are no proof either. When every source
// together cannot pay what is left with every artifact credited, no credit is
// tried.
func (e *Engine) planImproviseSparing(p state.PlayerID, total Cost, greedy PaymentPlanOutcome, plan func(Cost, []state.ObjID) PaymentPlanOutcome) PaymentPlanOutcome {
	idle, mana, limit := e.improviseMakers(p, total)
	least := total
	least.Generic = max(0, total.Generic-int32(len(idle)+len(mana)))
	if got := plan(least, nil); got.Plan == nil {
		return greedy
	}
	tries := 0
	var out PaymentPlanOutcome
	forEachSpared(len(mana), limit, func(spared []int) bool {
		if tries++; tries > improviseSpareTries {
			return false
		}
		c, taps := total, make([]state.ObjID, 0, len(idle)+len(mana))
		credit := func(id state.ObjID) {
			if c.Generic > 0 {
				c.Generic--
				taps = append(taps, id)
			}
		}
		for _, id := range idle {
			credit(id)
		}
		for i, id := range mana {
			if !slices.Contains(spared, i) {
				credit(id)
			}
		}
		out = plan(c, taps)
		return out.Plan == nil
	})
	if out.Plan == nil {
		return greedy
	}
	return out
}

// improviseMakers splits the artifacts p could tap for improvise, in
// battlefield order, into those better tapped for improvise and those worth
// sparing for their mana: one that makes a coloured or colourless pip total
// owes, or two or more mana. limit is the most artifacts worth sparing at
// once: one for each pip, and every artifact that makes two or more.
func (e *Engine) improviseMakers(p state.PlayerID, total Cost) (idle, mana []state.ObjID, limit int) {
	owed := total.Colored
	for _, col := range total.Phyrexian {
		owed[state.ManaIndex(col)]++
	}
	for _, t := range total.Twobrid {
		owed[state.ManaIndex(t.Col)]++
	}
	for _, n := range owed {
		limit += int(n)
	}
	units := pay.PaymentPlanQueryUnits(asPayer(e), p)
	for _, id := range e.G.Zone(state.ZBattlefield, p) {
		if !e.canImprovise(id) {
			continue
		}
		pip, many := false, false
		if i := slices.IndexFunc(units, func(u windowManaUnit) bool { return u.ID == id }); i >= 0 {
			for _, alt := range pay.PaymentPlanQueryAlternatives(asPayer(e), units[i]) {
				many = many || alt.Mana.Total() > 1
				for col, n := range alt.Mana {
					pip = pip || n > 0 && col < len(owed) && owed[col] > 0
				}
			}
		}
		if many {
			limit++
		}
		if pip || many {
			mana = append(mana, id)
		} else {
			idle = append(idle, id)
		}
	}
	return idle, mana, limit
}

// forEachSpared calls try with each set of at most limit of the numbers below
// n, smaller sets first and each size in lexical order, until try is false.
func forEachSpared(n, limit int, try func([]int) bool) {
	for size := 0; size <= min(n, limit); size++ {
		set := make([]int, size)
		for i := range set {
			set[i] = i
		}
		for {
			if !try(set) {
				return
			}
			i := size - 1
			for i >= 0 && set[i] == n-size+i {
				i--
			}
			if i < 0 {
				break
			}
			set[i]++
			for j := i + 1; j < size; j++ {
				set[j] = set[j-1] + 1
			}
		}
	}
}
