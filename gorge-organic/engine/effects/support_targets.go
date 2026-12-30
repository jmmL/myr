package effects

import (
	"maps"

	"github.com/adams-shaun/gorge/engine/cards"
)

// SupportTargetSA returns sa unchanged unless its PutCounter body carries
// Support$ N. CR 701.41a: Support N is "put a +1/+1 counter on each of up to N
// [other] TARGET creatures", so the creatures are targets wherever the
// instruction sits: a spell announces them while casting (CR 601.2c), an
// activated ability at activation (CR 602.2b), and a triggered ability as it
// goes on the stack (CR 603.3d) -- never as a resolution choice. Forge's
// CountersPutEffect Support branch installs TargetMin 0 / TargetMax N /
// ValidTgts for the same reason.
//
// The engine's generic targeting machinery already owns the ask, the recording
// and the CR 608.2b recheck. This helper gives it the target declaration the
// Support keyword implies: a clone of the ability with
// ValidTgts$/TargetMin$/TargetMax$ synthesized (the SA's own Choices$ spec when
// it has one, else the CR 701.41a split -- a true instant/sorcery spell's
// "Creature", a permanent's "Creature.+Other"). The clone is only ever handed
// to a targeting read; the parsed ability and its cached facts are untouched.
func SupportTargetSA(sa *cards.SA, f *cards.Face) *cards.SA {
	if sa == nil {
		return sa
	}
	if !IsPutCounter(sa) {
		return sa
	}
	pc := PutCounterOf(sa)
	if !pc.Support.Present {
		return sa
	}
	spec := pc.Choices // as putCounterSupport reads it
	if spec == "" {
		spec = "Creature.+Other"
		if sa.KindCode() == cards.SAKindSpell && f != nil && (f.IsInstant() || f.IsSorcery()) {
			spec = "Creature"
		}
	}
	max := pc.Support.Text
	if max == "" {
		max = "1"
	}
	clone := *sa
	clone.Params = maps.Clone(sa.Params)
	if clone.Params == nil {
		clone.Params = map[string]string{}
	}
	clone.SetParam(cards.PKValidTgts, spec)
	clone.SetParam(cards.PKTargetMin, "0")
	clone.SetParam(cards.PKTargetMax, max)
	return &clone
}
