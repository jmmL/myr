package dirac

import (
	"math/bits"
	"os"
	"slices"
	"sync"
	"sync/atomic"

	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/paysolve"
)

// Stage 3 of the one-payment-solver design (paysolve/DESIGN.md): the solver
// pays for the plays of a Config.OfferAll seat, as it offers them.
//
// While such a player announces a spell or an ability, mana is no matter: each
// step of the announcement runs with richPool floating, and the player's own
// pool is back before anyone is asked anything (payLater). So nothing is
// tapped, counted or tried before the whole cost is known. Of each question's
// answers those stay after which the solver still finds a payment
// (solverAnswers). At the end (bsPay, solverPay) it names the payments that
// leave the player with different things, they choose where there are several
// (mana_solverask.go), the mana abilities are activated, and the engine takes the cost from the pool as ever.
//
// Triggers, costs that a resolution asks for and special actions pay as before.

// DebugSolver turns the solver on for the seats of PlayAllConfig and BotMenu,
// so that the tests and board checks written for them run on it. DIRAC_SOLVER=1
// sets it, there and in the check commands.
var DebugSolver = os.Getenv("DIRAC_SOLVER") == "1"

// Payments counted by DebugSolverTally.
const (
	PtPaid     = iota // the solver's plan carried out
	PtAsked           // questions about which payment (mana_solverask.go)
	PtNone            // nothing to tap
	PtLimit           // the search for the ways to pay ran out: the cheapest payment, unasked
	PtNoPlan          // no payment found at the end: the play is taken back
	PtUndone          // the engine took the play back after the mana was made
	PtBad             // a cost the model does not hold: paid the old way
	PtNoAnswer        // a question none of whose answers the solver can pay after
	PtN
)

var PayTally [PtN]atomic.Int64

// solverPays reports whether the solver decides p's plays and their payment (Config.Solver).
func (s *State) solverPays(p uint8) bool {
	return s.g.solveM>>p&1 != 0 && s.k().solvable && s.offerM&offerTrial == 0 && s.offerAll(p) && s.planFees() && s.g.availX == 0
}

// solverPlay reports whether play a of the player with priority is one whose
// cost the solver pays: a spell or an ability that uses the stack.
func (s *State) solverPlay(k *prep, a Action) bool {
	if !s.solverPays(s.prio) {
		return false
	}
	switch a.Kind() {
	case AkCast, AkBestow, AkMayFlash:
		return true
	case AkActivate:
		if s.freeHostAct(k, a) || s.sacSoloAct(k, a) || a.Mode()&0x80 != 0 {
			return false
		}
		ob := &s.objs[Obj(a.Source())]
		card := ob.card
		if ob.zone == kop.ZoneBattlefield {
			card = s.cardAt(ob.slot)
		}
		abs := k.t.Cards[card].Abilities
		return int(a.Mode()) < len(abs) && abs[a.Mode()].Kind == kop.AbActivated
	}
	return false
}

// solverBuild reports whether the build under way is one.
func (s *State) solverBuild() bool {
	if s.ctl != ctlBuild || !s.buildLive() {
		return false
	}
	e := &s.bld().e
	return (e.kind == seSpell || e.kind == seAbility) && s.solverPays(SeatIx(e.ctrl))
}

// payRun is what payLater and solverPay share (ForkPool.pay).
type payRun struct {
	held bool                    // richPool is floating
	pool [kop.NumManaKinds]uint8 // the player's own mana meanwhile
}

// payLater runs one step of p's announcement with mana no matter.
func (s *State) payLater(p uint8, step func()) {
	if s.pool == nil {
		s.pool = new(ForkPool)
	}
	fp, pl := s.pool, &s.pl[SeatIx(p)]
	was := fp.pay
	fp.pay = payRun{held: true, pool: pl.pool}
	s.pcMemoHold()
	for c := range pl.pool {
		pl.pool[c] = richPool
	}
	defer func() {
		if fp.pay.held {
			s.ownPool(p)
		}
		fp.pay = was
	}()
	step()
}

