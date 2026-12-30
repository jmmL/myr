package decision

import (
	"errors"
	"fmt"
	"slices"

	"github.com/adams-shaun/gorge/engine/state"
)

// DamageDivision describes a combat damage division ask (Decision.DamageDivision).
type DamageDivision struct {
	// Total is all the damage the asking creature deals.
	Total int `json:"total"`
	// Recipients are the creatures it is divided among: an attacker's blockers,
	// or the attackers a creature blocks.
	Recipients []DamageRecipient `json:"recipients"`
	// Splits holds, for each option by index, the damage it deals each
	// recipient. What a split leaves of Total tramples over.
	Splits [][]int `json:"splits"`
	// Trample reports an attacker with trample: once every recipient has lethal
	// damage, the rest may go to what it attacks.
	Trample bool `json:"trample,omitempty"`
	// FirstStrike reports the first-strike damage step, so a double striker's
	// two asks can be told apart.
	FirstStrike bool `json:"first_strike,omitempty"`
	// DefenderObj is the planeswalker or battle a trampling creature attacks. 0
	// with Trample means it attacks the player DefenderPlayer, unless
	// DefenderGone is set.
	DefenderObj    state.ObjID    `json:"defender_obj,omitempty"`
	DefenderPlayer state.PlayerID `json:"defender_player"`
	// DefenderGone reports that the planeswalker or battle a trampling creature
	// attacked has left: damage that tramples over is dealt to nothing.
	DefenderGone bool `json:"defender_gone,omitempty"`
	// Open reports a division with too many splits to list. Its one option is
	// the engine's own assignment; Intent.Division with that option chosen
	// answers with any other legal split.
	Open bool `json:"open,omitempty"`
}

// DamageRecipient is one creature of a DamageDivision.
type DamageRecipient struct {
	Obj state.ObjID `json:"obj"`
	// Lethal is the damage from this source that is lethal to it now: damage
	// already marked is taken off, and any damage from deathtouch is lethal.
	Lethal int `json:"lethal"`
}

// clone is an owned copy of d; nil stays nil.
func (d *DamageDivision) clone() *DamageDivision {
	if d == nil {
		return nil
	}
	c := *d
	c.Recipients = slices.Clone(d.Recipients)
	c.Splits = slices.Clone(d.Splits)
	for i, s := range c.Splits {
		c.Splits[i] = slices.Clone(s)
	}
	return &c
}

// validateDivision checks an answer that names its own shares. The shares are
// legal when they are the whole total, or when an excess tramples over past
// lethal damage to every recipient (CR 702.19b).
func (d *Decision) validateDivision(shares []int) error {
	div := d.DamageDivision
	if div == nil || !div.Open {
		return errors.New("this decision takes no damage shares")
	}
	if len(shares) != len(div.Recipients) {
		return fmt.Errorf("%d damage shares for %d creatures", len(shares), len(div.Recipients))
	}
	left, lethal := div.Total, true
	for i, n := range shares {
		if n < 0 || n > left {
			return fmt.Errorf("damage shares do not divide %d", div.Total)
		}
		left -= n
		lethal = lethal && n >= div.Recipients[i].Lethal
	}
	if left > 0 && !(div.Trample && lethal) {
		return fmt.Errorf("%d damage is not assigned", left)
	}
	return nil
}
