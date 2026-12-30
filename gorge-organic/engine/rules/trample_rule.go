package rules

import (
	"slices"

	"github.com/adams-shaun/gorge/engine/state"
)

// RuleTrampleDivision is the pending division's option that assigns a trampling
// attacker's damage by rule, as the engine did before it asked (gorge
// da9135fbc0): lethal to each blocker in order, the rest to the defender. ok is
// false when the pending decision is no division by a trampling attacker and no
// question about one share of a division too large to list. A
// recording made before the ask is replayed with it (oracle.ScriptPolicy).
func (e *Engine) RuleTrampleDivision() (option int, ok bool) {
	d := e.Pending()
	if d == nil || len(d.Options) == 0 || d.Options[0].Kind != "division" {
		return 0, false
	}
	if e.combatRound.sharing {
		return 0, true // one share of a division of any creature's (combat_shares.go)
	}
	a := state.ObjID(d.Options[0].Obj)
	o := e.G.Obj(a)
	if o == nil || !o.IsAttacking || !e.hasKeywordH(a, kwhTrample) {
		return 0, false
	}
	blockers := e.divisionRecipients(a)
	want := make([]int32, len(blockers))
	left, dt := e.combatDamageAmount(a), e.hasKeywordH(a, kwhDeathtouch)
	for i, need := range e.trampleNeeds(a, blockers, dt) {
		want[i] = min(left, need)
		left -= want[i]
	}
	_, splits := e.divisionOptions(a)
	i := slices.IndexFunc(splits, func(s []int32) bool { return slices.Equal(s, want) })
	return i, i >= 0
}

// trampleNeeds is what trampling attacker a must assign each blocker before any
// damage may go past it (CR 702.19b): lethal, less damage already marked and
// less what other attackers assign the same blocker in this step (every
// attacker ahead of a, and those behind it that can only assign it).
func (e *Engine) trampleNeeds(a state.ObjID, blockers []state.ObjID, deathtouch bool) []int32 {
	out := make([]int32, len(blockers))
	for i, b := range blockers {
		need := max(e.lethalDamageNeed(b, false), 0)
		if need > 0 && !e.oldTrample && e.sharedBlocker(b) {
			need = e.lessAssignedOthers(a, b, need)
		}
		// Deathtouch makes any damage lethal, counted after the others'.
		if deathtouch {
			need = min(need, max(e.lethalDamageNeed(b, true), 0))
		}
		out[i] = need
	}
	return out
}

// sharedBlocker reports that b blocks two or more attackers.
func (e *Engine) sharedBlocker(b state.ObjID) bool { return len(e.blockedAttackers(b)) > 1 }

func (e *Engine) lessAssignedOthers(a, b state.ObjID, need int32) int32 {
	later := false
	for _, c := range e.G.Zone(state.ZBattlefield, e.G.Active) {
		if need <= 0 {
			break
		}
		if c == a {
			later = true
			continue
		}
		o := e.G.Obj(c)
		if o == nil || !o.IsAttacking || !e.actsThisDamageStep(c, e.combatRound.pass) || e.chosenElection(c) {
			continue
		}
		blockers := e.divisionRecipients(c)
		i := slices.Index(blockers, b)
		pw := e.combatDamageAmount(c)
		if i < 0 || pw <= 0 || later && (len(blockers) != 1 || e.hasKeywordH(c, kwhTrample)) {
			continue
		}
		give := int32(0)
		if div := e.chosenDivision(c); div != nil {
			if i < len(div) {
				give = div[i]
			}
		} else {
			trample, dt := e.hasKeywordH(c, kwhTrample), e.hasKeywordH(c, kwhDeathtouch)
			var needs []int32
			if trample {
				needs = e.trampleNeeds(c, blockers, dt)
			}
			left := pw
			for j, x := range blockers[:i+1] {
				n := int32(0)
				if trample {
					n = needs[j]
				} else {
					n = max(e.lethalDamageNeed(x, dt), 0)
				}
				give = min(left, n)
				if !trample && j == len(blockers)-1 {
					give = left
				}
				left -= give
			}
		}
		if give > 0 && e.hasKeywordH(c, kwhDeathtouch) {
			return 0
		}
		need -= give
	}
	return max(need, 0)
}
