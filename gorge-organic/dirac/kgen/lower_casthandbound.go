package kgen

import (
	"strings"
)

// castHandBoundCondition lowers a self-ETB trigger body's "then if you cast
// it from your hand" (Amped Raptor): ConditionDefined$ TriggeredCard |
// ConditionPresent$ Card.wasCastFromYourHandByYou. gorge reads the entered
// permanent's kept CastInfo (cast from its owner's hand by the trigger's
// controller) as the node resolves; the permanent keeps it while it stays,
// and its LKI after it leaves, so the answer is the one it had as it entered.
// The kernel binds that answer into the pending trigger's x as it triggers
// (kop.Tf6CastHandBound, dirac/trig_castprovenance.go) and the condition
// reads x >= 1. ok is false for any other condition.
func (lc *lowerCtx) castHandBoundCondition(ps *params) (lCond, bool, error) {
	d, okD := ps.get("ConditionDefined")
	cp, okP := ps.get("ConditionPresent")
	if !okD || !okP || strings.TrimSpace(d) != "TriggeredCard" || strings.TrimSpace(cp) != "Card.wasCastFromYourHandByYou" {
		return lCond{}, false, nil
	}
	if cmp, ok := ps.get("ConditionCompare"); ok && strings.TrimSpace(cmp) != "GE1" && strings.TrimSpace(cmp) != "EQ1" {
		return lCond{}, true, refuse("ConditionPresent$ Card.wasCastFromYourHandByYou with ConditionCompare$ %q", cmp)
	}
	if lc.ab == nil || lc.ab.Trigger == nil || !lc.trigBody || lc.ab.Latent {
		return lCond{}, true, refuse("ConditionDefined$ TriggeredCard wasCastFromYourHandByYou outside a trigger body")
	}
	tr := lc.ab.Trigger
	self := tr.F != nil && tr.F.Players == 0 && len(tr.F.Clauses) == 1 && tr.F.Clauses[0].Flags&fSelf != 0
	if tr.Event != "ETB" || tr.Batch || !self {
		return lCond{}, true, refuse("wasCastFromYourHandByYou on a %s trigger's TriggeredCard", tr.Event)
	}
	if tr.XBound || tr.SpentBound || tr.ConvergeBound {
		return lCond{}, true, refuse("wasCastFromYourHandByYou beside a bound X, spend or converge")
	}
	ps.consume("ConditionDefined", "ConditionPresent", "ConditionCompare")
	tr.CastHandBound = true
	return lCond{Kind: cValue, A: lValue{Kind: vX}, Op: opGE, B: cst(1)}, true, nil
}
