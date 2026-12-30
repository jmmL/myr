package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// "Becomes the target" triggers granted by a permanent that is sacrificed for the
// mana of the targeting play: Nadu, Winged Wisdom goes to Phyrexian Tower while its
// controller casts a spell at another of their creatures. The targets are chosen
// before the mana abilities are activated (CR 601.2c, 601.2g), so the creature
// became a target while it still had Nadu's ability, and the ability triggers. The
// kernel makes the mana before it asks for the targets (runPrefixesHeld), so it
// notes the grant as the permanent leaves and reads the note as the targets are
// chosen. A sacrifice made before the play began (its triggers resolved first) is
// no part of it and leaves no note.

// heldGrant is one granted BecomesTarget trigger of a permanent that left.
type heldGrant struct {
	host Obj    // the permanent
	key  Obj    // its limitHost word while it was there (the per-turn limit)
	card CardID // the card with the static
	ts   uint16 // the static's layer timestamp
	st   uint8  // the static's index on the card
	ctrl uint8
}

// maxHeldGrants bounds the notes of one play; one past it is a declared stop.
const maxHeldGrants = 4

// DebugNoHeldGrants forgets the grants of a permanent sacrificed for the play (mutation tests).
var DebugNoHeldGrants bool

// heldGrantNote notes the BecomesTarget triggers the permanent at sl grants, as it
// leaves for the mana of the play under way.
//
//go:noinline
func (s *State) heldGrantNote(k *prep, sl Slot) {
	r := s.sacRec()
	if r == nil || DebugNoHeldGrants {
		return
	}
	p := &s.perms[sl]
	c := s.cardAt(sl)
	cd := &k.t.Cards[c]
	lost := s.genLost(k, sl)
	for i := range cd.Abilities {
		a := &cd.Abilities[i]
		if a.Kind != kop.AbStatic || a.Static.Kind != kop.StatContinuous || a.Static.Grant == 0 || filterAttachedOnly(k.t, a.Static.Filter) ||
			!isBecomesTarget(&cd.Abilities[a.Static.Grant-1]) || lost && !keptOnLoss(k.t, a) ||
			!s.statCond(k, statSrc{a: a, sl: sl, ctrl: p.ctrl, obj: p.obj}) {
			continue
		}
		if int(r.nheld) >= maxHeldGrants {
			s.capFull(StallGrants)
			return
		}
		r.held[r.nheld] = heldGrant{host: p.obj, key: s.limitHost(p.obj + 1), card: c, ts: s.layerTs(sl), st: uint8(i), ctrl: p.ctrl} // code-ok: an object plus one, 0 = none
		r.nheld++
	}
}

// heldGrantsFire fires the noted triggers for the permanent at sl, a target of
// stack entry e.
//
//go:noinline
func (s *State) heldGrantsFire(k *prep, r *sacAskRec, sl Slot, e *stackEntry) {
	p := &s.perms[sl]
	n0 := s.npend
	for _, h := range r.held[:r.nheld] {
		cd := &k.t.Cards[h.card]
		st := &cd.Abilities[h.st].Static
		if !s.matchPermGen(k, st.Filter, sl, h.ctrl, NoSlot, layerKw) {
			continue
		}
		if lts, lost := s.lossAt(k, sl); lost && h.ts < lts {
			continue
		}
		a := &cd.Abilities[st.Grant-1]
		l := trigListener{obj: p.obj, sl: sl, ctrl: p.ctrl, card: h.card, ab: st.Grant - 1, host: h.host + 1, limit: h.key} // code-ok: an object plus one, 0 = none
		if s.btSrcOK(k, l, a, e) {
			s.objTrigGen(k, kop.TrigBecomesTarget, l, a, sl, p.obj, s.btTriggerPlayer(l, a, e, p.ctrl), 0)
		}
	}
	s.stampBtSA(e, n0)
}

// heldGrantsEnd drops the notes: the targets are chosen, or no play is under way.
func (s *State) heldGrantsEnd() {
	if r := s.sacRec(); r != nil && r.nheld != 0 {
		r.held, r.nheld = [maxHeldGrants]heldGrant{}, 0
	}
}
