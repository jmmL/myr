package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// The emerge cast that first sacrifices a mana source wearing a bestowed creature.
//
// An Eldrazi Spawn wears a bestowed Nyxborn Hydra. Sacrificed for {C} before the cast, it leaves the Hydra a creature again (CR
// 702.103f, 704.5m), which the player may then sacrifice for Twisted Riddlekeeper's emerge. The permanent is chosen as the cast is
// announced (CR 702.119a, 601.2b), so the mana ability comes before the cast (CR 605.3a); no payment inside the cast finds it.
// gorge's prefix search does (potential_script.go), so the cast is on both menus and is played as that sequence.

// DebugNoEmergeFreed leaves the cast out (mutation testing only).
var DebugNoEmergeFreed bool

// freedStep is the source's activation before the cast: a granted {T} ability of its own (gi, tapCol; gi < 0: none), then its
// sacrifice for sacCol.
type freedStep struct {
	sl             Slot
	gi             int16
	tapCol, sacCol uint8
}

// offerEmergeFreed offers mode of hand card o's emerge cast when one such source pays for it.
//
//go:noinline
func (s *State) offerEmergeFreed(k *prep, d *Decision, p uint8, o Obj, c CardID, mode uint8) {
	if _, ok := s.emergeFreedStep(k, p, o, c, mode); ok {
		d.add(MakeAction(AkMayFlash, TCode(o), 0, mode))
	}
}

// emergeFreedPrefix makes the activations before the emerge cast a that only they pay: more than one when a second such source
// wears the creature to sacrifice and the first one's mana is needed too.
//
//go:noinline
func (s *State) emergeFreedPrefix(k *prep, a Action, p uint8) (ran bool) {
	o, mode := Obj(a.Source()), a.Mode()
	if a.Kind() != AkMayFlash || DebugNoEmergeFreed || s.offerM&offerNoFreed != 0 || !k.gen.anyBestow || mode&emergeViaBits != 0 || emergeFaceAct(a) || s.objs[o].zone != kop.ZoneHand {
		return false
	}
	c := s.objs[o].card
	if !emergeActs(k, a, c) {
		return false
	}
	for s.anyFreedHost(p, k).any() && !s.emergeOffered(k, p, o, c, mode) {
		st, ok := s.emergeFreedStep(k, p, o, c, mode)
		if !ok {
			return ran
		}
		sp0, held := s.sp, s.payHeld()
		s.emergeFreedDo(k, p, st)
		if s.npend != 0 && held {
			// made before the cast, not while it is paid: its triggers don't wait
			s.pool.payHold = nil
			s.resolvePrefixPlay(k, a, p, sp0, !k.cards[c].instant && !s.castFlash(k, p, c))
			s.pool.payHold = s
		}
		ran = true
	}
	return ran
}

// emergeOffered: the cast is payable from this position without such a source.
func (s *State) emergeOffered(k *prep, p uint8, o Obj, c CardID, mode uint8) bool {
	var av avail
	var d Decision
	s.availFor(k, p, &av)
	s.offerEmergePaid(k, &d, p, o, c, &av, mode, false, false)
	if d.N == 0 || !s.offerAll(p) || DebugEmergeFreedTapsLoose || !s.tapPays(k, p, c, o, s.objs[o].zone == kop.ZoneHand) {
		return d.N != 0
	}
	// The credit for convoke and improvise (altTapsPay) counts the Spawn's {C} and takes the Spawn as the emerge sacrifice too, and
	// an artifact's tap beside its mana: only a cast played to its end tells whether this position pays (CR 601.2h).
	act := d.Options[0]
	if ok, known := s.freedKnown(act); known {
		return ok
	}
	t := s.fork()
	defer s.unfork()
	t.offerM |= offerNoFreed
	w := trialStates.Get().(*State)
	ok := t.finishes(&w, act, p)
	trialStates.Put(w)
	s.freedKeep(act, ok)
	return ok
}

// freedMemo holds emergeOffered's trials for the lines of one finishes, which all start from the same position: without it each of
// some twenty lines plays the same trials again, 6 s for one cast beside two Idols of False Gods.
type freedMemo struct {
	on  bool // a finishes is running its lines on this pool
	n   int
	act [freedMemoMax]Action
	ok  [freedMemoMax]bool
	pos [freedMemoMax]*State
}

const freedMemoMax = 12

// freedKnown is the verdict kept for a from this very position.
func (s *State) freedKnown(a Action) (ok, known bool) {
	if s.pool == nil || !s.pool.freed.on {
		return false, false
	}
	m := &s.pool.freed
	for i := range m.n {
		if m.act[i] == a && m.pos[i].SameGame(s) {
			return m.ok[i], true
		}
	}
	return false, false
}

// freedKeep keeps it until that finishes ends.
func (s *State) freedKeep(a Action, ok bool) {
	if !s.pool.freed.on || s.pool.freed.n == freedMemoMax {
		return
	}
	m := &s.pool.freed
	if m.pos[m.n] == nil {
		m.pos[m.n] = new(State)
	}
	m.pos[m.n].CopyFrom(s)
	m.act[m.n], m.ok[m.n] = a, ok
	m.n++
}

