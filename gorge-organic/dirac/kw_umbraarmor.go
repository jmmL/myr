package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Umbra armor (CR 702.89a, kop.KwUmbraArmor): "If enchanted permanent would
// be destroyed, instead remove all damage marked on it and destroy this
// Aura." gorge (engine/effects ReplaceUmbraArmor) consults the bearer's
// attached Auras at every destruction choke point after the R:Event$ Destroy
// lines, the regeneration shield and a shield counter: a destroy effect, a
// destroy-all, the lethal-damage sweep (a deathtouch mark included). It is not
// regeneration, so a can't-be-regenerated destruction does not stop it; it is
// one-shot (the Aura is the charge) and does not tap the bearer or remove it
// from combat. With several such Auras the bearer's controller picks the one
// destroyed (CR 616.1), and against a destroy effect the bearer's shield counter
// is one more choice, named by the bearer itself and listed first (CR 122.1c;
// a state-based destruction is no effect's result). The Auras are offered in the order of gorge's UmbraArmorAuras (seat
// order, then the battlefield list, which is the entry timestamp here). gorge
// asks before anything of the destruction or the state-based check is
// performed; the pick is marked on the Aura (umbraPicked) until it leaves. A
// destruction that reaches several Auras with no pick made stalls.
//
// Only the printed keyword is read: a granted umbra armor (Umbra Mystic) stays
// refused in kgen.

// kwUmbraArmor is the manifest keyword CardDef.UmbraArmor stands for.
const kwUmbraArmor = kop.KwUmbraArmor

// umbraPicked marks a picked Aura. It is pfLastBear's bit, as perm.flags has
// none free: that mark means something only for a permanent attached to nothing
// (attaching clears it), this one only for an Aura still attached.
const umbraPicked = pfLastBear

// prepUmbra sets genPrep.anyUmbra when a card is an umbra Aura.
func prepUmbra(t *kop.Table, g *genPrep) {
	for i := range t.Cards {
		if t.Cards[i].UmbraArmor {
			g.anyUmbra = true
		}
	}
}

// umbraAura is the Aura that answers for the permanent at host, or NoSlot:
// the one its controller picked, else the only one. An Aura in skip has
// already answered for another victim and does not answer again.
func (s *State) umbraAura(k *prep, host Slot, skip slotMask) Slot {
	var ord [MaxPerm]Slot
	n := s.umbraAuras(k, host, skip, &ord)
	if n == 0 {
		return NoSlot
	}
	for _, sl := range ord[:n] {
		if s.perms[sl].flags&umbraPicked != 0 {
			return sl
		}
	}
	if n > 1 && !s.out(s.perms[host].ctrl) {
		s.capFull(StallReplPlus) // a destruction path that doesn't pose the CR 616.1 choice
	}
	return ord[0]
}

// umbraAuras writes the Auras on the battlefield attached to host that carry
// umbra armor, by seat, then battlefield order. One that lost its abilities
// does not carry the keyword.
func (s *State) umbraAuras(k *prep, host Slot, skip slotMask, ord *[MaxPerm]Slot) int {
	if k.gen == nil || !k.gen.anyUmbra {
		return 0
	}
	var cand slotMask
	for m := s.occ.andNot(skip); m.any(); m = m.rest() {
		sl := m.first()
		if cd := &k.t.Cards[s.cardAt(sl)]; s.perms[sl].attached == host && cd.UmbraArmor && !s.genLost(k, sl) &&
			(!cd.UmbraIfCtrl || s.perms[sl].ctrl == s.perms[host].ctrl) {
			cand = cand.with(sl)
		}
	}
	n := 0
	if cand.any() {
		for p := uint8(0); p < MaxSeats; p++ {
			n = s.battlefieldOrder(p, cand.and(s.ctrlM[p]), ord[:], n)
		}
	}
	return n
}

