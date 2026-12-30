package dirac

import (
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/paysolve"
)

// Stage 1 of the one-payment-solver design (paysolve/DESIGN.md): the solver
// as a second judge of the engine's plays. Nothing in the engine calls it.
//
// The question has two halves. What the cost IS comes from the engine's own
// announcement, walked on a rich twin: a copy of the position whose player has
// more floating mana than any cost, so every play and answer the rules allow
// is posed and no payment gets in the way (RichTwin, PayAt). Whether the board
// PAYS it is the solver's (PayProblem, paysolve.Solve), which reads the real
// position's mana abilities one by one and none of the engine's payment code.

// richPool is the twin's floating mana of each type.
const richPool = 25

// DebugPayHook, when set, sees a build at the point where its whole cost is
// announced and nothing of it is paid (bsPay). True stops the step there. It
// is not shown the step's Decision: that would move every one to the heap.
var DebugPayHook func(s *State) bool

// RichTwin makes w the twin of s for player p.
func (s *State) RichTwin(w *State, p uint8) {
	w.CopyFrom(s)
	w.offerM |= offerTrial
	w.cfg |= cfgNoElide
	for c := range w.pl[p].pool {
		w.pl[p].pool[c] = richPool
	}
}

// PayAt is the cost of the play the twin has announced.
type PayAt struct {
	Cost    paysolve.Cost
	Owed    map[Obj]paysolve.Owed // what it does with permanents
	Taps    uint8                 // 1: convoke, 2: improvise
	desc    payDesc
	taps    []Obj          // permanents the cost taps, whatever else it does with them
	shown   map[Slot]uint8 // the cards each reveal-for-mana source can show (Rosheen)
	ridden  bool           // Cost.Ridden holds the pips
	stays   Slot           // 1 + the permanent that alone lets the spell be paid by tapping permanents, 0: none. It isn't given up for mana
	staying bool           // payPerm reads that one
	given   uint8          // the bits of Taps that permanent alone gives
	lean    bool           // a permanent is announced to be tapped for the spell by one of those
	restr   uint8          // the floating restricted batches it may spend
	refs    *[]payRef      // set: payPerm notes the ability behind each use, and keeps them apart
	uses    []paysolve.Use // room for the boards read with it
	Bad     string         // a cost the model does not hold
}

