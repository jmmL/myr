package kgen

import "strings"

// pumpAmount lowers a pump's NumAtt$/NumDef$ (gorge pumpAmountText). CR
// 107.1b: a calculated amount below zero counts as zero, so "+X/+0 where X is
// its power" never shrinks a creature. The sign in the script is a direction,
// not part of the calculation: "-X" with a negative X is -0. Literals keep
// their sign, and the callers lower Double and Triple themselves (the rule
// exempts effects that double or set a power or toughness).
func (lc *lowerCtx) pumpAmount(raw string) (lValue, error) {
	v, err := lc.value(raw)
	if err != nil || !mayBeNegative(v) {
		return v, err
	}
	neg := strings.HasPrefix(strings.TrimSpace(raw), "-")
	if neg {
		v.Neg = !v.Neg
	}
	return lValue{Kind: vCompare, N: 0, Op: opGE, Neg: neg,
		Sub: []lValue{v, {Kind: vBranches, Sub: []lValue{v, cst(0)}}}}, nil
}

// mayBeNegative: v reads a power or toughness, or subtracts. Every other
// value is a count, which is never below zero, and lowers unwrapped.
func mayBeNegative(v lValue) bool {
	switch v.Kind {
	case vPowerOf, vToughnessOf, vSumPower, vRemLKIPT, vCardBasePower, vValidAgg:
		return true
	case vSum:
		return true
	}
	return v.Kind != vConst && v.Add < 0
}
