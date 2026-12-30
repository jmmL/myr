package kgen

import (
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
)

// effectCantChangeLifeStatic lowers the Effect-delivered "your life total
// can't change" (CR 119.7, 119.8; Teferi's Protection) to the CantChangeLife
// static the emblem carries for its Duration$: the kernel's playerBanned
// reads it as a gain ban, loseLife skips the loss, and the payment readers
// price no positive life (static_cantchangelife.go). The keys are gorge
// effects.CantChangeLifeParamsReadable's; ValidPlayer$ You is the one scope
// the corpus spells (the emblem's player).
//
// Damage to the player is still dealt (CR 120.3a): both engines keep its
// lifelink, damage triggers and commander damage and skip only the loss, so no
// protection is needed beside it (Flare of Fortitude).
func (lc *lowerCtx) effectCantChangeLifeStatic(s cards.Static) (lStatic, error) {
	keys := map[string]bool{"Mode": true, "ValidPlayer": true, "Description": true, "Secondary": true}
	for k := range s.Params {
		if !keys[k] {
			return lStatic{}, refuse("Effect static CantChangeLife param %s", k)
		}
	}
	if v := strings.TrimSpace(s.Params["ValidPlayer"]); v != "You" {
		return lStatic{}, refuse("Effect static CantChangeLife ValidPlayer %q", v)
	}
	return lStatic{Kind: "CantChangeLife", Flags: []string{"BanYou"}}, nil
}