// ownPool puts p's own mana back.
func (s *State) ownPool(p uint8) {
	s.pl[SeatIx(p)].pool = s.pool.pay.pool
	s.pool.pay.held = false
	s.pcMemoRelease()
}

// stagePast: the build under way has been through stage of a spell's announcement.
func (s *State) stagePast(stage uint8) bool {
	b := s.bld()
	if b.e.kind != seSpell {
		return true
	}
	if b.stage == bsCasualty && b.cas == casEmergeWait {
		return true // emerge's sacrifice comes after them
	}
	now := b.stage &^ 0x80
	if b.bfl&bflPipsBack != 0 {
		now = bsConvoke // the pips are announced ahead of the taps (pipsBeforeTaps)
	}
	for t := stageFirst[seSpell]; ; t = stageNext[seSpell][t] {
		if t == now {
			return false
		}
		if t == stage {
			return true
		}
		if t == bsPay {
			return true
		}
	}
}

// solverAnswers takes the answers out of question d of a play under way after which no payment completes it.
func (s *State) solverAnswers(k *prep, d *Decision) {
	p := SeatIx(s.bld().e.ctrl)
	if d.N < 2 || d.Player != p || d.Kind != DkChoose && d.Kind != DkModes && d.Kind != DkTarget {
		return
	}
	b := s.bld()
	if b.stage == bsPay || d.Kind == DkTarget && (b.e.kind != seSpell || !s.spellTgtDep(k, p, b.e.card, b.e.obj)) {
		return // (targets that change no price)
	}
	defer s.payTableDone(k)
	k = s.payTable(k, s.buildPaysLifeForBlack(k)) // the copies price {B} as this player pays it
	m := solverMenus.Get().(*solverMenu)
	m.start(s, k, p)
	noTaps, noDelve := s.stagePast(bsConvoke), s.stagePast(bsDelve)
	var keep Decision
	try := func() {
		for _, a := range d.Options[:d.N] {
			m.noTaps, m.noDelve = noTaps, noDelve
			if d.Kind == DkChoose && a.Kind() == AkDone {
				m.noTaps = m.noTaps || d.Sub == ChGenConvoke
				m.noDelve = m.noDelve || d.Sub == ChGenDelve
			}
			m.seen, m.left, m.leaves, m.bad = m.seen[:0], solverWalk, 0, false
			if m.announce(s, a, 0) || m.bad || m.left < 0 {
				keep.add(a)
			} else if d.Kind == DkChoose && d.Sub == ChX && m.leaves > 0 && !s.tapsNeedOwing() {
				break // a larger X costs more
			}
		}
	}
	// an answer that only the player's last life pays for is there when no other is
	m.spare = s.lifeAtRisk(k, p)
	if try(); m.spare && keep.N == 0 {
		m.spare = false
		try()
	}
	m.spare = false
	m.noTaps, m.noDelve = false, false
	m.s, m.k = nil, nil
	solverMenus.Put(m)
	if keep.N == 0 {
		tallyPay(PtNoAnswer)
		if DebugPayFail != nil {
			at := new(PayAt)
			*at = s.PayAtNow()
			DebugPayFail(s, PtNoAnswer, at)
		}
		return
	}
	d.N = uint16(copy(d.Options[:], keep.Options[:keep.N]))
}

// solverShort: no payment of p's covers what the build under way costs so far.
func (s *State) solverShort(p uint8) bool {
	at := s.PayAtNow()
	if at.Bad != "" {
		return false
	}
	if s.stagePast(bsConvoke) {
		at.Taps = 0
		b := s.bld()
		for i, o := range b.picks[:b.pickN] {
			if isConvokePick(b.pickKs[i]) {
				at.taps = append(at.taps, o)
			}
		}
		at.payAtDone(s, s, p) // (the taps announced)
	}
	short := func() bool {
		in := s.PayProblem(p, &at)
		if s.pool.pay.held {
			for c, n := range s.pool.pay.pool {
				in.Pool[c] = uint8(n)
			}
		}
		ok, out := paysolve.PaysWithin(in, solverSteps)
		return !ok && !out
	}
	if !short() {
		return false
	}
	if at.stays == 0 || at.lean {
		return true
	}
	at.Taps, at.stays = at.Taps&^at.given, 0
	return short()
}

