package kgen

import "github.com/adams-shaun/gorge/engine/cards"

// castLockTargetPlayer lowers "target player can't cast spells this turn"
// (Orim's Chant): an Effect with its own one-player target, RememberObjects$
// Targeted, whose one static is a CantBeCast with Caster$ Player.IsRemembered.
// gorge's effectRememberedPlayers fixes the remembered player at resolution
// (CR 611.2c); the kernel creates the emblem for that player, so the static's
// caster reads as its own Caster$ You, as cantAttackRemembered's creatures do
// (lower_effectcantattackplayer.go). ok reports the Effect had this shape.
func (lc *lowerCtx) castLockTargetPlayer(ps *params, ss []cards.Static) (bool, error) {
	if ps.peek("ValidTgts") != "Player" || ps.peek("RememberObjects") != "Targeted" ||
		len(ss) != 1 || ss[0].Mode != "CantBeCast" || ss[0].Params["Caster"] != "Player.IsRemembered" {
		return false, nil
	}
	who, err := lc.objOrTarget(ps, "", zBattlefield)
	if err != nil {
		return true, err
	}
	if who.Kind != rTarget {
		return true, refuse("Effect CantBeCast over a remembered player without its own target")
	}
	if t := lc.ab.Targets[who.N]; t.F != nil && len(t.F.Clauses) != 0 || !t.Max.isConst() || t.Max.N != 1 {
		return true, refuse("Effect CantBeCast over a remembered player: the target is not one player")
	}
	eot, next, host, err := effectEmblemDuration(ps)
	if err != nil {
		return true, err
	}
	if next || host || !eot {
		return true, refuse("Effect CantBeCast over a targeted player with a next-turn or host-leaves Duration$")
	}
	s := ss[0]
	cp := make(map[string]string, len(s.Params))
	for k, v := range s.Params {
		cp[k] = v
	}
	cp["Caster"] = "You"
	s.Params = cp
	st, err := lc.effectEmblemStaticHost(s, false)
	if err != nil {
		return true, err
	}
	ps.consume("RememberObjects", "Name", "Image", "Stackable", "TgtPrompt")
	lc.out.Emblems = append(lc.out.Emblems, lEmblem{Statics: []lStatic{st}, UntilEOT: true})
	lc.emit(lInstr{Op: "CreateEmblem", Obj: who, C: len(lc.out.Emblems) - 1})
	return true, nil
}