// PayAtNow reads the twin at DebugPayHook. The non-mana parts are what the
// engine's own payment then does: PayAtDone compares the twin after it.
func (w *State) PayAtNow() (pa PayAt) {
	k := w.k()
	b := w.bld()
	e := &b.e
	p := SeatIx(e.ctrl)
	var c kop.ManaCost
	if e.kind == seAbility {
		c = w.buildCostCharge(k)
	} else {
		c = w.buildCost(k)
	}
	if c.Snow > 0 {
		pa.Bad = "snow"
	}
	if c.Tb != 0 {
		pa.Bad = "a two-or-colour symbol not announced"
	}
	c0 := c
	c = c.AtX(int(e.x))
	pc := &pa.Cost
	pc.X = c.Generic - min(c.Generic, c0.Generic)
	if e.kind == seSpell && w.convokePickCount() > 0 {
		c = w.convokeApplyPicks(k, c) // announced already
		pc.X = min(pc.X, c.Generic)
	}
	pc.Generic = c.Generic
	for _, h := range c.Hyb {
		if h != 0 {
			pc.Hybrid = append(pc.Hybrid, paysolve.Mask(h)&paysolve.AnyType)
		}
	}
	anyCol := b.bfl&bflAnyColor != 0
	for t, n := range c.Pips {
		if (anyCol || b.convC) && t < 5 {
			m := paysolve.AnyType
			if !anyCol {
				m = 1<<t | paysolve.C // colourless mana as though it were any colour (Abstruse Appropriation)
			}
			for ; n > 0; n-- {
				pc.Hybrid = append(pc.Hybrid, m)
			}
			continue
		}
		pc.Pips[t] = n
	}
	if e.kind == seSpell {
		cd := &k.t.Cards[e.card]
		hand := w.castFromHandBy(e, e.ctrl)
		if cd.Harmonize && e.flags&sfFlashback != 0 {
			pa.Bad = "harmonize"
		}
		if w.hasConvoke(k, p, e.card, e.obj, hand) {
			pa.Taps |= 1
		}
		if w.isImprovise(k, p, e.card, e.obj, hand) {
			pa.Taps |= 2
		}
		if pa.Taps != 0 {
			sl, given := w.tapGranter(k, p, e, hand)
			pa.stays, pa.given, pa.lean = sl+1, given, w.picksLean(given)
		}
		if pa.Taps != 0 && (anyCol || e.flags&sfAnyMana != 0) {
			pa.ride(w.convokeApplyPicksTo(k, w.convokeCost(k).AtX(int(e.x))))
		}
		if w.delvePaysEntry(k, e) {
			pc.Free = w.pl[p].graveN - uint8(w.delvePickCount())
		}
	}
	if e.kind == seAbility && w.srcSlot() != NoSlot && int(e.ab) < len(k.t.Cards[e.card].Abilities) &&
		k.t.Cards[e.card].Abilities[e.ab].Cost.Flags&kop.CostTap != 0 {
		pa.taps = append(pa.taps, e.obj)
	}
	for i := 0; i < int(b.pickN); i++ {
		if b.pickKs[i] == pkTapX {
			pa.taps = append(pa.taps, b.picks[i])
		}
	}
	pa.desc = w.payDescNow(NoObj)
	for m := w.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		if ab := w.revealManaAbAt(k, sl); ab >= 0 {
			if pa.shown == nil {
				pa.shown = map[Slot]uint8{}
			}
			ma := &k.t.Cards[w.cardAt(sl)].Abilities[ab]
			n := w.revealManaCount(k, p, ma)
			if e.kind == seSpell && pa.desc.og.from == kop.ZoneHand && len(ma.Prog) != 0 {
				// tapped before the cast, while the card is in the hand
				ob := &w.objs[e.obj]
				z := ob.zone
				ob.zone = kop.ZoneHand
				if w.matchCardGen(k, ma.Prog[0].F, e.card, p, p, e.obj) {
					n++
				}
				ob.zone = z
			}
			pa.shown[sl] = uint8(n)
		}
	}
	pa.restr = w.restrPoolAdmits(k, p)
	return pa
}

// ride moves the pips of c, the cost before a rider that lets mana of any type
// pay, from the generic part into Ridden: the rider is about mana, so a
// creature tapped for convoke pays a pip of its own colour only.
func (pa *PayAt) ride(c kop.ManaCost) {
	pc := &pa.Cost
	owed := int(pc.Generic) + len(pc.Hybrid)
	for _, n := range pc.Pips {
		owed += int(n)
	}
	for _, n := range c.Pips {
		owed -= int(n)
	}
	if c.Hyb[0] != 0 || c.Tb != 0 || owed < 0 {
		return
	}
	pa.ridden, pc.Generic, pc.X, pc.Hybrid = true, uint8(owed), min(pc.X, uint8(owed)), nil
	copy(pc.Ridden[:], c.Pips[:5])
	colourless := pc.Pips[kop.C]
	pc.Pips = [6]uint8{kop.C: colourless}
	for n := c.Pips[kop.C] - colourless; n > 0; n-- {
		pc.Hybrid = append(pc.Hybrid, paysolve.AnyType) // {C}, which no tap pays
	}
}

// payAtDone adds the non-mana parts: before and after are the twin around
// its own payment.
func (pa *PayAt) payAtDone(before, after *State, p uint8) {
	pa.Owed = nil
	put := func(o Obj, w paysolve.Owed) {
		if pa.Owed == nil {
			pa.Owed = map[Obj]paysolve.Owed{}
		}
		pa.Owed[o] = w
	}
	for m := before.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		o := before.perms[sl].obj
		var w paysolve.Owed
		if ob := &after.objs[o]; ob.zone != kop.ZoneBattlefield || ob.ver != before.objs[o].ver {
			w.Gone = true
		} else if before.perms[sl].flags&pfTapped == 0 && after.perms[ob.slot].flags&pfTapped != 0 {
			w.Tap = true
		}
		if w != (paysolve.Owed{}) {
			put(o, w)
		}
	}
	for _, o := range pa.taps {
		w := pa.Owed[o]
		w.Tap = true
		put(o, w)
	}
	pa.Cost.Life = uint8(max(0, int(before.pl[p].life)-int(after.pl[p].life)))
	pa.Cost.Energy = uint8(max(0, int(before.g.energy[p])-int(after.g.energy[p])))
}

