package dirac

import (
	"sync/atomic"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// A static SpellCast rider's timed Animate of the triggering spell
// (Thundermane Dragon's "If you cast a creature spell this way, it gains
// haste until end of turn"). gorge registers the timed grant on the spell,
// then carries it onto the permanent the spell becomes (CR 400.7a; see
// engine/effects/combatfx.go ExileOnMovedStackCarry and
// engine/rules/layers_effect.go spellCarrySweep). The kernel has no
// battlefield slot for a spell, so the trigger's OpOverride with
// B = kop.OvSpellCarry stamps the triggering spell entry instead
// (stackEntry.ov, the record index + 1) and resolve.go applies that record to
// the permanent as it enters (spellCarryEnter), with the until-end-of-turn
// flag the lowering proved.
//
// The record's source card rides the spell entry's etbX pair: a spell that
// also carries more than the pair of enters-with counter effects would fill
// etbX too, so that combination stalls (StallTables) instead of mixing the
// two. Only the AddKw-only Animate shape lowers to this arm
// (dirac/kgen/lower_statictrigger_spellcast.go).

// SpellCarryStats counts the lockstep test's coverage: rider records stamped
// on a spell and records applied as the permanent entered.
var SpellCarryStats struct {
	Stamped atomic.Int64
	Entered atomic.Int64
}

// DebugSpellCarryOff is TestDemoThundermaneMutation's switch: the stamped
// rider is not applied as the permanent enters, so the lockstep must diverge.
var DebugSpellCarryOff bool

// spellCarryOverride stamps the triggering spell's stack entry with override
// index in.C + 1 and the resolving trigger source's card (for the record's
// source). It reports whether a spell entry was stamped; a trigger object
// that is not a spell on the stack falls through to the ordinary OpOverride
// path.
//
//go:noinline
func (s *State) spellCarryOverride(k *prep, in *kop.Instr) bool {
	if in.C < 0 || int(in.C) >= len(k.t.Overrides) {
		s.capFull(StallTables)
		return true
	}
	if in.C >= 255 {
		// stackEntry.ov is one byte (index + 1): a table past 254 records
		// cannot name this one on a spell entry.
		s.capFull(StallTables)
		return true
	}
	o := s.res.e.trigObj
	if o == NoObj {
		return false
	}
	src := NoCard
	if s.res.e.obj != NoObj {
		src = s.objs[s.res.e.obj].card
	}
	for i := int(s.sp) - 1; i >= 0; i-- {
		e := &s.stack[i]
		if e.kind != seSpell || e.obj != o {
			continue
		}
		if e.ov != 0 {
			if e.ov == uint8(in.C)+1 {
				return true
			}
			s.capFull(StallTables) // two carried records on one spell
			return true
		}
		if e.etbX != [2]uint8{} {
			s.capFull(StallTables) // extra enters-with counter effects already own etbX
			return true
		}
		e.ov = uint8(in.C) + 1
		e.etbX[0], e.etbX[1] = uint8(src), uint8(src>>8)
		SpellCarryStats.Stamped.Add(1)
		return true
	}
	return false
}

// spellGrant is one ability a resolving cast trigger gave its own spell: the
// spell's object + 1 (0: free) and the effect's timestamp, its resolution's
// (CR 613.7).
type spellGrant struct {
	o  Obj
	ts uint16
}

// maxSpellGrants bounds the grants waiting on spells; a fifth stalls.
const maxSpellGrants = 4

// spellCarrySelf is OpOverride's OvSpellCarrySelf arm (Thief of Existence):
// the resolving cast trigger gives its own spell a triggered ability for
// good, and the permanent the spell becomes has it (CR 400.7a). The entry is
// stamped like spellCarryOverride's, and each grant keeps its own timestamp in
// genState.spGrant (a trigger that triggered twice gives the ability twice,
// Echoes of Eternity); the record's source is the spell's own card. A spell
// that has left the stack takes nothing.
//
//go:noinline
func (s *State) spellCarrySelf(k *prep, in *kop.Instr) {
	if in.C < 0 || int(in.C) >= len(k.t.Overrides) || in.C >= 255 {
		s.capFull(StallTables)
		return
	}
	for i := int(s.sp) - 1; i >= 0; i-- {
		e := &s.stack[i]
		if e.kind != seSpell || e.obj != s.res.e.obj {
			continue
		}
		switch {
		case e.ov == 0 && e.etbX == [2]uint8{}:
			e.ov, e.etbX = uint8(in.C)+1, [2]uint8{1}
			s.dropSpellGrants(e.obj) // an earlier cast of this card, countered
		case e.ov != uint8(in.C)+1:
			s.capFull(StallTables) // another carried record, or extra enters-with counter effects own etbX
			return
		}
		if !s.addSpellGrant(e.obj) {
			s.capFull(StallTables)
			return
		}
		SpellCarryStats.Stamped.Add(1)
		return
	}
}

// addSpellGrant records a grant to o at a new timestamp, after o's earlier
// ones. A record whose spell has left the stack is free.
func (s *State) addSpellGrant(o Obj) bool {
	n := 0
	for _, g := range s.g.spGrant {
		if g.o != 0 && s.objs[g.o-1].zone == kop.ZoneStack {
			s.g.spGrant[n] = g
			n++
		}
	}
	clear(s.g.spGrant[n:])
	if n == len(s.g.spGrant) {
		return false
	}
	s.g.spGrant[n] = spellGrant{o + 1, s.tick()}
	return true
}

func (s *State) dropSpellGrants(o Obj) {
	for i := range s.g.spGrant {
		if s.g.spGrant[i].o == o+1 {
			s.g.spGrant[i] = spellGrant{}
		}
	}
}

// spellCarryEnter applies the rider record stamped on the resolving spell e
// to the permanent at sl as it enters.
func (s *State) spellCarryEnter(k *prep, sl Slot, e *stackEntry) {
	if sl == NoSlot || e.ov == 0 || DebugSpellCarryOff {
		return
	}
	if k.t.Overrides[e.ov-1].Grant[0] != 0 { // spellCarrySelf's: only that arm's records grant an ability
		// each grant is older than an effect that took the abilities of
		// creatures away while the spell waited (Dress Down): stamp it as it
		// was given
		now := s.ts
		for _, g := range s.g.spGrant {
			if g.o == e.obj+1 {
				s.ts = g.ts - 1
				s.applyOverrideFl(k, sl, int(e.ov)-1, e.card, 0)
				SpellCarryStats.Entered.Add(1)
			}
		}
		s.ts = now
		s.dropSpellGrants(e.obj)
		return
	}
	src := CardID(e.etbX[0]) | CardID(e.etbX[1])<<8
	s.applyOverrideFl(k, sl, int(e.ov)-1, src, ovEOT)
	SpellCarryStats.Entered.Add(1)
}