// lifeAtRisk: p's mana abilities can take the last of their life.
func (s *State) lifeAtRisk(k *prep, p uint8) bool {
	hurt := 0
	var at PayAt
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		most := 0
		for _, u := range s.payPerm(k, p, m.first(), &at).Uses {
			most = max(most, int(u.Damage))
		}
		hurt += most
	}
	const own = 8 // more life than plays cost
	return hurt > 0 && int(s.pl[p].life) <= hurt+own
}

// tapsNeedOwing: the build under way has announced improvise or convoke taps
// for an emerge cast, whose sacrifice has to leave them something to pay. A
// larger X then allows a dearer creature that a smaller one does not.
func (s *State) tapsNeedOwing() bool {
	return emergeEntry(s.k(), &s.bld().e) && s.convokePickCount() > 0
}

func tallyPay(i int) {
	if DebugSolverTally {
		PayTally[i].Add(1)
	}
}

// payRef is the mana ability behind a use of the solver's.
type payRef struct {
	card CardID
	ab   int16 // -1: the ability a basic land type brings
	own  bool  // printed on the permanent
}

// Prices, in the unit of Use.Worth: what a payment gives up for good. They
// are those of the planner it replaces (unitIrr), with life and energy added.
const (
	worthSac      = 10
	worthCreature = 20
	worthNoUntap  = 25
	worthLife     = 3
	worthEnergy   = 4
)

// payment is one play's payment as solverPay works it out.
type payment struct {
	at    PayAt
	in    paysolve.Instance
	slots []Slot
	refs  [][]payRef
	keep  keepLook
	room  []payRef       // for refs
	uses  []paysolve.Use // for in.Perms
}

var payments = sync.Pool{New: func() any { return new(payment) }}

// payTerms reads the whole cost of the build under way, whose pool is its
// player's own; false: the engine takes the play back whatever is paid.
func (s *State) payTerms(k *prep, p uint8) (at PayAt, ok bool) {
	at = s.PayAtNow()
	at.Taps, at.Cost.Free = 0, 0 // chosen already
	if !at.lean {
		at.stays = 0
	}
	w := s.fork()
	defer s.unfork()
	w.offerM |= offerTrial
	for c := range w.pl[p].pool {
		w.pl[p].pool[c] = richPool
	}
	u := w.undos
	w.finishBuild(k)
	at.payAtDone(s, w, p)
	return at, w.undos == u
}

// solverPay is bsPay. It reports a question posed.
func (s *State) solverPay(k *prep, d *Decision) bool {
	p := SeatIx(s.bld().e.ctrl)
	if s.pool.pay.held {
		s.ownPool(p)
	}
	if b := s.bld(); b.bfl&bflCostFixed == 0 {
		s.buildCostCharge(k)
		b.bfl |= bflCostFixed // what is sacrificed for mana raises no price (CR 601.2f)
	}
	at, ok := s.payTerms(k, p)
	if !ok {
		s.finishBuild(k)
		return false
	}
	y := payments.Get().(*payment)
	defer payments.Put(y)
	*y = payment{at: at, in: paysolve.Instance{Perms: y.in.Perms[:0], Owed: y.in.Owed[:0]}, slots: y.slots[:0], refs: y.refs[:0], room: y.room[:0], uses: y.uses,
		keep: keepLook{hand: y.keep.hand[:0], abs: y.keep.abs[:0], mask: y.keep.mask[:0], most: y.keep.most[:0], flex: y.keep.flex[:0]}}
	y.at.uses = y.uses[:0]
	s.payBoard(k, p, y)
	y.uses = y.at.uses
	if y.at.Bad != "" {
		tallyPay(PtBad)
		s.finishBuild(k)
		return false
	}
	if r := s.sacRec(); r != nil {
		*r = sacAskRec{mode: sacPaying}
	}
	s.keepLookAt(k, p, y)
	plan, asked, ok := s.payChoose(k, p, y, d) // mana_solverask.go
	if asked {
		tallyPay(PtAsked)
		return true
	}
	var acts []paysolve.Act
	if ok {
		acts, ok = paysolve.Steps(&y.in, &plan)
	}
	if !ok {
		tallyPay(PtNoPlan)
		if DebugPayFail != nil {
			DebugPayFail(s, PtNoPlan, &y.at)
		}
		s.reverseCast(k)
		return false
	}
	if DebugPayFail != nil {
		c := new(State)
		c.CopyFrom(s)
		defer func(u uint8) {
			if s.undos != u {
				tallyPay(PtUndone)
				DebugPayFail(c, PtUndone, &y.at)
			}
		}(s.undos)
	}
	if len(acts) == 0 {
		tallyPay(PtNone)
	} else {
		tallyPay(PtPaid)
		s.payOut(k, p, y, &plan, acts)
	}
	if b := s.bld(); b.bfl&bflAnyColor != 0 && b.e.kind == seSpell && b.e.flags&sfAnyMana == 0 {
		b.e.flags |= sfAnyMana // the plan's colourless mana pays coloured pips (CR 609.4b), which the any-colour spend leaves to the colours
	}
	s.finishBuild(k)
	return false
}

