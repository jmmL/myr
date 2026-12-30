package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Exalted counters (CR 122.1b): each exalted counter on a permanent gives it
// its own instance of exalted (CR 702.83a, 113.2c), Emissary of Soulfire's
// "put an exalted counter on target creature you control". gorge derives one
// Exalted keyword per counter (chars appendCounterKeyword) and queues the
// derived instances beyond the printed lines in its keyword walk
// (rules/melee.go checkGrantedAttackPumpTriggers, exalted_granted.go), the walk
// a granted Exalted takes too: so the kernel lists one granted-exalted trigger
// per counter, in slotTriggers' place for that walk. The trigger is the
// latent "GrantedExalted" shape kgen gives the card that puts the counter
// (kop.Ability.ExaltedTrig), wherever that card now is: the counters keep
// their meaning after it leaves.

// prepExaltCtr records the first card of the table that carries the
// exalted trigger shape.
func prepExaltCtr(g *genPrep, c *kop.CardDef, id CardID) {
	if g.exaltCtr {
		return
	}
	for j := range c.Abilities {
		if a := &c.Abilities[j]; a.ExaltedTrig && a.Kind == kop.AbTriggered {
			g.exaltCtr, g.exaltCard, g.exaltAb = true, id, uint8(j)
			return
		}
	}
}

// exaltCtrHosts adds to m the battlefield permanents that hold an exalted
// counter: listeners of the attack event.
func (s *State) exaltCtrHosts(k *prep, m slotMask) slotMask {
	for x := s.occ; x.any(); x = x.rest() {
		if sl := x.first(); s.perms[sl].ctrN(s, int(kop.CtrExalted)) > 0 {
			m = m.with(sl)
		}
	}
	return m
}

// maxExaltCtr is gorge's bound on the instances one permanent's counters give
// (chars maxCounterInstances).
const maxExaltCtr = 256

// exaltCtrTriggers lists the slot's exalted-counter instances, one per counter.
// A loss of all abilities takes them only when the effect is newer than the
// exalted counters (CR 613.7, gorge appendNewerCounterKeywords: the counter's
// grant has the counter's timestamp, so a counter put on after an Aura's "loses
// all abilities" keeps its exalted; exp 179 ev7 std-mh3 pair 740, Utter
// Insignificance). The counters of a kind share the latest one's timestamp
// (CR 613.7c, ctrStampedAgain), so the loss takes all of them or none.
func (s *State) exaltCtrTriggers(k *prep, sl Slot, ev func(a *kop.Ability) bool, f func(l trigListener, a *kop.Ability)) {
	p := &s.perms[sl]
	n := min(p.ctrN(s, int(kop.CtrExalted)), maxExaltCtr)
	if n <= 0 {
		return
	}
	if s.genLost(k, sl) {
		if ts, lost := s.lossAt(k, sl); lost && !s.exaltCtrNewer(p, ts) {
			return
		}
	}
	g := k.gen
	a := &k.t.Cards[g.exaltCard].Abilities[g.exaltAb]
	if !ev(a) {
		return
	}
	for ; n > 0; n-- {
		f(trigListener{obj: p.obj, sl: sl, ctrl: p.ctrl, card: g.exaltCard, ab: g.exaltAb}, a)
	}
}

// exaltCtrNewer reports whether p holds an exalted counter put on after
// timestamp ts (ctrKwNewer's read, for the one kind).
func (s *State) exaltCtrNewer(p *perm, ts uint16) bool {
	for i := range p.ck {
		if p.ck[i] == uint16(kop.CtrExalted) && p.cn[i] != 0 && p.cs[i] > ts {
			return true
		}
	}
	for _, e := range s.ctrOverOf(p.obj, 0) {
		if e.kind == uint16(kop.CtrExalted) && e.n != 0 && e.ts > ts {
			return true
		}
	}
	return false
}
