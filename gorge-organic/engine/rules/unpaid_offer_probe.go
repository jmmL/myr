package rules

import (
	"fmt"
	"slices"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// A player proposes a spell or an ability first and activates mana abilities in
// the middle of it, after its modes, X and targets are announced (CR 601.2b-g,
// 602.2b). The priority menu offers only what the floating pool pays, so a caller
// that wants that order otherwise needs a planner's witness. These two pose the
// proposal itself: the play then runs the ordinary cast flow, whose own CR 601.2g
// window taps the sources and whose payment reverses the play when they fall short
// (CR 733.1). The bot menu check (dirac/oracle/botmenu.go) uses them on clones.

// unpaidPool is a pool that no cost outruns.
var unpaidPool = state.Mana{99, 99, 99, 99, 99, 99}

// PoseUnpaid rewrites the pending priority decision's options as if the player's
// pool paid for anything, with no planned payment beside them. It reports false,
// changing nothing, when no priority decision is pending. Call it on a clone and
// answer with SubmitUnpaid.
func (e *Engine) PoseUnpaid() bool {
	if e.pending == nil || e.pending.Kind != decision.KPriority {
		return false
	}
	e.unpaidProbe = true
	d := *e.pending
	pool := unpaidPool
	d.Options = e.legalActionsPriced(d.Acting(), &pool)
	d.PaymentActions, d.PaymentActionsBuilt = nil, true
	e.pending = &d
	return true
}

// PoseManaOf rewrites the pending priority decision's options as if the player held
// from's floating mana, spend restrictions included, on this board. It reports false,
// changing nothing, when no priority decision is pending. Call it on a clone and only
// read the options.
func (e *Engine) PoseManaOf(from *state.Player) bool {
	if e.pending == nil || e.pending.Kind != decision.KPriority {
		return false
	}
	d := *e.pending
	pl := &e.G.Players[d.Acting()]
	pl.Pool, pl.Snow, pl.PersistentMana, pl.CombatMana = from.Pool, from.Snow, from.PersistentMana, from.CombatMana
	pl.TypedMana, pl.ArtifactTyped, pl.SnowTyped = from.TypedMana, from.ArtifactTyped, from.SnowTyped
	pl.RestrictedMana = slices.Clone(from.RestrictedMana)
	d.Options = e.legalActionsPriced(d.Acting(), nil)
	d.PaymentActions, d.PaymentActionsBuilt = nil, true
	e.pending = &d
	return true
}

// UnpaidWindowOpen makes the payment window of the play SubmitUnpaid makes next list
// every source until it is answered Done, not only while mana is owed: a player may
// make more mana than the cost needs (CR 601.2g). Call it after PoseUnpaid.
func (e *Engine) UnpaidWindowOpen() { e.unpaidWindow = true }

// EndUnpaid makes a clone PoseUnpaid was called on an ordinary engine again, once
// the play it posed is paid.
func (e *Engine) EndUnpaid() { e.unpaidProbe, e.unpaidProposal, e.unpaidWindow = false, false, false }

// SubmitUnpaid is Submit for a decision PoseUnpaid posed. An activated ability
// arms no planned payment (armAbilityAutoPay), so its window asks for every source
// as a cast's does. An ask the play poses withholds no answer for want of mana: a
// source that sacrifices another permanent (Phyrexian Tower) is in no window census,
// and the payment still reverses a play it can't pay.
func (e *Engine) SubmitUnpaid(in decision.Intent) error {
	d := e.pending
	if d == nil || d.Kind != decision.KPriority {
		return fmt.Errorf("no priority decision pending")
	}
	e.unpaidProposal = true
	for i := range d.Options {
		if len(in.Choices) == 1 && d.Options[i].Index == in.Choices[0] && d.Options[i].Kind != "cast" {
			census := e.paidManaCensus
			e.paidManaCensus = false
			defer func() { e.paidManaCensus = census }()
			break
		}
	}
	return e.Submit(in)
}
