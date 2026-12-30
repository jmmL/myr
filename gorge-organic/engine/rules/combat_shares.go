package rules

import (
	"fmt"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// A combat damage division with more legal splits than maxDivisionOptions, or
// of more than maxListedDamage, has no option list. Its controller still
// divides it (CR 510.1c, 510.1d, 702.19b), one recipient at a time in the
// list's order: how much of what is left does this one get? A trampler that
// has given each earlier recipient lethal may leave some of the last one's
// over, and that tramples over. A recipient with one possible share is not
// asked about. Every legal split is reached by exactly one row of answers, and
// no row of answers reaches another.
//
// Option 0 is the share the rule gives (lethal, or what is left), the others
// ascend, so option 0 throughout is what the engine did before it asked. More
// than maxDivisionOptions shares are asked in two questions: first which block
// of maxDivisionOptions amounts, then the amount. dirac asks the same
// (dirac/combat_shares.go), option for option.

// maxListedDamage is the most damage a division is listed for: dirac's lists
// hold a share in a byte.
const maxListedDamage = 255

// listsDivision reports that the division of creature id's combat damage is
// posed as one list of whole splits.
func (e *Engine) listsDivision(id state.ObjID) bool {
	pw := e.combatDamageAmount(id)
	return pw <= maxListedDamage && e.divisionWays(id, e.divisionRecipients(id), pw) <= maxDivisionOptions
}

// divisionWays counts the legal splits of creature id's pw combat damage among
// recipients, saturating at maxDivisionOptions+1.
func (e *Engine) divisionWays(id state.ObjID, recipients []state.ObjID, pw int32) int {
	if e.tramplesOver(id) {
		return e.trampleDivisionCount(id, recipients, pw)
	}
	return e.divisionCount(recipients, pw)
}

// tramplesOver reports an attacking creature with trample: its division may
// leave an excess to what it attacks.
func (e *Engine) tramplesOver(id state.ObjID) bool {
	o := e.G.Obj(id)
	return o != nil && o.IsAttacking && e.hasKeywordH(id, kwhTrample)
}

// shareRange is one question about a share: the amounts lo to hi, and the
// rule's own.
type shareRange struct{ lo, hi, rule int32 }

// shareRangeOf is what recipient i may be given of left damage, when shares
// are the earlier recipients' and needs is what is lethal to each.
func shareRangeOf(left int32, shares, needs []int32, i int, trample bool) shareRange {
	r := shareRange{0, left, min(left, needs[i])}
	if i < len(needs)-1 {
		return r
	}
	// The last takes what is left, unless it may trample over.
	r.lo = left
	for j, s := range shares[:i] {
		trample = trample && s >= needs[j]
	}
	if trample {
		r.lo = min(left, needs[i])
	}
	r.rule = r.lo
	return r
}

// options lists the question's answers, the rule's first: an amount each, or a
// block of them when there are too many.
func (r shareRange) options() [][]int32 {
	size := int32(1)
	if r.hi-r.lo >= maxDivisionOptions {
		size = maxDivisionOptions
	}
	first := (r.rule - r.lo) / size
	out := [][]int32{nil}
	for j := int32(0); r.lo+j*size <= r.hi; j++ {
		o := []int32{r.lo + j*size, min(r.lo+j*size+size-1, r.hi)}
		if j == first {
			out[0] = o
		} else {
			out = append(out, o)
		}
	}
	return out
}

// askNextShare asks the divider of creature a's damage for the next share, or
// records the whole division and returns false when none is left to ask.
func (e *Engine) askNextShare(a state.ObjID) bool {
	c := &e.combatRound
	to, pw, trample := e.divisionRecipients(a), e.combatDamageAmount(a), e.tramplesOver(a)
	dt := e.hasKeywordH(a, kwhDeathtouch)
	needs := make([]int32, len(to))
	if trample {
		needs = e.trampleNeeds(a, to, dt)
	} else {
		for i, id := range to {
			needs[i] = max(e.lethalDamageNeed(id, dt), 0)
		}
	}
	left := pw
	for _, s := range c.shares {
		left -= s
	}
	for i := len(c.shares); i < len(to); i++ {
		r := shareRangeOf(left, c.shares, needs, i, trample)
		if c.shareBlock > 0 {
			r.lo = c.shareBlock - 1
			r.hi = min(r.hi, r.lo+maxDivisionOptions-1)
			if r.rule < r.lo || r.rule > r.hi {
				r.rule = r.lo
			}
		}
		if r.lo == r.hi {
			c.shares, c.shareBlock = append(c.shares, r.lo), 0
			left -= r.lo
			continue
		}
		e.askShare(a, to, i, left, r)
		return true
	}
	c.done = append(c.done, divChoice{attacker: a, amounts: c.shares})
	c.sharing, c.shares, c.shareBlock = false, nil, 0
	return false
}

// askShare poses the question r about recipient i's share.
func (e *Engine) askShare(a state.ObjID, to []state.ObjID, i int, left int32, r shareRange) {
	c := &e.combatRound
	chooser, among := e.divisionChooser(a)
	name := e.G.Obj(to[i]).Face().Name
	if len(to) > 1 {
		name = fmt.Sprintf("%s (%d of %d)", name, i+1, len(to))
	}
	c.sharing, c.askAttacker, c.askOptions = true, a, r.options()
	opts := make([]decision.Option, len(c.askOptions))
	for j, o := range c.askOptions {
		label := fmt.Sprintf("%d to %s", o[0], name)
		if o[0] != o[1] {
			label = fmt.Sprintf("%d-%d to %s", o[0], o[1], name)
		}
		opts[j] = decision.Option{Index: j, Kind: "division", Label: label, Obj: a, Player: chooser, Amount: int(o[0])}
	}
	e.choosing = chooseDamageDivision
	e.ask(&decision.Decision{Player: chooser, Kind: decision.KChoose, Min: 1, Max: 1,
		Prompt: fmt.Sprintf("turn %d — divide %s's combat damage among %s: %d left, how much to %s?", e.G.Turn,
			e.G.Obj(a).Face().Name, among, left, name), Options: opts, Source: a})
}

// answerShare records the answered share, or the block of amounts it lies in.
func (e *Engine) answerShare(o []int32) {
	c := &e.combatRound
	c.shareBlock = 0
	if o[0] != o[1] {
		c.shareBlock = o[0] + 1
	} else {
		c.shares = append(c.shares, o[0])
	}
	c.askOptions = nil
}