// DebugPayFail, when set, sees the position before a payment that failed (tests).
var DebugPayFail func(before *State, why int, at *PayAt)

// payBoard reads p's permanents for the payment, with the ability behind each
// use and what it gives up.
func (s *State) payBoard(k *prep, p uint8, y *payment) {
	y.in = paysolve.Instance{Life: max(0, s.payLife(k, p)), Energy: int(s.g.energy[p]), Cost: y.at.Cost, Perms: y.in.Perms, Owed: y.in.Owed}
	gives := false // some permanent is given to another's ability
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		from := len(y.room)
		y.at.refs = &y.room
		pm := s.payPerm(k, p, sl, &y.at)
		y.at.refs = nil
		refs := y.room[from:len(y.room):len(y.room)]
		o := s.perms[sl].obj
		if len(pm.Uses) == 0 && pm.Class == 0 {
			continue
		}
		creature := s.isCreature(k, sl)
		pm.Tapped, pm.Worth = creature, worthSac
		if creature {
			pm.Worth = worthCreature
		}
		pm.Apart = uint32(s.cardAt(sl)) << 1
		if s.perms[sl].attached != NoSlot {
			pm.Apart |= 1
		}
		gives = gives || slices.ContainsFunc(pm.Uses, func(u paysolve.Use) bool { return u.Victim != 0 })
		for i := range pm.Uses {
			u := &pm.Uses[i]
			u.Worth = uint8(min(worthLife*(int(u.Life)+int(u.Damage))+worthEnergy*int(u.Energy), 200))
			if u.Tap && k.cards[s.cardAt(sl)].noUntap != 0 || refs[i].ab >= 0 && k.t.Cards[refs[i].card].Abilities[refs[i].ab].Cost.Exert {
				u.Worth, u.Stays = u.Worth+worthNoUntap, true
			}
		}
		y.in.Perms = append(y.in.Perms, pm)
		y.in.Owed = append(y.in.Owed, y.at.Owed[o])
		y.slots = append(y.slots, sl)
		y.refs = append(y.refs, refs)
	}
	s.payApart(y, gives)
	for c := range s.pl[p].pool {
		y.in.Pool[c] = uint8(s.pl[p].pool[c])
	}
	if y.at.restr != 0 {
		var rn [kop.NumManaKinds]uint8
		s.rbUnits(p, y.at.restr, &rn)
		for c, n := range rn {
			y.in.Held[c] += n
		}
	}
}