// offerNoFreed, the bit of offerM after the seats', marks a play tried without emergeFreedPrefix.
const offerNoFreed = 1 << 4

// DebugEmergeFreedTapsLoose takes the credit's word (mutation test only).
var DebugEmergeFreedTapsLoose bool

// anyFreedHost is p's sources of mana by their own sacrifice that wear a bestowed permanent of p.
func (s *State) anyFreedHost(p uint8, k *prep) (hosts slotMask) {
	return s.anyFreedHostOf(p, k, true)
}

// anyFreedHostOf is anyFreedHost; with own false the bestowed permanent may be anyone's (a target, not a sacrifice).
func (s *State) anyFreedHostOf(p uint8, k *prep, own bool) (hosts slotMask) {
	auras := s.ctrlM[p]
	if !own {
		auras = s.occ
	}
	for m := auras; m.any(); m = m.rest() {
		sl := m.first()
		if h := s.perms[sl].attached; h != NoSlot && s.ctrlM[p].has(h) && k.t.Cards[s.cardAt(sl)].HasBestow && s.bestowAttached(k, sl) && s.sacSelfMana(k, h) {
			hosts = hosts.with(h)
		}
	}
	return hosts
}

// emergeFreedStep finds the first activation after which the cast is payable, the colours the emerge cost names first.
func (s *State) emergeFreedStep(k *prep, p uint8, o Obj, c CardID, mode uint8) (st freedStep, ok bool) {
	if DebugNoEmergeFreed || s.castHeldOut(o) {
		return st, false
	}
	cost, a := emergeActCost(&k.t.Cards[c], mode), MakeAction(AkMayFlash, TCode(o), 0, mode)
	var cols [kop.NumManaKinds]uint8
	n := 0
	for _, named := range [2]bool{true, false} {
		for i := range cols {
			if (cost.Pips[i] != 0) == named {
				cols[n] = uint8(i)
				n++
			}
		}
	}
	try := func(st freedStep) bool {
		t := s.fork()
		defer s.unfork()
		t.emergeFreedDo(k, p, st)
		if t.npend != 0 {
			t.resolvePrefixPlay(k, a, p, s.sp, !k.cards[c].instant && !s.castFlash(k, p, c)) // what it set off resolves before a sorcery-speed cast (CR 117.1a)
			if t.over || t.ctl != ctlPriority || t.npend != 0 {
				return false
			}
		}
		if t.over || t.g.stalled != 0 {
			return false
		}
		if t.emergeOffered(k, p, o, c, mode) {
			return true
		}
		if !k.tapMana || !t.scriptTapX(k, p).any() {
			return false
		}
		var d Decision
		t.priorityOptions(k, &d) // Phyrexian Tower may take the freed creature
		return hasOption(&d, a)
	}
	for m := s.anyFreedHost(p, k); m.any(); m = m.rest() {
		sl := m.first()
		pc := s.manaPCAt(k, sl)
		mask := s.srcMaskAt(pc, sl)
		for _, sc := range cols {
			if mask&(1<<sc) == 0 {
				continue
			}
			if st := (freedStep{sl: sl, gi: -1, sacCol: sc}); try(st) {
				return st, true
			}
			if !pc.manaSacOnly || len(k.gen.grantPC) == 0 || !s.grantTapNow(k, sl) || !s.grantMay(k, sl) || k.gen.anyCantAct && s.actForbidden(k, sl, true) {
				continue
			}
			var gi [maxGrants]int16
			for i, n := 0, s.grantIdxs(k, sl, &gi); i < n; i++ {
				g := s.grantView(k.gen, gi[i], sl)
				if !g.manaTap || g.manaSac || g.manaSacOnly || grantHasCost(g) || !s.grantCostPayable(k, p, g) {
					continue
				}
				gm := s.srcMaskAt(g, sl)
				for _, tc := range cols {
					if st := (freedStep{sl: sl, gi: gi[i], tapCol: tc, sacCol: sc}); gm&(1<<tc) != 0 && try(st) {
						return st, true
					}
				}
			}
		}
	}
	return st, false
}

// emergeFreedDo plays st: each ability is activated at priority, so the state-based check follows (CR 117.5, 704.3).
func (s *State) emergeFreedDo(k *prep, p uint8, st freedStep) {
	sl, si := st.sl, SeatIx(p)
	if st.gi >= 0 {
		g := s.grantView(k.gen, st.gi, sl)
		s.perms[sl].flags |= pfTapped
		s.touchSl(sl)
		s.manaTapped(k, sl)
		s.poolAdd(p, int(st.tapCol), int(g.manaN))
		s.artTag(k, p, sl, int(st.tapCol))
	}
	pc := *s.manaPCAt(k, sl)
	if !pc.manaSacOnly {
		s.perms[sl].flags |= pfTapped
		s.touchSl(sl)
		s.manaTapped(k, sl)
	}
	s.poolAdd(p, int(st.sacCol), int(pc.manaN))
	s.artTag(k, p, sl, int(st.sacCol))
	if k.gen.anyTapExtra && !pc.manaSacOnly {
		xv := s.srcExtraPick(k, sl, &pc, int(st.sacCol))
		s.addXv(si, &xv)
	}
	s.grantSacDo(k, sl)
}