// PayProblem is the solver's question: can player p pay pa from this position?
func (s *State) PayProblem(p uint8, pa *PayAt) *paysolve.Instance {
	k := s.k()
	in := &paysolve.Instance{Life: max(0, s.payLife(k, p)), Energy: int(s.g.energy[p]), Cost: pa.Cost}
	owed := false
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		pm := s.payPerm(k, p, sl, pa)
		w := pa.Owed[s.perms[sl].obj]
		if len(pm.Uses) == 0 && pm.Class == 0 {
			continue
		}
		owed = owed || w != (paysolve.Owed{})
		in.Perms = append(in.Perms, pm)
		in.Owed = append(in.Owed, w)
	}
	if !owed {
		in.Owed = nil
	}
	for c := range s.pl[p].pool {
		in.Pool[c] = uint8(s.pl[p].pool[c])
	}
	if pa.restr != 0 {
		var rn [kop.NumManaKinds]uint8
		s.rbUnits(p, pa.restr, &rn)
		for c, n := range rn {
			in.Held[c] += n
		}
	}
	return in
}

// tapGranter is the only permanent that gives the spell e convoke or improvise, with the bits of PayAt.Taps it gives; NoSlot when
// the card has the keyword itself or several give it. (NoSlot+1 is 0.) The spell has to have the keyword still when its costs are
// paid (CR 601.2h, 702.51a), after the mana abilities. Where one permanent gives convoke and another improvise, it is the creature
// of the two: Phyrexian Tower can take it.
func (s *State) tapGranter(k *prep, p uint8, e *stackEntry, hand bool) (Slot, uint8) {
	sl, given := NoSlot, uint8(0)
	cd := &k.t.Cards[e.card]
	for i, code := range [...]int16{kop.StackKwConvoke, kop.StackKwImprovise} {
		if i == 0 && cd.Convoke || i == 1 && cd.Improvise {
			continue
		}
		n, _, from := s.stackKwScan(k, code, e.card, e.obj, p, hand)
		if n != 1 || from.sl == NoSlot {
			continue
		}
		switch {
		case from.sl == sl:
			given |= 1 << i
		case sl == NoSlot || !s.isCreature(k, sl):
			sl, given = from.sl, 1<<i
		}
	}
	return sl, given
}

// picksLean reports whether a permanent is announced to be tapped for the spell by one of the keywords given.
func (s *State) picksLean(given uint8) bool {
	b := s.bld()
	for _, f := range b.pickKs[:b.pickN] {
		by := uint8(2)
		if convokedPick(f) {
			by = 1
		}
		if isConvokePick(f) && given&by != 0 {
			return true
		}
	}
	return false
}