// payOut activates the mana abilities of plan, in the order of acts.
func (s *State) payOut(k *prep, p uint8, y *payment, plan *paysolve.Plan, acts []paysolve.Act) {
	b := s.bld()
	was := b.bfl & bflManaStep
	b.bfl |= bflManaStep // a sacrificed token waits for the state-based check (CR 704.3)
	defer func() { s.bld().bfl = s.bld().bfl&^bflManaStep | was }()
	objs := make([]Obj, len(y.slots))
	var given []Obj
	for i, sl := range y.slots {
		objs[i] = s.perms[sl].obj
		if c := &plan.Perms[i]; c.Leaves != 0 && c.At == paysolve.ManaStep {
			given = append(given, objs[i])
		}
	}
	for i := range acts {
		a := &acts[i]
		u := &y.in.Perms[a.Perm].Uses[a.Use]
		vic := NoObj
		if u.Victim != 0 && len(given) != 0 {
			vic, given = given[0], given[1:]
		}
		s.payAct(k, p, s.objs[objs[a.Perm]].slot, y.refs[a.Perm][a.Use], u, a, vic)
	}
}

// payAct activates one mana ability (CR 605.3): its costs, then its mana and
// what comes with that.
func (s *State) payAct(k *prep, p uint8, sl Slot, ref payRef, u *paysolve.Use, a *paysolve.Act, vic Obj) {
	var ab *kop.Ability
	if ref.ab >= 0 {
		ab = &k.t.Cards[ref.card].Abilities[ref.ab]
		if ref.own {
			s.fireManaAbilityCast(k, ref.card, int8(ref.ab), p)
		}
	}
	col := bits.TrailingZeros8(uint8(a.Gives))
	if k.gen != nil && k.gen.castTapOn && s.bld().e.kind == seSpell && k.cards[s.cardAt(sl)].castSrc != 0 {
		s.planNoteTap(k, sl, col)
	}
	pl := &s.pl[p]
	if len(a.Pays) != 0 {
		dc, dn := s.deferSnap(p)
		for _, m := range a.Pays {
			c := bits.TrailingZeros8(uint8(m))
			if pl.pool[c] == 0 {
				panic("dirac: the payment solver spends mana that is not there")
			}
			pl.pool[c]--
		}
		if k.artMana {
			s.artSync(p)
		}
		s.deferSync(p, dc, dn)
	}
	if u.Tap {
		s.perms[sl].flags |= pfTapped
		s.touchSl(sl)
		s.manaTapped(k, sl)
	}
	if ab != nil && ab.Cost.Exert {
		s.exertCost(sl)
	}
	if ab != nil && ab.Cost.Flags&kop.CostOncePerTurn != 0 {
		s.perms[sl].actUsed |= 1 << ref.ab
	}
	if u.Energy != 0 {
		s.payEnergyN(p, u.Energy)
	}
	if u.Life != 0 {
		s.loseLife(k, p, int(u.Life))
	}
	if vic != NoObj {
		s.fireSac(k, s.objs[vic].slot)
		s.leave(k, s.objs[vic].slot, kop.ZoneGraveyard, false)
	}
	limited := ab != nil && (ab.ManaRestrict != 0 || ab.ManaRestrictAb != 0 || ab.AFlags&kop.AfManaNonSpell != 0)
	add := func(col int, n uint8) {
		// what the play itself spends needs no mark; the rest keeps its limit
		if left := n - min(a.Spent[col], n); limited && left != 0 {
			if !s.floatRestrOnly(k, p, sl, ab, col, left) {
				s.capFull(StallRestrSrc)
			}
			n -= left
		}
		if n == 0 {
			return
		}
		s.poolAdd(p, col, int(n))
		s.artTag(k, p, sl, col)
		if k.gen != nil && k.gen.anyManaHaste && len(a.Pays) != 0 {
			s.hasteFiltTag(k, p, sl, col, int(n))
		}
	}
	if u.Each != 0 {
		for m := uint8(u.Each); m != 0; m &= m - 1 {
			add(bits.TrailingZeros8(m), max(u.N, 1))
		}
	} else {
		add(col, u.N)
	}
	if k.gen != nil && k.gen.anyTapExtra && u.Tap {
		s.addExtraPick(k, p, sl, s.manaPCGen(k, sl), col)
	}
	if u.Damage != 0 {
		s.painDamage(k, sl, p, int(u.Damage))
	}
	if u.Gone {
		s.fireSac(k, sl)
		s.leave(k, sl, kop.ZoneGraveyard, false)
	}
}

