package rules

import (
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

// unless_sac.go: a mana ability that sacrifices another permanent (Phyrexian
// Tower's "{T}, Sacrifice a creature: Add {B}{B}") pays an "unless you pay"
// cost or a ward (CR 605.3a, 118.12a). unlessWindowUnits prices only
// activations with nothing to choose, so the pay was not offered though the
// window listed the ability.
//
// The sacrifice is a last resort: only while the payment cannot be made without
// one does the window list such a source, after every source that still keeps
// the payment reachable, and put its sacrifice first among its abilities. The
// payer may answer in any order and chooses the permanent.

// unlessSacUnits is the sources of p with such an ability, one alternative per
// production, each naming the permanents it may sacrifice. Not priced: a
// spend-restricted ability, an amount that is no literal, a cost with any part
// beside {T} and one fixed sacrifice.
func (e *Engine) unlessSacUnits(p state.PlayerID) []windowManaUnit {
	var units []windowManaUnit
	ids := pay.AppendBattlefieldManaSourceIDs(e.G, e.idsBorrow(), p)
	defer e.idsRelease(ids)
	for _, id := range ids {
		o := e.G.Obj(id)
		if o == nil || o.Face() == nil {
			continue
		}
		for _, ma := range e.availableManaAbilitiesForWindow(p, id, false) {
			cost := e.manaAbilityCC(p, id, ma).Cost
			if !otherSacManaCost(cost) || pay.InstantSpeedOnly(ma) || pay.ActivationTapCostUnavailable(o, &cost) {
				continue
			}
			mf := e.manaStaticFor(p, id, ma)
			if mf.RestrictValid || mf.Amount <= 0 || producedNeedsChosen(mf.Produced) || effects.ManaOf(ma).Produced == "" || manaAltLimited(ma) {
				continue
			}
			victims := pay.ManaSacrificeCandidates(asPayer(e), p, id, cost.Sac[0])
			if len(victims) == 0 {
				continue
			}
			alt := windowManaAlt{Ma: ma, Amt: mf.Amount, SacOther: true}
			alts := fixedManaAlts(alt, mf.Counts)
			if mf.Any {
				alts = append(pinnedManaAlts(alt, mf.Counts), comboSplitAlts(alt, mf.Counts)...)
			}
			for _, a := range alts {
				units = pay.AppendUnitAlt(units, id, a)
				units[len(units)-1].Victims = victims
			}
		}
	}
	return units
}

// otherSacManaCost: c is an optional {T} and the sacrifice of one other
// permanent.
func otherSacManaCost(c Cost) bool {
	if len(c.Sac) != 1 || c.Life != 0 || c.XMin != 0 || c.Generic != 0 || c.Colored != (state.Mana{}) || c.Untap || !pay.CastWindowOtherPartsAbsent(c) {
		return false
	}
	part := c.Sac[0]
	return part.N == 1 && !part.Announced && part.Dyn == "" && part.Referent == 0 && !pay.PlanSelfCost(part, 0)
}

// sacWindow is the payer's mana window while the payment needs such a
// sacrifice.
type sacWindow struct {
	e     *Engine
	p     state.PlayerID
	obj   state.ObjID
	cost  Cost
	av    pay.Available
	units []windowManaUnit
}

// sacWindowFor is the window of p's payment of cost, nil when the payment does
// not need a sacrifice or cannot be made with one. Only a cost of mana (and
// life) is priced: another part could need the same permanent.
func (e *Engine) sacWindowFor(p state.PlayerID, cost Cost, obj state.ObjID) *sacWindow {
	if !cost.HasManaPayment() || !cost.PureManaLife() {
		return nil
	}
	e.beginDerivedMemo()
	defer e.endDerivedMemo()
	sac := e.unlessSacUnits(p)
	if len(sac) == 0 {
		return nil
	}
	w := &sacWindow{e: e, p: p, obj: obj, cost: cost,
		av: pay.AvailableFor(asPayer(e), p, paymentDescriptor{ID: obj, Class: paymentOther, Cost: &cost})}
	plain := e.unlessWindowUnits(p)
	if w.reach(w.av.Pool, e.G.Players[p].Life, plain, nil) {
		return nil
	}
	for _, u := range plain {
		alts := slices.Clone(u.Alts)
		for i := range alts {
			c := e.manaAbilityCC(p, u.ID, alts[i].Ma).Cost
			alts[i].SelfSac = len(c.Sac) == 1 && pay.PlanSelfCost(c.Sac[0], u.ID)
		}
		u.Alts = alts
		w.units = append(w.units, u)
	}
	for _, u := range sac {
		for _, a := range u.Alts {
			w.units = pay.AppendUnitAlt(w.units, u.ID, a)
		}
		w.units[slices.IndexFunc(w.units, func(x windowManaUnit) bool { return x.ID == u.ID })].Victims = u.Victims
		if e.manaAbilityCC(p, u.ID, u.Alts[0].Ma).Cost.Tap {
			continue
		}
		// no {T}: one activation per permanent it can sacrifice
		for n := min(len(u.Victims), cost.ManaPipCount()); n > 1; n-- {
			w.units = append(w.units, u)
		}
	}
	if !w.reach(w.av.Pool, e.G.Players[p].Life, w.units, nil) {
		return nil
	}
	return w
}

// reach reports whether pool and units pay the cost.
func (w *sacWindow) reach(pool state.Mana, life int32, units []windowManaUnit, done *pay.SacUses) bool {
	most := pool.Total()
	for _, u := range units {
		best := int32(0)
		for _, a := range u.Alts {
			best = max(best, a.Mana().Total())
		}
		most += best
	}
	if int64(most) < w.cost.PoolUnitsFloor() {
		return false
	}
	return pay.UnlessManaReachableSac(asPayer(w.e), w.p, w.cost, pool, w.e.G.Players[w.p].Snow, w.av.Typed, life,
		asEval(w.e).Conv(w.p, w.obj, pay.SAOther), units, done)
}

// Where the window lists a source.
const (
	sacWindowPlain = iota // an activation that sacrifices nothing else keeps the payment reachable
	sacWindowSac          // only one that sacrifices another permanent does
	sacWindowLast         // none does
)

// class is where the window lists source id. A source the census does not
// price keeps its place.
func (w *sacWindow) class(id state.ObjID) int {
	out, priced := sacWindowLast, false
	for i, u := range w.units {
		if u.ID != id {
			continue
		}
		rest := slices.Concat(w.units[:i], w.units[i+1:])
		for _, a := range u.Alts {
			priced = true
			if a.SacOther && out == sacWindowSac || a.Fee() > w.av.Pool.Total() {
				continue
			}
			var done pay.SacUses
			life := w.e.G.Players[w.p].Life
			if a.Life > 0 && a.Life >= life || !done.Push(&u, a) {
				continue
			}
			pool := pay.ManaAdd(w.av.Pool, a.Mana())
			if a.Fee() > 0 {
				left, ok := pay.FeeFromMana(a, w.av.Pool, asEval(w.e).Conv(w.p, w.obj, pay.SAOther))
				if !ok {
					continue
				}
				pool = pay.ManaAdd(left, a.Mana())
			}
			if !w.reach(pool, life-a.Life, rest, &done) {
				continue
			}
			if !a.SacOther {
				return sacWindowPlain
			}
			out = sacWindowSac
		}
	}
	if !priced {
		return sacWindowPlain
	}
	return out
}

// order sorts the window's sources by class, each class in battlefield order.
func (w *sacWindow) order(ids []state.ObjID) []state.ObjID {
	class := make(map[state.ObjID]int, len(ids)) // looked up by id only, never ranged
	for _, id := range ids {
		class[id] = w.class(id)
	}
	out := slices.Clone(ids)
	slices.SortStableFunc(out, func(a, b state.ObjID) int { return class[a] - class[b] })
	return out
}

// sacAbilityOrder orders the abilities of a source activated inside a ward or
// "unless you pay" window: its sacrifice of another permanent comes last, or
// first when the payment needs it.
func (e *Engine) sacAbilityOrder(p state.PlayerID, source state.ObjID, abilities []*cards.SA) []*cards.SA {
	sac := func(ma *cards.SA) bool { return otherSacManaCost(e.manaAbilityCC(p, source, ma).Cost) }
	if !slices.ContainsFunc(abilities, sac) {
		return abilities
	}
	first := false
	if w := e.sacWindowFor(p, e.wardMana.cost, e.wardMana.obj); w != nil {
		first = w.class(source) == sacWindowSac
	}
	out := slices.Clone(abilities)
	slices.SortStableFunc(out, func(a, b *cards.SA) int {
		switch x, y := sac(a), sac(b); {
		case x == y:
			return 0
		case x == first:
			return -1
		}
		return 1
	})
	return out
}

// unlessCostPayable is pay.UnlessCostPayable with the sacrifices of other
// permanents counted: the gate the offer and the settlement share.
func (e *Engine) unlessCostPayable(p state.PlayerID, raw string, ctx *effects.Ctx, obj state.ObjID) bool {
	if pay.UnlessCostPayable(asPayer(e), p, raw, ctx, obj) {
		return true
	}
	cost, ok := ParseUnlessCost(strings.TrimSpace(raw))
	return ok && e.sacWindowFor(p, cost, obj) != nil
}
