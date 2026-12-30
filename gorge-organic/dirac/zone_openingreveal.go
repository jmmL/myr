package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// The reveal form of the opening-hand ask (kop.CardDef.LeylineAb; Devourer of
// Destiny: "You may reveal this card from your opening hand. If you do, at the
// beginning of your first upkeep, ..."; CR 103.6, 603.7; gorge
// rules/opening_hand.go registerOpeningEffectTriggers). A yes leaves the card
// in the hand and registers its latent body LeylineAb-1 as a
// your-next-upkeep delayed program, which from before the first turn is that
// player's first upkeep.

// DebugOpeningRevealNoRegister drops the registration (mutation testing only:
// the lockstep must catch it).
var DebugOpeningRevealNoRegister bool

// leyReveal answers yes for a reveal-form card o; false when o is not one.
func (s *State) leyReveal(k *prep, o Obj) bool {
	ab := k.t.Cards[s.objs[o].card].LeylineAb
	if ab == 0 {
		return false
	}
	s.g.ley[1]++ // it stays in hand: ask the next one
	if DebugOpeningRevealNoRegister {
		return true
	}
	if s.g.ndp >= maxDProg {
		s.capFull(StallDProg)
		return true
	}
	d := dprog{card: s.objs[o].card, ab: ab - 1, ctrl: s.g.leyP, src: o, sv: s.objs[o].ver,
		n: 1 | uint8(kop.DelayYourUpkeep)<<dpWhenShift}
	d.objs[0] = NoObj
	s.g.dp[s.g.ndp] = d
	s.g.dpLKI[s.g.ndp] = 0
	s.g.ndp++
	return true
}