// payPerm lists every way the permanent at sl can help p pay pa.
func (s *State) payPerm(k *prep, p uint8, sl Slot, pa *PayAt) (pm paysolve.Perm) {
	pp := &s.perms[sl]
	creature := s.isCreature(k, sl)
	pa.staying = pa.stays == sl+1
	if creature && !pa.staying && !s.sacBlocked(k, sl) {
		pm.Class = 1 // Phyrexian Tower may sacrifice it
	}
	from := len(pa.uses)
	untapped := pp.flags&pfTapped == 0
	if untapped && pa.Taps&1 != 0 && creature && pp.attached == NoSlot { // seat-ok: Taps is a set of flags
		u := paysolve.Use{Tap: true, Phase: paysolve.CostStep, N: 1, Mana: paysolve.Mask(s.colorsAt(k, sl)) & paysolve.AnyColour}
		if pa.ridden {
			u.Only = paysolve.TapPays(u.Mana)
		}
		pa.use(u, payRef{})
	}
	if untapped && pa.Taps&2 != 0 && s.typesAt(k, sl)&kop.TArtifact != 0 {
		pa.use(paysolve.Use{Tap: true, Phase: paysolve.CostStep, N: 1}, payRef{})
	}
	if k.gen != nil && k.gen.landSet && s.landSetLost(k, sl) {
		pc := s.landSetView(k, sl, s.cardAt(sl)) // the new basic land types' own abilities (CR 305.7)
		if m := s.srcMaskAt(pc, sl); m != 0 && untapped && !s.activationSick(k, sl) {
			pa.use(paysolve.Use{Tap: true, N: 1, Mana: paysolve.Mask(m) & paysolve.AnyType}, payRef{ab: -1})
		}
	} else if !s.genLost(k, sl) {
		cd := &k.t.Cards[s.cardAt(sl)]
		for i := range cd.Abilities {
			if a := &cd.Abilities[i]; a.Kind == kop.AbMana && ownActivatable(a) {
				s.payUse(k, p, sl, i, a, pa, payRef{card: s.cardAt(sl), ab: int16(i), own: true})
			}
		}
	}
	if k.gen != nil && k.gen.blgOn && untapped && !s.activationSick(k, sl) && !(k.gen.landSet && s.landSetLost(k, sl)) {
		if m := s.blgMask(k, sl); m != 0 { // the abilities a granted basic land type brings (CR 305.6)
			pa.use(paysolve.Use{Tap: true, N: 1, Mana: paysolve.Mask(m) & paysolve.AnyColour}, payRef{ab: -1})
		}
	}
	if k.gen != nil && s.grantMay(k, sl) {
		s.payGranted(k, p, sl, pa)
	}
	us := pa.uses[from:]
	if pa.refs == nil {
		us = joinTaps(us)
		pa.uses = pa.uses[:from+len(us)]
	}
	pm.Uses = us[:len(us):len(us)]
	return pm
}

// payGranted is payPerm for the abilities something else gives the permanent.
func (s *State) payGranted(k *prep, p uint8, sl Slot, pa *PayAt) {
	s.grantedAbilities(k, sl, func(c CardID, ab uint8) {
		if int(ab) < len(k.t.Cards[c].Abilities) {
			if a := &k.t.Cards[c].Abilities[ab]; a.Kind == kop.AbMana {
				s.payUse(k, p, sl, int(ab), a, pa, payRef{card: c, ab: int16(ab)})
			}
		}
	})
}

// use adds a use to the board being read, with the ability behind it.
func (pa *PayAt) use(u paysolve.Use, r payRef) {
	if pa.staying && u.Gone {
		return
	}
	pa.uses = append(pa.uses, u)
	if pa.refs != nil {
		*pa.refs = append(*pa.refs, r)
	}
}

// joinTaps makes one use of the plain {T} abilities that add one mana each: one
// tap, any of their types. What is left is a real choice.
func joinTaps(us []paysolve.Use) []paysolve.Use {
	at := -1
	out := us[:0]
	for _, u := range us {
		if u.Tap && !u.Gone && u.Victim == 0 && u.Life == 0 && u.Damage == 0 && u.Energy == 0 && len(u.Fee) == 0 &&
			u.Phase == paysolve.ManaStep && u.N == 1 && u.Each == 0 && u.Only == 0 {
			if at >= 0 {
				out[at].Mana |= u.Mana
				continue
			}
			at = len(out)
		}
		out = append(out, u)
	}
	return out
}

// manaModelled: the solver holds mana ability a. It does every one of
// Foundations, Bloomburrow and Modern Horizons 3 but Baylen's and Thornvault Forager's.
func manaModelled(a *kop.Ability) bool {
	const known = kop.CostTap | kop.CostSacSelf | kop.CostSac | kop.CostPayEnergy | kop.CostPayLife | kop.CostOncePerTurn
	f := a.Cost.Flags
	return f&^known == 0 && a.AFlags&kop.AfManaReflect == 0 &&
		f&(kop.CostTap|kop.CostSacSelf|kop.CostOncePerTurn) != 0 && // (not one to activate again and again)
		(f&kop.CostSac == 0 || a.Cost.N == 1 && !a.Cost.ExileBf && !a.Cost.SacHalf)
}

// cardModelled: the solver holds what card c costs and the mana it makes. On
// a table with one it does not, the seats pay as they did before it (prep.solvable).
func cardModelled(cd *kop.CardDef) bool {
	for i := range cd.Abilities {
		a := &cd.Abilities[i]
		if a.Kind == kop.AbMana && !manaModelled(a) || a.Cost.Mana.Snow != 0 {
			return false
		}
	}
	return !cd.Harmonize && cd.Cost.Snow == 0
}