// umbraOwes reports whether destroying the permanent at sl needs its
// controller's pick (gorge effects.UmbraChoiceOwed): two or more umbra Auras,
// or one beside a shield counter when an effect destroys it (byEffect), none
// picked yet, and nothing consulted before them takes the destruction.
func (s *State) umbraOwes(k *prep, sl Slot, noRegen, byEffect bool) bool {
	var ord [MaxPerm]Slot
	n := s.umbraAuras(k, sl, slotMask{}, &ord)
	if n == 0 || n < 2 && !(byEffect && s.umbraShield(k, sl)) {
		return false
	}
	for _, a := range ord[:n] {
		if s.perms[a].flags&umbraPicked != 0 {
			return false
		}
	}
	if byEffect && s.resArm().umbShd.has(sl) {
		return false
	}
	return s.kw(k, sl)&kop.KwIndestructible == 0 && s.destroyLineMatch(k, sl, !noRegen) == drNone &&
		(noRegen || !s.canRegen(sl))
}

// umbraShield reports whether the permanent at sl holds a shield counter that
// answers a destroy effect beside umbra armor.
func (s *State) umbraShield(k *prep, sl Slot) bool {
	return k.gen.anyRepl&rbShield != 0 && s.shieldN(sl) > 0
}

// umbraChosen reports whether host's controller picked an umbra Aura for its
// destruction, so its shield counter stays.
func (s *State) umbraChosen(k *prep, host Slot) bool {
	if k.gen == nil || !k.gen.anyUmbra || s.shieldN(host) <= 0 {
		return false
	}
	var ord [MaxPerm]Slot
	for _, a := range ord[:s.umbraAuras(k, host, slotMask{}, &ord)] {
		if s.perms[a].flags&umbraPicked != 0 {
			return true
		}
	}
	return false
}

// umbraFirstOwed is the first of victims owing a pick, the active player's
// permanents first (CR 101.4), or NoSlot.
func (s *State) umbraFirstOwed(k *prep, victims slotMask, noRegen, byEffect bool) Slot {
	q := s.aliveFrom(s.active)
	for i := uint8(0); i < q.n; i++ {
		if s.out(q.s[i]) {
			continue
		}
		var ord [MaxPerm]Slot
		n := s.battlefieldOrder(q.s[i], victims.and(s.ctrlM[q.s[i]]), ord[:], 0)
		for _, sl := range ord[:n] {
			if s.umbraOwes(k, sl, noRegen, byEffect) {
				return sl
			}
		}
	}
	return NoSlot
}

// umbraOptions poses the pick for the casualty at host (gorge
// effects.UmbraDecision, a "counter_pick").
func (s *State) umbraOptions(k *prep, host Slot, d *Decision, byEffect bool) {
	d.Sub = ChGenBolster
	if byEffect && s.umbraShield(k, host) {
		d.add(MakeAction(AkChoose, TCode(s.perms[host].obj), 0, 0))
	}
	var ord [MaxPerm]Slot
	for _, a := range ord[:s.umbraAuras(k, host, slotMask{}, &ord)] {
		d.add(MakeAction(AkChoose, TCode(s.perms[a].obj), 0, 0))
	}
}

func (s *State) umbraMark(a Action) {
	sl := s.objs[Obj(a.Source())].slot
	s.touchSl(sl)
	s.perms[sl].flags |= umbraPicked
}

// umbraSBAOwed is the lethal-damage casualty of this state-based check owing
// a pick (sbaBoard's lethal test, read without applying anything).
func (s *State) umbraSBAOwed(k *prep) (uint8, Slot) {
	var die slotMask
	for m := s.occ; m.any(); m = m.rest() {
		sl := m.first()
		p := &s.perms[sl]
		if p.damage == 0 && p.flags&pfDeathtouched == 0 || s.typesAt(k, sl)&kop.TCreature == 0 {
			continue
		}
		pw, tough := s.pt(k, sl)
		if tough <= 0 {
			continue
		}
		lethal, _ := s.lethalThresholdFor(k, sl, pw, tough, p.damage)
		if s.damageAt(sl) >= lethal || p.flags&pfDeathtouched != 0 {
			die = die.with(sl)
		}
	}
	sl := s.umbraFirstOwed(k, die, false, false)
	if sl == NoSlot {
		return 0, NoSlot
	}
	return s.perms[sl].ctrl, sl
}

