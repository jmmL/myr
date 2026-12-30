package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// DebugPipWindowGreedy keeps the battlefield-order window for a hybrid cast's pips even when it strands them (mutation tests).
var DebugPipWindowGreedy bool

// pipPlanPays looks at whether the window that is about to pay a lowered hybrid cast's pips would run dry, where games are played
// and not compared with gorge (Config.PlanFees). The window takes the sources in battlefield order, each for its lowest owed colour,
// so a land for {U} or {R} ahead of an Island gives the {U} and nothing is left for the {R}: Ulalek, Fused Atrocity was offered
// and then taken back though its caster could pay (CR 601.2g-h). The planner knows restricted mana too (restrView, CR 106.6). When it
// pays, its sources are tapped, their mana floats for the payment, and pipPlanPays reports true. Otherwise s is untouched.
//
//go:noinline
func (s *State) pipPlanPays(k *prep, e *stackEntry, cost *kop.ManaCost, clamp, anyColor bool) bool {
	if !s.planFees() || DebugPipWindowGreedy || s.convokePickCount() > 0 {
		return false // (the planner doesn't know the creatures already tapped for convoke or improvise, CR 702.51a)
	}
	p := e.ctrl
	t := s.fork()
	defer s.unfork()
	if ok, _ := t.windowTapUseful(k, p, cost, cost, clamp, anyColor, false, false); ok || t.winPaused() || t.manaAskWaiting() {
		return false // the window pays, or stops to ask
	}
	t.CopyFrom(s)
	if b := t.bld(); b.manaNP == 0 && b.bfl&bflPushed != 0 {
		b.manaNP = 1 + t.npend // what the taps queue outlives a reversed cast (windowTapWalk, CR 733.1)
	}
	var owed kop.ManaCost
	t.windowOwedCost(k, p, cost, &owed)
	if !t.tapForTry(k, p, &owed, 0, e.obj, anyColor) || t.g.stalled != s.g.stalled || t.manaAskWaiting() ||
		t.feeKills(p, s.pl[SeatIx(p)].life) || !t.loweredPoolPays(k, e, *cost, anyColor) {
		return false
	}
	s.CopyFrom(t)
	return true
}

// actPipPlanPays is pipPlanPays for an activated ability whose hybrid pips were announced (sl the source's slot, held: it taps for the
// ability's own {T}). Shilgengar, Sire of Famine's {W/B}{W/B}{W/B} announced as {W}{B}{B} beside three Swamps and Solar Transformer:
// the window took the Transformer's {C}, not the {W} its {E} pays for, and the activation was taken back (CR 601.2g-h, 602.2b).
//
//go:noinline
func (s *State) actPipPlanPays(k *prep, e *stackEntry, cost *kop.ManaCost, sl Slot, held bool) bool {
	if !s.planFees() || DebugPipWindowGreedy {
		return false
	}
	p, a := e.ctrl, &k.t.Cards[e.card].Abilities[e.ab]
	t := s.fork()
	defer s.unfork()
	if t.windowTapHeldOK(k, p, cost) || t.winPaused() || t.manaAskWaiting() {
		return false // the window pays, or stops to ask
	}
	t.CopyFrom(s)
	t.bld().holdSelf = held // the source has to tap for its own ability
	paid := t.tapForTry(k, p, cost, int(e.x), t.abilityHandExclude(k, e), false)
	if !paid { // the planner knows a source by its first ability only; this knows one that costs counters or {E}
		t.CopyFrom(s)
		t.bld().holdSelf = held
		fs := feeSearch{k: k, p: p, cost: xFolded(*cost, int(e.x)), life: s.pl[SeatIx(p)].life, stalled: s.g.stalled, nodes: spareNodes}
		paid = fs.counters(t, 0, feeCounters)
	}
	t.bld().holdSelf = s.bld().holdSelf
	if !paid || t.g.stalled != s.g.stalled || t.manaAskWaiting() || t.feeKills(p, s.pl[SeatIx(p)].life) {
		return false
	}
	if a.Cost.Flags&kop.CostSac != 0 { // a permanent sacrificed for mana does not pay the cost's sacrifice too (CR 601.2h)
		n := 0
		for m := t.ctrlM[p]; m.any(); m = m.rest() {
			if x := m.first(); (x != sl || a.Cost.Flags&kop.CostTap == 0) && t.matchPerm(k, a.Cost.Filter, x, p, sl) {
				n++
			}
		}
		if n < int(a.Cost.N) {
			return false
		}
	}
	c := xFolded(t.buildCost(k), int(e.x))
	if m := t.restrActNow(k, p); m != 0 {
		c = t.restrShortAdm(p, m, c)
	}
	if !t.poolPays(p, &c) {
		return false
	}
	s.CopyFrom(t)
	return true
}
