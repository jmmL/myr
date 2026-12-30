package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// countRefMatchesBF is CondRefMatches under Zone ZoneBattlefield: a
// ConditionDefined$ Remembered group whose ConditionPresent$ carries
// +inZoneBattlefield (gorge wordInZone) counts only the remembered objects on
// the battlefield that match F (Planar Genesis: "if you don't [put the land
// onto the battlefield], put a card into your hand"). kgen sets the zone only
// over RefRemembered.
func (s *State) countRefMatchesBF(k *prep, r kop.Ref, f kop.FilterID, ctx evalCtx) int {
	if r != kop.RefRemembered {
		return s.countRefMatches(k, r, f, ctx)
	}
	n := 0
	for i := 0; i < int(s.g.nrem); i++ {
		ob := &s.objs[s.g.rem[i]]
		if ob.zone == kop.ZoneBattlefield && s.matchPermGen(k, f, ob.slot, ctx.ctrl, ctx.srcSl, layerFull) {
			n++
		}
	}
	return n
}
