package kgen

import "strings"

// K:Emerge:<cost> (CR 702.119a; gorge rules/emerge.go): "You may cast this
// spell by sacrificing a creature and paying the emerge cost reduced by that
// creature's mana value." The kernel's emerge cast (dirac/kw_emerge.go) rides
// the may-flash action under the plain cast's timing; the sacrifice is the
// casualty-shaped election before the targets, and the reduction takes the
// sacrificed creature's mana value from the generic part only.

// lowerEmerge reads the printed emerge cost: space-separated generic and
// WUBRGC tokens only, gorge emergeCost's grammar. A colon tail is the quality
// of "emerge from [quality]" (CR 702.119b): `K:Emerge:5 B B:Artifact`
// (Crabomination) sacrifices an artifact. Any other quality refuses.
func (lc *lowerCtx) lowerEmerge(node, param string) {
	if lc.out.Emerge != nil {
		lc.refuseNode(node, "two Emerge keywords")
		return
	}
	s, quality, tail := strings.Cut(strings.TrimSpace(param), ":")
	s = strings.TrimSpace(s)
	ok := s != "" && (!tail || strings.TrimSpace(quality) == "Artifact")
	for _, tok := range strings.Fields(s) {
		if len(tok) == 1 && strings.ContainsAny(tok, "WUBRGC") {
			continue
		}
		for _, ch := range tok {
			if ch < '0' || ch > '9' {
				ok = false
			}
		}
	}
	if !ok {
		lc.refuseNode(node, "emerge cost %q", param)
		return
	}
	mc, err := parseManaCost(s)
	if err != nil || mc.X || mc.None {
		lc.refuseNode(node, "emerge cost %q", param)
		return
	}
	lc.out.Emerge, lc.out.EmergeArtifact = &mc, tail
}

// refuseEmergeCombos refuses Emerge beside any other cast cost route or cost
// announcement (the kernel's emerge cast prices one plain emerge cost of a
// single-face card), the refuseOfferingCombos shape.
func (lc *lowerCtx) refuseEmergeCombos() {
	out := lc.out
	if out.Emerge == nil {
		return
	}
	if out.Offering != nil || out.Kicker != nil || out.Multikicker != nil || out.Repeated != nil || out.Warp != nil || out.Plot != nil || out.Flashback != nil || out.SpellCost != nil || out.AltAddCost != nil ||
		out.Convoke || out.Improvise || out.Delve || out.Offspring != nil || out.Gift || out.MorphCost != nil || out.Sneak != nil || out.Bestow != nil || out.Impending != nil ||
		out.Mayhem != nil || out.Harmonize != nil || out.Madness != nil || out.Casualty != 0 || out.Bargain || out.OptCost != nil || out.Teamwork != 0 || out.Spree ||
		out.WebSling != nil || out.Evoke != nil || out.Dash != nil || out.MayFlash != nil || out.Buyback != nil || out.Entwine != nil || out.BeholdN != 0 {
		lc.refuseNode("K:Emerge", "Emerge beside an alternative or additional cost")
	}
	if len(lc.card.Faces) != 1 || lc.card.AlternateMode != "" {
		lc.refuseNode("K:Emerge", "Emerge on a multi-face card")
	}
}
