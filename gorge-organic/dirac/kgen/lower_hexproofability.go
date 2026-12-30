package kgen

import (
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
)

// hexproofAbilityKind is the ability kind a K:Hexproof:<kind>:<display text>
// parameter names ("Activated", "Triggered"), or "" for any other hexproof.
func hexproofAbilityKind(param string) string {
	switch q, _, _ := strings.Cut(param, ":"); q {
	case "Activated", "Triggered":
		return q
	}
	return ""
}

// lowerHexproofFromAbilities lowers K:Hexproof:Activated / K:Hexproof:Triggered
// ("hexproof from activated and triggered abilities", Volatile Stormdrake, CR
// 702.11d) as the CantTarget static the kernel already judges by the targeting
// entry's kind: this permanent can't be the target of such abilities its
// controller's opponents control (gorge hexproofBlocksTarget over
// cantTargetValidSA). An effect that removes hexproof removes this too, so the
// static is marked (kop.CantTgtHexproof). The kernel plays no card that lets a
// player target as though a permanent had no hexproof.
func (lc *lowerCtx) lowerHexproofFromAbilities(kind string) {
	s := cards.Static{Mode: "CantTarget", Params: map[string]string{
		"Mode": "CantTarget", "ValidTarget": "Card.Self", "ValidSA": kind, "Activator": "Opponent", "Keyword": "Hexproof"}}
	lc.guard("K:Hexproof:"+kind, func() error { return lc.lowerStatic(s) })
}
