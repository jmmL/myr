package kgen

import (
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
)

// delayedGroupSacUnless reports a delayed group sacrifice its controller may
// buy off with energy equal to the group's mana value: "At the beginning of the
// next end step, sacrifice that token unless you pay an amount of {E} equal to
// its mana value" (Satya, Aetherflux Genius). The set is every token the copy
// made (a token doubler makes two), so the registration is the many-object
// program (kop.DpMany, up to four), which carries each object to both the
// sacrifice and the price (kernel trig_delayedsacenergy.go).
func delayedGroupSacUnless(exec *cards.SA) bool {
	if exec == nil || len(exec.Params) != 4 {
		return false
	}
	return exec.Params["Controller"] == "You" && exec.Params["UnlessPayer"] == "You" &&
		strings.HasPrefix(exec.Params["UnlessCost"], "PayEnergy<")
}
