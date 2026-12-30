package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// The counters a permanent enters with are put on it (CR 122.6), so "whenever
// counters are put on" watchers see its entry (gorge's entry counter notice).
// Permanents that enter at the same time see each other's (CR 603.2, 603.6a):
// Cursed Wombat returned together with Faithful Watchdog gives the dog its
// trigger, whichever of them the kernel moves first. gorge holds the notices of a
// zone batch until its last entrant is there (rules holdEntryCheck); here an
// earlier entrant's are fired again for the watchers a later one brings.

// genState.ctrEntry: 0 for an ordinary put, ctrEntryAll while an entrant's own
// counters are fired to every watcher, ctrEntryLate plus a slot while they are
// fired only to the watchers the permanent at that slot brought.
const (
	ctrEntryAll  uint8 = 1
	ctrEntryLate uint8 = 2
)

// fireEntryCounters fires the counters the permanent at sl, just entered, entered
// with. Its triggers are queued before the enters triggers, as gorge's notice
// follows the zone change event (Exemplar of Light before Dazzling Angel, the pair
// 13397). Counters of permanents that entered before it in the same event come
// first, for the watchers it brings.
//
//go:noinline
func (s *State) fireEntryCounters(k *prep, sl Slot) {
	if s.g.entFloor != 0 {
		var ord [MaxPerm]Slot
		var m slotMask
		for w := s.occ; w.any(); w = w.rest() {
			if e := w.first(); e != sl && s.entersBeside(e) && s.perms[e].gty&gtyFaceDown == 0 {
				m.set(e)
			}
		}
		if m.any() {
			for _, e := range ord[:s.listenerOrder(m, &ord)] {
				s.fireEntryCountersTo(k, e, ctrEntryLate+uint8(sl))
			}
		}
	}
	s.fireEntryCountersTo(k, sl, ctrEntryAll)
}

// fireEntryCountersTo fires the counters on the entrant at sl to the watchers to
// names. No batch marker: gorge's entry counter notices are events of their own
// with no action bracket, so each kind is its own CounterAddedAll event
// (trig_counteraddedall.go).
func (s *State) fireEntryCountersTo(k *prep, sl Slot, to uint8) {
	p := &s.perms[sl]
	var held ctrHeld
	for _, c := range held[:p.heldKinds(s, &held)] {
		if n := p.ctrN(s, int(c)); n > 0 && s.occ.has(sl) && kop.IsCounterKind(int(c)) {
			s.g.lastCK = kop.CounterKind(c)
			s.g.ctrEntry = to
			s.fireObj(k, kop.TrigCounterAddedOnce, sl, p.obj, p.ctrl, int16(n))
			s.g.ctrEntry = 0
		}
	}
}

// entryWatcher reports whether listener l may see the entry counters being fired:
// always, unless they are fired only to the watchers a later entrant brought, its
// own abilities and those it grants.
func (s *State) entryWatcher(l trigListener) bool {
	if s.g.ctrEntry < ctrEntryLate {
		return true
	}
	o := s.perms[s.g.ctrEntry-ctrEntryLate].obj
	return l.obj == o || l.host == o+1
}
