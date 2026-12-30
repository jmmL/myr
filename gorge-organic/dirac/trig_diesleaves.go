package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A permanent's death is one ChangesZone event in gorge, whose triggers are
// walked listener by listener (rules forEachObject): each permanent's own
// triggers, Dies and Leaves lines together in ability order, and then the
// triggers granted to it (CR 603.3b, 613.7). Firing the Dies event and then
// the Leaves one, each over all listeners, lists every Dies trigger ahead of
// every Leaves trigger: Marionette Apprentice's before the Nadier's
// Nightblade that entered first, and a granted Dies trigger (Perigee
// Beckoner's "when this creature dies, return it") ahead of the host's own
// Leaves trigger (Syr Vondam's "dies ... while its power is 4 or greater").
// When both events can have a listener, they are walked as one. A dies trigger
// that works from a graveyard, a command zone's and an emblem's follow the
// battlefield's triggers of both events.

// DebugDiesBeforeLeaves is the mutation switch: without a granted Dies trigger
// every Dies trigger is queued before every Leaves one
// (TestMH3LastCardsMutations).
var DebugDiesBeforeLeaves bool

// diesLeavesMerged reports whether fireLeave walks a death's Dies and Leaves
// triggers as one pass: both events have a listener, or a Dies trigger with no
// battlefield subscription, granted or in a graveyard, exists. Otherwise the
// two walks list the same triggers in the same order.
func (s *State) diesLeavesMerged(k *prep) bool {
	g := k.gen
	return g != nil && (g.anyLatentDies || !DebugDiesBeforeLeaves &&
		(g.graveDies || s.evLive(kop.TrigLeaves) && (s.evLive(kop.TrigDies) || g.embObjEv&(1<<kop.TrigDies) != 0)))
}

// fireDiesLeaves enqueues the Dies and Leaves triggers of the permanent at
// evSl that was put into a graveyard (leaveAmt the Leaves line's zone amount),
// then a creature's graveyard Dies triggers, then the command zone's and the
// emblems' Dies and Leaves triggers.
//
//go:noinline
func (s *State) fireDiesLeaves(k *prep, evSl Slot, evObj Obj, evCtrl uint8, leaveAmt int16, creature bool) {
	m := s.subs[kop.TrigDies].or(s.subs[kop.TrigLeaves]).and(s.occ)
	m = s.grantTrigHosts(k, m)
	if k.gen.gainsTrigEv&(1<<kop.TrigDies|1<<kop.TrigLeaves) != 0 {
		m = s.gainsTrigHosts(k, m) // trig_gainedtrig.go
	}
	if k.gen.anyBatch || k.gen.anyPanharm {
		s.g.batchLatch |= batchGrave // as fireLeavesBatched: the destination is a graveyard
	}
	var ord [MaxPerm]Slot
	n := s.listenerOrder(m, &ord)
	for _, sl := range ord[:n] {
		s.slotTriggers(k, sl, func(a *kop.Ability) bool {
			return a.Trig.Event == kop.TrigDies || a.Trig.Event == kop.TrigLeaves
		}, func(l trigListener, a *kop.Ability) {
			if a.Trig.Event == kop.TrigDies && a.Trig.Flags2&kop.Tf2ToGraveHalf != 0 {
				return // fires from the removal point (fireToGraveDies, CR 603.6c)
			}
			amt := int16(0)
			if a.Trig.Event == kop.TrigLeaves {
				amt = leaveAmt
			}
			s.objTrigGen(k, a.Trig.Event, l, a, evSl, evObj, evCtrl, amt)
		})
	}
	if creature && k.gen.graveDies {
		s.fireGraveDies(k, evSl)
	}
	for _, ev := range [2]kop.TrigEvent{kop.TrigDies, kop.TrigLeaves} {
		amt := int16(0)
		if ev == kop.TrigLeaves {
			amt = leaveAmt
		}
		s.eachCommandTrigger(k, ev, func(l trigListener, a *kop.Ability) {
			s.objTrigGen(k, ev, l, a, evSl, evObj, evCtrl, amt)
		})
		if k.gen.embObjEv&(1<<ev) != 0 {
			s.fireEmblemsObj(k, ev, evSl, evObj)
		}
	}
	s.g.batchLatch &^= batchGrave
}
