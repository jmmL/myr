package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Escalate (CR 702.120a): a modal spell's additional cost, paid once for each
// mode chosen beyond the first (CardDef.Escalate). It rides Spree's machinery
// (HasModeCost with every CardDef.ModeCost zero; kw_spree.go): the cast is
// offered on its printed cost, the chosen modes' total adds (modes-1) copies
// of the escalate cost (buildCost0 through spreeCost), and a mode is offered
// at the mode step only while the set picked so far plus it can be paid, which
// is gorge's castModeAsk clamp of the ask's Max to one plus the escalations
// the floating pool and the cast's tap and delve credit can afford (the
// CR 601.2g window that taps the lands comes after the modes; the cost depends
// on the count alone, so the clamp and the one-by-one offer agree). The first
// mode is never withheld for its price.

// escalateCost adds the escalate cost for each mode of the set beyond the
// first to c.
func escalateCost(cd *kop.CardDef, mode uint8, c kop.ManaCost) kop.ManaCost {
	for n := bits.OnesCount8(mode & 0x0f); n > 1; n-- {
		c = addCost(c, cd.Escalate)
	}
	return c
}

// escalateModeAffordable: mode m can join the modes picked so far, the pool
// and the cast's tap and delve credit paying the printed cost plus the escalate
// cost for each mode beyond the first.
//
//go:noinline
func (s *State) escalateModeAffordable(k *prep, m int) bool {
	e := &s.bld().e
	if e.mode&0x0f == 0 {
		return true // the first mode costs nothing extra (gorge: Min 1)
	}
	saved := e.mode
	e.mode = saved | 1<<m
	c := s.buildCost(k)
	e.mode = saved
	// the taps and graveyard cards a convoke, improvise or delve announced
	// after the modes can still pay with (CR 601.2b, 702.51a, 702.66a; gorge
	// countCandPayable), as multikickMax credits them: Party Thrasher's convoke
	// on Collective Resistance cast from exile
	fromHand := s.castFromHandBy(e, e.ctrl)
	c = s.convokeCreditFrom(k, e.ctrl, e.card, e.obj, fromHand, c)
	c = s.gateDelveCredit(k, e.ctrl, e.card, e.obj, fromHand, c)
	anyColor := s.bld().bfl&bflAnyColor != 0
	if s.windowPoolPays(e.ctrl, &c, anyColor) {
		return true
	}
	if !s.escalatesFromSources() {
		return false
	}
	av := s.availForModes(k)
	return av.affords(&c, pipMaskOf(&c), 0) || anyColor && av.affordsAnyColor(&c, 0)
}

// DebugEscalatePoolOnly has the floating mana alone pay for the modes beyond
// the first everywhere (mutation tests).
var DebugEscalatePoolOnly bool

// escalatesFromSources: the spell being cast has escalate, and games are
// played, not compared with gorge (Config.PlanFees). The modes are chosen
// before any mana is made (CR 601.2b, 601.2f-g), so the untapped sources count
// for each mode, the lands wait for the choice (xAskedFirst) and the planner
// pays for all the modes at once. The count can price one permanent twice;
// dropDeadEnds takes out a mode that no payment completes.
func (s *State) escalatesFromSources() bool {
	return s.planFees() && !DebugEscalatePoolOnly && s.buildLive() && s.bld().e.kind == seSpell && s.k().t.Cards[s.bld().e.card].HasEscalate
}

// modesUnsettled: the next question of the build may be one more mode of an
// escalate spell whose lands wait for the modes.
func (s *State) modesUnsettled(k *prep) bool {
	b := s.bld()
	if b.stage != bsModes || b.modesN == 255 || !s.escalatesFromSources() {
		return false
	}
	a := s.buildAbility(k)
	if a == nil {
		return false
	}
	pick, _, _ := s.modesPick(k, a)
	if b.modesN >= pick {
		return false
	}
	_, n := s.charmModesOpen(k, a, b.e.mode)
	return n > 0
}

// escalatePlanPay taps the planner's sources for cost, the price of the chosen
// modes, and reports whether there is a plan; where the planner has none, a
// source's second ability is tried too (Solar Transformer's colour for energy,
// tapFitPay). The window that pays it otherwise
// takes the first useful source, whatever the hand still needs.
func (s *State) escalatePlanPay(k *prep, e *stackEntry, cost kop.ManaCost, anyColor bool) bool {
	short := s.restrAdmShortCost(k, e, cost)
	return s.tapForTry(k, e.ctrl, &short, 0, e.obj, anyColor) || s.tapFitPay(k, e, &cost, &cost, slotMask{}, anyColor)
}
