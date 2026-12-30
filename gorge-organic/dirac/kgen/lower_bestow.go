package kgen

import (
	"fmt"
	"strings"
)

// bestowKeyword lowers K:Bestow:<cost> (CR 702.103a; gorge rules/bestow.go).
// The cost is a plain mana cost, one {X} allowed (gorge announces it through
// the ordinary X machinery; Nyxborn Hydra's X G G), plus an optional fixed
// CollectEvidence<N> part (1 <= N <= 255; Detective's Phoenix's
// "R CollectEvidence<6>"). A ":" rider (Forge metadata), hybrid/twobrid/XX/XXX
// symbols and any other non-mana part refuse. The card must be an Enchantment
// Creature printed without a spell ability or Aura subtype, and without
// another alternative hand cost beside it.
func (lc *lowerCtx) bestowKeyword(param string) error {
	if param == "" || strings.Contains(param, ":") {
		return fmt.Errorf("bestow cost %q", param)
	}
	c, err := lc.cost(param)
	if err != nil {
		return fmt.Errorf("bestow cost %q: %w", param, err)
	}
	mc := c.Mana
	if mc.None {
		mc = manaCost{}
	}
	if mc.XX || mc.XXX || len(mc.Hybrid) != 0 || len(mc.Twobrid) != 0 {
		return fmt.Errorf("bestow cost %q", param)
	}
	rest := c
	rest.Mana = manaCost{}
	ev := rest.EvidenceN
	rest.EvidenceN = 0
	if ev < 0 || ev > 255 || !rest.pureMana() || (c.Mana.None && ev == 0) {
		return fmt.Errorf("bestow cost %q", param)
	}
	if lc.out.Types&tCreature == 0 || lc.out.Types&tEnchantment == 0 {
		return fmt.Errorf("bestow on a non-Enchantment-Creature")
	}
	if lc.out.Warp != nil || lc.out.Sneak != nil || lc.out.Plot != nil || lc.out.Bestow != nil {
		return fmt.Errorf("bestow beside another alternative cost")
	}
	f, err := lc.filter("Creature")
	if err != nil {
		return err
	}
	lc.out.Bestow = &mc
	lc.out.BestowEvidence = uint8(ev)
	lc.out.BestowT = &lTarget{F: f, Zone: zBattlefield, Mode: -1, Min: cst(1), Max: cst(1)}
	return nil
}