func (s *State) umbraSBAOptions(k *prep, d *Decision) {
	p, host := s.umbraSBAOwed(k)
	d.Kind, d.Player = DkChoose, p
	s.umbraOptions(k, host, d, false)
}

// applyUmbraSBA marks the pick; the next state-based check performs it.
func (s *State) applyUmbraSBA(a Action) {
	s.umbraMark(a)
	s.ctl = ctlPriority
}

// umbraVictims is what a Destroy or DestroyAll instruction would destroy.
func (s *State) umbraVictims(k *prep, in *kop.Instr) (hit slotMask, noRegen bool) {
	e := &s.res.e
	if in.Op == kop.OpDestroyAll {
		src := s.objRef(k, kop.RefSelf)
		if in.C&kop.DestroyAllChosenOrder != 0 {
			for i := 0; i < int(s.g.nchosen); i++ {
				if o := s.g.chosen[i]; s.objs[o].zone == kop.ZoneBattlefield && s.matchPerm(k, in.F, s.objs[o].slot, e.ctrl, src) {
					hit = hit.with(s.objs[o].slot)
				}
			}
			return hit, false
		}
		for m := s.occ; m.any(); m = m.rest() {
			if sl := m.first(); s.matchPerm(k, in.F, sl, e.ctrl, src) {
				hit = hit.with(sl)
			}
		}
		return hit, in.C&2 != 0 // seat-ok: an instruction flag bit
	}
	noRegen = in.C&1 != 0 // seat-ok: an instruction flag bit
	if sl := s.objRef(k, in.Obj); sl != NoSlot {
		hit = hit.with(sl)
	}
	// the other objects of a multi-object target slot (leaveTogether's walk)
	if t, ok := tgtSlot(in.Obj); ok && !s.g.inLoop {
		i := uint8(t)
		saveT, saveV, saveBad := e.tgt[i], e.tver[i], s.res.bad
		for j := 0; j < int(s.xtOf(e).n); j++ {
			if s.xtOf(e).slot[j] != i || !s.xtLegalRes(k, e, j, i) {
				continue
			}
			e.tgt[i], e.tver[i] = s.xtOf(e).code[j], s.xtOf(e).ver[j]
			s.res.bad &^= 1 << i
			if sl := s.objRef(k, in.Obj); sl != NoSlot {
				hit = hit.with(sl)
			}
		}
		e.tgt[i], e.tver[i], s.res.bad = saveT, saveV, saveBad
	}
	return hit, noRegen
}

// umbraResAsk suspends a destroy instruction on the first pick it still owes.
//
//go:noinline
func (s *State) umbraResAsk(k *prep, in *kop.Instr) bool {
	hit, noRegen := s.umbraVictims(k, in)
	sl := s.umbraFirstOwed(k, hit, noRegen, true)
	if sl == NoSlot {
		return false
	}
	s.res.ask, s.res.askP = raGenUmbra, s.perms[sl].ctrl
	return true
}

// umbraResOptions poses raGenUmbra: the umbra Aura destroyed in a bearer's
// place, or its shield counter spent (gorge "umbra_armor").
//
//kmanifest:askopts raGenUmbra
func (s *State) umbraResOptions(k *prep, d *Decision) {
	hit, noRegen := s.umbraVictims(k, &s.prog(k)[s.res.pc])
	s.umbraOptions(k, s.umbraFirstOwed(k, hit, noRegen, true), d, true)
}