// payUse is mana ability a of the permanent at sl as the solver's uses, one
// for each colour it may name when it makes several mana of one.
func (s *State) payUse(k *prep, p uint8, sl Slot, ab int, a *kop.Ability, pa *PayAt, r payRef) {
	pp := &s.perms[sl]
	f := a.Cost.Flags
	if !manaModelled(a) {
		pa.Bad = "mana ability of " + k.t.Cards[s.cardAt(sl)].Name
		return
	}
	if f&kop.CostOncePerTurn != 0 && pp.actUsed&(1<<ab) != 0 {
		return
	}
	if k.gen != nil && k.gen.anyNetLock && s.netLocked(pp.obj) || k.gen != nil && k.gen.anyCantAct && s.actForbiddenAb(k, sl, true, false) {
		return
	}
	if k.anyGate && !s.gateOK(sl, a) || a.Trig.Cond != 0 && !s.activateCondHolds(k, sl, a) {
		return
	}
	var u paysolve.Use
	if f&kop.CostTap != 0 {
		if pp.flags&pfTapped != 0 || s.activationSick(k, sl) {
			return
		}
		u.Tap = true
	}
	if f&kop.CostSacSelf != 0 {
		if s.sacBlocked(k, sl) {
			return
		}
		u.Gone = true
	}
	if f&kop.CostSac != 0 {
		u.Victim = 1
	}
	if f&kop.CostPayEnergy != 0 {
		u.Energy = a.Cost.N
	}
	if f&kop.CostPayLife != 0 {
		u.Life = a.Cost.N
	}
	if n, ok := manaPain(a); ok {
		u.Damage = n
	}
	m := a.Cost.Mana
	for t, n := range m.Pips {
		for ; n > 0; n-- {
			u.Fee = append(u.Fee, paysolve.Mask(1)<<t)
		}
	}
	for n := m.Generic; n > 0; n-- {
		u.Fee = append(u.Fee, paysolve.AnyType)
	}
	if (a.ManaRestrict != 0 || a.ManaRestrictAb != 0 || a.AFlags&kop.AfManaNonSpell != 0) && !s.restrSrcAdmits(k, p, sl, a, &pa.desc) {
		return
	}
	if (a.ManaRestrict != 0 || a.ManaRestrictAb != 0) && a.AFlags&kop.AfManaNonSpell == 0 && (a.ManaRestrictAb == 0 || !restrActAnyCard(k, a.ManaRestrictAb)) {
		u.Only = paysolve.NotFee // a mana ability is no spell and no ability it names
	}
	n := int(max(a.ManaN, 1))
	if a.AFlags&kop.AfManaDynamic != 0 {
		n = s.evalV(k, a.ManaV, evalCtx{src: pp.obj, srcSl: sl, ctrl: pp.ctrl})
		if a.ManaN > 1 {
			n *= int(a.ManaN)
		}
	}
	if a.ManaReveal {
		n *= int(pa.shown[sl])
	}
	if n <= 0 {
		return
	}
	u.N = uint8(min(n, 255))
	col := paysolve.Mask(a.ManaColors) & paysolve.AnyType
	switch {
	case a.AFlags&kop.AfManaChosen != 0:
		if pp.chosen > 4 {
			return
		}
		col |= 1 << pp.chosen
	case a.AFlags&kop.AfManaEachColor != 0:
		// one mana of each colour among the permanents it names: a unit each
		var all kop.ColorMask
		for b := s.fieldM(p); b.any(); b = b.rest() {
			if o := b.first(); s.matchPerm(k, a.ManaAmong, o, p, sl) {
				all |= s.colorsAt(k, o)
			}
		}
		u.Each = paysolve.Mask(all) & paysolve.AnyColour
		if u.Each == 0 {
			return
		}
		pa.use(u, r)
		return
	case a.ManaEach:
		u.Each = col
		pa.use(u, r)
		return
	}
	if u.N > 1 && col&(col-1) != 0 { // several mana of one colour it names
		for t := paysolve.Mask(1); t <= paysolve.C; t <<= 1 {
			if col&t != 0 {
				v := u
				v.Mana = t
				pa.use(v, r)
			}
		}
		return
	}
	u.Mana = col
	if col != 0 {
		pa.use(u, r)
	}
}
