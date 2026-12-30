package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// "This ability triggers only twice each turn" (kop.Tf6TwicePerTurn beside
// kop.TfOncePerTurn; gorge ActivationLimit$ 2, triggerActivationLimitAllows).
// The used pool keeps one record per line, source object and granting
// permanent: the first trigger appends it, the second raises usedTwiceBit on
// its host word, and only a record with the bit withholds the line. A dropped
// trigger (CR 733.1) takes back the newer use first.

// usedTwiceBit marks a usedRec whose line has triggered twice this turn. A
// host word is limitHost's (0: none), below the bit.
const usedTwiceBit Obj = 1 << 15

// DebugLimitHostNoVer is the mutation: a granted line's record names the
// granting permanent by object number alone.
var DebugLimitHostNoVer bool

// limitHost is the host word of a per-turn or per-game limit record: the
// granting permanent's object plus one (0: the object's own line) with six
// bits of its version, for a permanent that left and came back is a new object
// whose ability has not triggered (CR 400.7: Nadu, Winged Wisdom blinked). An
// object plus one stays below 1<<9 (MaxObj).
func (s *State) limitHost(host Obj) Obj {
	if host == 0 || DebugLimitHostNoVer {
		return host
	}
	return host | Obj(s.objVer(host-1)&0x3F)<<9 // code-ok: six version bits packed above the object
}

// listenerLimit is limitHost of listener l's granting permanent.
func (s *State) listenerLimit(l trigListener) Obj {
	if l.limit != 0 {
		return l.limit
	}
	return s.limitHost(l.host)
}

const _ = uint(1<<9 - 1 - MaxObj) // limitHost's object bits

// DebugTwiceIsOnce makes a twice-each-turn line stop after its first trigger,
// the mutation proof. Never set in production.
var DebugTwiceIsOnce bool

// trigTwice reports a line limited to two triggers each turn.
func trigTwice(a *kop.Ability) bool {
	return a.Trig.Flags6&kop.Tf6TwicePerTurn != 0 && !DebugTwiceIsOnce
}

// trigTurnSpent reports whether listener l's per-turn trigger limit is reached.
func (s *State) trigTurnSpent(l trigListener, a *kop.Ability) bool {
	if a.Trig.Flags&kop.TfOncePerTurn == 0 {
		return false
	}
	host := s.listenerLimit(l)
	if trigTwice(a) {
		return s.usedThisTurnBy(l.obj, l.ab, host|usedTwiceBit)
	}
	return s.usedThisTurnBy(l.obj, l.ab, host)
}

// markTrigTurn records one trigger of a per-turn limited line.
func (s *State) markTrigTurn(l trigListener, a *kop.Ability) {
	host := s.listenerLimit(l)
	if trigTwice(a) {
		for i := 0; i < int(s.g.nused); i++ {
			if r := &s.g.used[i]; r.obj == l.obj && r.ab == l.ab && r.host == host && r.ver == s.objVer(l.obj) {
				r.host |= usedTwiceBit
				return
			}
		}
	}
	s.markUsedBy(l.obj, l.ab, host)
}

// unmarkTrigTurn takes back one trigger of a per-turn limited line.
func (s *State) unmarkTrigTurn(a *kop.Ability, o Obj, ab uint8, host Obj) {
	host = s.limitHost(host)
	if trigTwice(a) {
		for i := int(s.g.nused) - 1; i >= 0; i-- {
			if r := &s.g.used[i]; r.obj == o && r.ab == ab && r.host == host|usedTwiceBit {
				r.host = host
				return
			}
		}
	}
	s.unmarkUsedBy(o, ab, host)
}

// panharmEchoTwice is panharmEcho for a twice-each-turn line: each additional
// time passes and spends the limit again (gorge queueTriggerLimited), so at
// most one follows the original.
func (s *State) panharmEchoTwice(k *prep, l trigListener, a *kop.Ability, tobj Obj, who uint8, n uint16) {
	if s.trigTurnSpent(l, a) || s.panharmEchoes(k, l, panharmEv(a), tobj, who) == 0 {
		return
	}
	if int(s.npend) >= MaxPending {
		s.capFull(StallPending)
		return
	}
	s.pend[s.npend] = s.pend[n]
	s.npend++
	s.pendHi = max(s.pendHi, s.npend)
	s.markTrigTurn(l, a)
}