// umbraResAnswer marks the pick and runs the instruction again, which asks
// the next one or destroys.
//
//kmanifest:askapply raGenUmbra
func (s *State) umbraResAnswer(k *prep, a Action) {
	hit, noRegen := s.umbraVictims(k, &s.prog(k)[s.res.pc])
	if host := s.umbraFirstOwed(k, hit, noRegen, true); host != NoSlot && Obj(a.Source()) == s.perms[host].obj {
		s.resArm().umbShd.set(host) // the shield counter (destroySparedIn, shieldAll spend it)
	} else {
		s.umbraMark(a)
	}
	s.res.ask = raNone
	s.runProg(k)
}

// umbraHeal is the replacement's first half: all damage and the deathtouch
// mark leave host (gorge removes the Damage and the "Deathtouched" counter,
// which stays listed at 0).
func (s *State) umbraHeal(host Slot) {
	p := &s.perms[host]
	s.touchSl(host)
	if p.flags&pfDeathtouched != 0 {
		p.cseen |= cseenDT
	}
	p.damage = 0
	p.flags &^= pfDeathtouched | pfDtMore
}

// umbraSpare applies umbra armor to the destruction of the permanent at host:
// true when an Aura answered, the damage gone and the Aura destroyed
// instead (destroySpared, after the shield counter).
//
//go:noinline
func (s *State) umbraSpare(k *prep, host Slot) bool {
	return s.umbraSpareIn(k, host, slotMask{})
}

// umbraSpareIn is umbraSpare for a batch of simultaneous departures: when the
// Aura is itself one of the victims (CR 702.89a; a spell destroying the Aura
// and the creature it enchants at the same time), the save still applies but
// the Aura's own departure is the batch's, so it is not left here.
func (s *State) umbraSpareIn(k *prep, host Slot, batch slotMask) bool {
	aura := s.umbraAura(k, host, slotMask{})
	if aura == NoSlot {
		return false
	}
	s.umbraHeal(host)
	if !batch.has(aura) {
		s.leaveParked(k, aura)
	}
	return true
}

// umbraBatch is umbraSpare for the state-based sweep: the Aura is returned,
// not moved, so the pass's batch destroys it with the pass's other
// casualties (the caller adds it to its dying set). NoSlot when none answers.
//
//go:noinline
func (s *State) umbraBatch(k *prep, host Slot) Slot {
	aura := s.umbraAura(k, host, slotMask{})
	if aura != NoSlot {
		s.umbraHeal(host)
	}
	return aura
}

// umbraAll is OpDestroyAll's umbra pass (after shieldAll): each victim of hit
// that an Aura answers leaves hit and the Aura joins it. The answers are read
// from the pre-batch board, as gorge effDestroyAll's pre-read does (CR
// 702.89a): an Aura that is itself a victim still answers when its bearer's
// turn comes, whichever of the two the seat/battlefield order visits first.
// Only an Aura already consumed as an answer is skipped, so it saves at most
// one bearer.
//
//go:noinline
func (s *State) umbraAll(k *prep, hit slotMask) slotMask {
	return s.umbraAllIn(k, hit, nil)
}

// umbraAllIn is umbraAll; u records each host -> Aura answer so the caller's
// departure walk can put the Aura at its host's position (gorge's
// effDestroyAll destroys it while it processes that victim).
func (s *State) umbraAllIn(k *prep, hit slotMask, u *umbraOrder) slotMask {
	if k.gen == nil || !k.gen.anyUmbra {
		return hit
	}
	var ord [MaxPerm]Slot
	n := 0
	for p := uint8(0); p < MaxSeats; p++ {
		n = s.battlefieldOrder(p, hit.and(s.ctrlM[p]), ord[:], n)
	}
	out := hit
	var gone slotMask // Auras already consumed as an answer
	for _, sl := range ord[:n] {
		if gone.has(sl) {
			continue
		}
		aura := s.umbraAura(k, sl, gone)
		if aura == NoSlot {
			continue
		}
		s.umbraHeal(sl)
		if u != nil {
			u.add(sl, aura)
			if hit.has(aura) {
				u.victim = u.victim.with(aura) // destroyed in the batch anyway: it keeps its own place when it comes first
			}
		}
		out = out.without(sl).with(aura)
		gone = gone.with(aura)
	}
	return out
}