// keepLook is what a payment leaves the player to do with (Config.KeepHand,
// mana_keephand.go): of plans that give up the same, the one that leaves the
// most of the hand castable, then the most abilities, then the sources that
// make the most colours.
type keepLook struct {
	hand, abs []paysolve.Cost
	demand    [5]int
	order     [5]int
	base      int
	on        bool
	mask      []paysolve.Mask // by permanent, what it can make
	most      []int           // and how much
	flex      []int
}

func (s *State) keepLookAt(k *prep, p uint8, y *payment) {
	l := &y.keep
	e := &s.bld().e
	own := NoObj
	if e.kind == seSpell {
		own = e.obj
	}
	cost := func(c *kop.ManaCost) (x paysolve.Cost) {
		x.Generic, x.Pips = c.Generic, c.Pips
		for _, h := range c.Hyb {
			if h != 0 {
				x.Hybrid = append(x.Hybrid, paysolve.Mask(h)&paysolve.AnyType)
			}
		}
		return x
	}
	l.on = s.keepHandOn(p)
	if l.on {
		s.eachKeepAbility(k, p, own, func(_ Obj, _ int, c *kop.ManaCost) { l.abs = append(l.abs, cost(c)) })
	}
	most := 0
	pl := &s.pl[p]
	for _, o := range pl.hand[:pl.handN] {
		pc := &k.cards[s.objs[o].card]
		if o == own || pc.land {
			continue
		}
		if l.on && pc.cost.Tb == 0 {
			l.hand = append(l.hand, cost(&pc.cost))
		}
		for c := range l.demand {
			n := int(pc.cost.Pips[c])
			for _, h := range pc.cost.Hyb {
				n += int(h>>c) & 1
			}
			l.demand[c] = max(l.demand[c], n)
			most = max(most, l.demand[c])
		}
	}
	l.base = most + 1
	l.order = [5]int{0, 1, 2, 3, 4}
	slices.SortStableFunc(l.order[:], func(a, b int) int { return l.demand[b] - l.demand[a] })
	for i := range y.in.Perms {
		var m paysolve.Mask
		n := 0
		for _, u := range y.in.Perms[i].Uses {
			if len(u.Fee) != 0 || u.Victim != 0 {
				continue
			}
			m |= u.Mana | u.Each
			n = max(n, int(u.N), 1)
		}
		if w := y.in.Owed[i]; w.Tap || w.Gone {
			m, n = 0, 0
		}
		l.mask, l.most, l.flex = append(l.mask, m), append(l.most, n), append(l.flex, bits.OnesCount8(uint8(m)))
	}
}

func (l *keepLook) tie(plan []paysolve.Choice) (key [3]int) {
	var left [5]int
	var pool paysolve.Pool
	for i := range plan {
		c := &plan[i]
		m := l.mask[i]
		if c.TapUse >= 0 || c.GoneUse >= 0 {
			key[0] += l.flex[i]
			continue
		}
		if c.Leaves != 0 || m == 0 {
			continue
		}
		pool.Add(m, l.most[i])
		for t := range left {
			left[t] += int(m) >> t & 1
		}
	}
	if l.on {
		got := 0
		for i := range l.hand {
			if pool.Pays(&l.hand[i]) {
				got += 32
			}
		}
		for i := range l.abs {
			if pool.Pays(&l.abs[i]) {
				got++
			}
		}
		key[0] -= 1000 * got
	}
	packed, colours := 0, 0
	for _, t := range l.order {
		packed = packed*l.base + min(left[t], l.demand[t])
		if left[t] > 0 {
			colours++
		}
	}
	key[1], key[2] = -packed, -colours
	if l.on {
		key[1], key[2] = key[2], key[1]
	}
	return key
}

// Paying is the play under way as an action, for reports, and its player.
func (s *State) Paying() (Action, uint8) {
	e := &s.bld().e
	kind := AkCast
	if e.kind == seAbility {
		kind = AkActivate
	}
	return MakeAction(kind, TCode(e.obj), 0, e.ab), SeatIx(e.ctrl)
}