// umbraOrder records the Auras an umbra armor answer destroyed in their
// hosts' place, so the departure order build can put each at its host's
// position in that seat's battlefield walk (gorge's replaceSBADestruction /
// effDestroyAll destroys the Aura while it processes that victim). Fixed
// size: no State field and no allocation.
//
// victim holds the recorded Auras that were also victims of the batch: gorge's
// victim loop reaches such an Aura at its own place when that comes before its
// host's (replaceUmbraArmor then leaves the already-moved Aura alone), so only
// a host that comes first takes it (umbraMoves).
type umbraOrder struct {
	pairs  [MaxPerm][2]Slot
	n      int
	victim slotMask
}

// add records that host was saved by destroying aura.
func (u *umbraOrder) add(host, aura Slot) {
	u.pairs[u.n] = [2]Slot{host, aura}
	u.n++
}

// auraOf returns the Aura an umbra armor answer destroyed in host's place,
// when the order build puts it there (umbraMoves).
func (s *State) auraOf(u *umbraOrder, host Slot) (Slot, bool) {
	for i := 0; i < u.n; i++ {
		if u.pairs[i][0] == host {
			return u.pairs[i][1], s.umbraMoves(u, i)
		}
	}
	return NoSlot, false
}

// umbraMoves reports whether pair i's Aura is emitted at its host's position:
// always, unless the Aura is itself a victim of the batch and gorge's victim
// walk (seat order, then battlefield order) reaches it before the host.
func (s *State) umbraMoves(u *umbraOrder, i int) bool {
	host, aura := u.pairs[i][0], u.pairs[i][1]
	if !u.victim.has(aura) {
		return true
	}
	ph, pa := s.perms[host].ctrl, s.perms[aura].ctrl
	if ph != pa {
		return ph < pa
	}
	var two [2]Slot
	s.battlefieldOrder(ph, slotBit(host).with(aura), two[:], 0)
	return two[0] == host
}

// DebugUmbraOwnSlotOrder (TestUmbraArmorGraveyardOrderMutation) restores the
// old order build: an umbra-spared Aura enters the graveyard at its own
// battlefield position instead of its host's.
var DebugUmbraOwnSlotOrder bool

// sbaSpare offers a lethal-damage casualty at sl to umbra armor (gorge
// replaceSBADestruction), true when it took the destruction: the Aura joins
// die, to be destroyed with the pass's other casualties, and is recorded so the
// order build puts it at sl's place in the walk. A shield counter does not
// answer: only a destruction that is the result of an effect spends it (CR
// 122.1c).
func (s *State) sbaSpare(k *prep, sl Slot, die *slotMask, umbra *umbraOrder) bool {
	if aura := s.umbraBatch(k, sl); aura != NoSlot {
		*die = die.with(aura) // CR 702.89a: the damage left with the keyword's use
		umbra.add(sl, aura)
		return true
	}
	return false
}

// shieldUmbraAllIn is OpDestroyAll's pass after regeneration: each victim
// holding a shield counter loses one instead, then each an umbra Aura answers
// keeps living and the Aura is destroyed instead; u records the umbra answers
// for the caller's departure walk.
func (s *State) shieldUmbraAllIn(k *prep, hit slotMask, u *umbraOrder) slotMask {
	if k.gen != nil && k.gen.anyRepl&rbShield != 0 {
		hit = s.shieldAll(k, hit) // CR 122.1c
	}
	return s.umbraAllIn(k, hit, u)
}

// shieldUmbraAllLeave runs OpDestroyAll's shield and umbra pass and moves the
// remaining victims, each umbra-spared Aura at its host's position (gorge's
// effDestroyAll destroys it while processing that victim).
func (s *State) shieldUmbraAllLeave(k *prep, hit slotMask) {
	var u umbraOrder
	hit = s.shieldUmbraAllIn(k, hit, &u)
	s.leaveAllUmbra(k, hit, kop.ZoneGraveyard, &u)
}
