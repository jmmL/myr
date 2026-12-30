package dirac

import (
	"slices"
	"sync"
	"sync/atomic"

	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/paysolve"
)

// Stage 2 of the one-payment-solver design (paysolve/DESIGN.md): the plays of
// a Config.OfferAll seat decided by the solver, fast enough for self-play.
//
// The menu is what the rules allow were mana no matter (the position with
// richPool floating), less the plays no payment completes. Each play goes to
// the cheapest reading that is sure:
//
//  1. its printed cost is above all the mana the board could make, and nothing
//     there can lower it (the quiet proof's bound, cast_quietseat.go);
//  2. an ordinary card or ability: the total cost is the printed one, and the
//     solver answers from the board;
//  3. anything else: the play is announced on a copy, and the solver answers
//     for the costs met there, as the judge does (mana_solverjudge.go).

// Which reading decided a play (SolverTally).
const (
	StBound  = iota // 1, unpayable
	StDirect        // 2
	StWalk          // 3
	StOld           // the old trial: a cost the model does not hold, or a walk that ran out
	StMenus         // menus made
	StLeaves        // costs read on copies
	StCopies        // copies
	StN
)

// SolverTally counts them when DebugSolverTally is set.
var (
	SolverTally      [StN]atomic.Int64
	DebugSolverTally bool
)

func tallySolver(i int) {
	if DebugSolverTally {
		SolverTally[i].Add(1)
	}
}

const (
	solverWalk  = 400    // announcements walked for one play
	solverSteps = 200000 // the solver's own limit
)

// solverMenu is the working memory of one menu.
type solverMenu struct {
	s       *State
	k       *prep
	p       uint8
	q       quietRead
	price   bool // a static the direct reading does not know may change a price or a cost
	priceSp bool // the same for the player's spells alone
	adj     bool // a static raises or reduces what spells cost

	haveBase bool
	base     paysolve.Instance // the board, whatever is paid
	slots    []Slot            // by permanent of base
	vary     []int             // those whose mana depends on what is paid
	asks     bool              // one asks a question of its own (Rosheen's reveal)
	baseBad  bool
	boards   []sortedBoard

	uses   []paysolve.Use    // room for the permanents' uses, the whole menu long
	spareB []*paysolve.Board // those of earlier menus, to use again

	walked []*State
	asked  []*Decision // the question on each
	seen   []PayAt     // the unpayable costs met for this play
	left   int         // announcements still allowed
	leaves int         // costs read
	least  int         // costs read that had {X} = 0 or none, and that the board cannot pay
	bad    bool        // something the model does not hold

	noTaps, noDelve bool // no more convoke or improvise taps, no more delve
	spare           bool // only payments that leave the player some life

	owed   []paysolve.Owed
	owes   paysolve.Owed // what the play does with the permanent at owesAt
	owesAt Slot
	hyb    []paysolve.Mask
}

var solverMenus = sync.Pool{New: func() any { return new(solverMenu) }}

// solverPriority is priorityOptions for a seat the solver offers to.
func (s *State) solverPriority(k *prep, d *Decision) {
	if s.offerM&offerMute != 0 {
		d.add(MakeAction(AkPass, 0, 0, 0))
		return
	}
	p := s.prio
	s.solverPlays(k, d)
	if s.over || s.g.stalled != 0 {
		return
	}
	n := int(d.N)
	s.hasteLandOffers(k, d, p)
	s.freeHostOffers(k, d, p)
	s.sacManaOffers(k, d, p, n)
	s.sacPlayOffers(k, d, p) // mana_sacplay.go
	d.add(MakeAction(AkPass, 0, 0, 0))
}

// solverPlays lists the plays that p, who has priority, can pay for.
func (s *State) solverPlays(k *prep, d *Decision) {
	p := s.prio
	tallySolver(StMenus)
	pool := s.pl[SeatIx(p)].pool
	was := s.offerM
	s.pcMemoHold() // the pool is written in place
	for c := range pool {
		s.pl[SeatIx(p)].pool[c] = richPool
	}
	s.offerM |= offerTrial
	func() {
		defer func() {
			s.offerM = was
			s.pl[SeatIx(p)].pool = pool
			s.pcMemoRelease()
		}()
		s.richOptions(k, d)
	}()
	if s.over || s.g.stalled != 0 {
		return
	}
	m := solverMenus.Get().(*solverMenu)
	m.start(s, k, p)
	n := uint16(0)
	for _, a := range d.Options[:d.N] {
		if a.Kind() == AkPass || a.Kind() != AkPlayLand && !m.pays(a) {
			continue
		}
		d.Options[n] = a
		n++
	}
	d.N = n
	m.s, m.k = nil, nil
	solverMenus.Put(m)
}

// richOptions is priorityOptions with richMenu on.
func (s *State) richOptions(k *prep, d *Decision) {
	if s.pool == nil {
		s.pool = new(ForkPool)
	}
	s.pool.rich = true
	defer func() { s.pool.rich = false }() // a trial that panics keeps its pool
	s.priorityOptions(k, d)
}

func (m *solverMenu) start(s *State, k *prep, p uint8) {
	m.s, m.k, m.p = s, k, p
	m.q = quietRead{s: s, k: k, p: p}
	m.haveBase = false
	m.price, m.adj = s.anyEmb(), false
	m.priceSp = false
	mine := s.ctrlM[SeatIx(p)]
	for b := s.statM; b.any(); b = b.rest() {
		sl := b.first()
		q := k.quietCard[s.cardAt(sl)].bits
		m.price = m.price || q&qPrice != 0
		if q&(qPriceSp|qPriceYou) != 0 && mine.has(sl) {
			m.price = m.price || q&qPriceYou != 0
			m.priceSp = true
		}
		m.adj = m.adj || q&qAdj != 0
	}
}

// pays reports whether play a can be paid for.
func (m *solverMenu) pays(a Action) bool {
	if m.price || m.priceSp && a.Kind() != AkActivate {
		return m.walk(a)
	}
	s, k := m.s, m.k
	var at PayAt
	sl, flags, exact := NoSlot, kop.CostFlags(0), false
	var c kop.ManaCost
	switch a.Kind() {
	case AkCast, AkBestow, AkMayFlash:
		o := Obj(a.Source())
		ob := &s.objs[o]
		qf := &k.quietCard[ob.card]
		var ok bool
		if c, ok = m.castPrice(a, o, ob.card); !ok {
			return m.walk(a)
		}
		exact = a.Kind() == AkCast && a.Mode() == 0 && qf.bits&qSole != 0
		if m.adj || qf.bits&(qOpen|qRed|qAdj) != 0 {
			if a.Kind() == AkBestow {
				c = s.adjustCostBestow(k, m.p, ob.card, o, c)
			} else {
				c = s.adjustCost(k, m.p, ob.card, o, c)
			}
			// (a reduction for some target counts already)
			exact = exact && !s.boardLifeTgtDep(k, m.p, ob.card, o)
		}
		og := s.restrOriginOfObj(o)
		og.bestowed = a.Kind() == AkBestow
		at.desc = payDesc{class: pdSpell, card: ob.card, src: NoSlot, og: og, xCost: og.xCost || c.X > 0}
	case AkActivate:
		ob := &s.objs[Obj(a.Source())]
		card := ob.card
		if ob.zone == kop.ZoneBattlefield {
			sl = ob.slot
			card = s.cardAt(sl)
		}
		cd := &k.t.Cards[card]
		if a.Mode()&0x80 != 0 || int(a.Mode()) >= len(cd.Abilities) || cd.Abilities[a.Mode()].Kind != kop.AbActivated {
			return m.walk(a)
		}
		ab := &cd.Abilities[a.Mode()]
		flags = ab.Cost.Flags
		if flags&(kop.CostPowerUp|kop.CostWaterbend) != 0 || ab.OwnReduce != (kop.ValueRef{}) && sl == NoSlot {
			return m.walk(a)
		}
		c = s.abPlannedCost(k, ab, sl, m.p)
		exact = soleAbility(ab)
		if exact {
			if flags&kop.CostPayLife != 0 {
				at.Cost.Life = ab.Cost.N
			}
			if flags&kop.CostPayEnergy != 0 {
				at.Cost.Energy = ab.Cost.N
			}
		}
		at.desc = payDesc{class: pdAct, card: card, src: sl, xCost: c.X > 0}
	default:
		return m.walk(a)
	}
	exact = exact && c.X == 0
	if !exact {
		sl, flags = NoSlot, 0
	}
	if ok, sure := m.printed(&at, &c, sl, flags); sure && (exact || !ok) {
		return ok
	}
	return m.walk(a)
}

// castPrice is the least mana the cast a of card c asks before the cost
// statics, {X} aside; false: it may be cast for something else.
func (m *solverMenu) castPrice(a Action, o Obj, c CardID) (kop.ManaCost, bool) {
	s, k := m.s, m.k
	cd := &k.t.Cards[c]
	if k.quietCard[c].bits&qCredit != 0 {
		return kop.ManaCost{}, false // creatures, artifacts or cards pay a part of it
	}
	zone := s.objs[o].zone
	switch a.Kind() {
	case AkCast:
		switch {
		case zone == kop.ZoneHand && a.Mode() == 0 && a.Target() == 0:
			return cd.Cost, !cd.NoManaCost
		case zone == kop.ZoneHand && a.Mode() == 1 && !cd.NoManaCost:
			if cd.HasMultikicker || cd.Kicker == (kop.ManaCost{}) {
				return cd.Cost, a.Target() == 0
			}
			if hasKicker2(cd) {
				for sel := uint8(1); sel <= 3; sel++ {
					if a.Target() == kickAltTgtOf(sel) {
						return addCost(cd.Cost, kickSelPayment(cd, sel)), true
					}
				}
				return kop.ManaCost{}, false
			}
			return addCost(cd.Cost, kickerPayment(cd)), a.Target() == 0
		case zone == kop.ZoneGraveyard && a.Mode() == 2 && a.Target() == 0 && k.cards[c].kw&kop.KwFlashback != 0 && !s.fbGranted(k, o) && !s.fbLive(k, o):
			return cd.AltCost, true
		}
	case AkBestow:
		return cd.BestowCost, zone == kop.ZoneHand && a.Mode() == 0
	case AkMayFlash:
		if zone != kop.ZoneHand || a.Mode()&emergeViaBits != 0 || !cd.HasEmerge && a.Mode()&emergeGrantAct == 0 {
			break
		}
		most := 0 // the creature it may cost, the largest one
		for b := s.ctrlM[SeatIx(m.p)]; b.any(); b = b.rest() {
			if sl := b.first(); s.emergeCand(k, m.p, c, sl, a.Mode()&emergeGrantAct != 0) {
				most = max(most, s.emergeSacMV(k, sl))
			}
		}
		return emergeReduce(emergeActCost(cd, a.Mode()), most), true
	}
	return kop.ManaCost{}, false
}

// soleFlags are the parts of an ability's cost that touch no permanent but its source, and no mana.
const soleFlags = kop.CostTap | kop.CostSacSelf | kop.CostSorcery | kop.CostOncePerTurn | kop.CostOncePerGame | kop.CostLoyalty |
	kop.CostAddCtr | kop.CostRemoveCtr | kop.CostDiscardSelf | kop.CostExileSelf | kop.CostDiscard | kop.CostExileGrave | kop.CostPayLife | kop.CostPayEnergy

// soleAbility: a's cost is its printed mana and soleFlags alone.
func soleAbility(a *kop.Ability) bool {
	c := a.Cost
	if c.Flags&^soleFlags != 0 ||
		c.Flags&(kop.CostPayLife|kop.CostPayEnergy) != 0 && (c.N == 0 || c.Flags&(kop.CostDiscard|kop.CostExileGrave|kop.CostAddCtr|kop.CostRemoveCtr) != 0 ||
			c.Flags&kop.CostPayLife != 0 && c.Flags&kop.CostPayEnergy != 0) {
		return false
	}
	c.Mana, c.Flags, c.N, c.Ctr, c.Filter = kop.ManaCost{}, 0, 0, 0, 0
	return c == kop.Cost{}
}

// printed answers for a play whose whole cost is c and the parts in at; the
// source at sl is tapped or leaves as the cost flags f say. sure is false when
// the board has a mana ability the model does not hold.
func (m *solverMenu) printed(at *PayAt, c *kop.ManaCost, sl Slot, f kop.CostFlags) (ok, sure bool) {
	n := int(c.Generic)
	for _, x := range c.Pips {
		n += int(x)
	}
	hyb := m.hyb[:0]
	switch {
	case c.Snow != 0 || c.HybOrd&kop.HybBlackLife != 0:
		return false, false
	case c.Phyrexian():
		for i := range c.TbN() {
			hyb = append(hyb, 1<<c.TbCol(i))
		}
		at.Cost.Phyrexian = hyb
	case c.Tb != 0:
		return false, false
	default:
		for _, h := range c.Hyb {
			if h != 0 {
				hyb = append(hyb, paysolve.Mask(h)&paysolve.AnyType)
				n++
			}
		}
		at.Cost.Hybrid = hyb
	}
	m.hyb = hyb
	m.q.modLive() // reads the bound
	if n > m.q.bound && m.q.bound < int(quietInf) {
		tallySolver(StBound)
		return false, true
	}
	if !m.board() || m.asks {
		return false, false
	}
	at.Cost.Generic, at.Cost.Pips = c.Generic, c.Pips
	at.restr = m.s.restrFloatAdmits(m.k, m.p, &at.desc)
	m.owes = paysolve.Owed{Tap: f&kop.CostTap != 0, Gone: f&(kop.CostSacSelf|kop.CostExileSelf) != 0}
	m.owesAt = NoSlot
	if m.owes != (paysolve.Owed{}) {
		m.owesAt = sl
	}
	tallySolver(StDirect)
	ok, out := m.solve(at)
	m.owesAt = NoSlot
	return ok, !out
}

// board reads the permanents once for the whole menu; false: one of them has
// a mana ability the model does not hold.
func (m *solverMenu) board() bool {
	if !m.haveBase {
		m.haveBase, m.asks, m.owesAt = true, false, NoSlot
		var at PayAt
		for i := range m.boards {
			m.spareB = append(m.spareB, m.boards[i].b)
		}
		m.slots, m.vary, m.boards = m.slots[:0], m.vary[:0], m.boards[:0]
		at.uses = m.uses[:0]
		defer func() { m.uses = at.uses }()
		m.base = paysolve.Instance{Perms: m.base.Perms[:0]}
		s, k := m.s, m.k
		m.base.Life, m.base.Energy = max(0, s.payLife(k, m.p)), int(s.g.energy[m.p])
		grants := k.gen != nil && s.grantsLive(k) // a granted ability may be limited in what it pays
		for b := s.ctrlM[SeatIx(m.p)]; b.any(); b = b.rest() {
			sl := b.first()
			pm := s.payPerm(k, m.p, sl, &at)
			vary := k.quietCard[s.cardAt(sl)].bits&qVaries != 0 || grants && s.grantMay(k, sl)
			m.asks = m.asks || k.gen != nil && s.revealManaAbAt(k, sl) >= 0
			if len(pm.Uses) != 0 || pm.Class != 0 || vary {
				if vary {
					m.vary = append(m.vary, len(m.slots))
				}
				m.base.Perms = append(m.base.Perms, pm)
				m.slots = append(m.slots, sl)
			}
		}
		for c, n := range s.pl[SeatIx(m.p)].pool {
			m.base.Pool[c] = uint8(n)
		}
		m.baseBad = at.Bad != ""
	}
	return !m.baseBad
}

// solve asks the solver whether the board pays at.
func (m *solverMenu) solve(at *PayAt) (ok, out bool) {
	whole := m.board() // (it starts m.uses again)
	at.uses = m.uses
	defer func() { m.uses, at.uses = at.uses, nil }()
	if at.Taps != 0 || at.stays != 0 || !whole || m.asks {
		in := m.s.PayProblem(m.p, at)
		in.Spare = m.spare
		return paysolve.PaysWithin(in, solverSteps)
	}
	in := &m.base
	for _, i := range m.vary {
		in.Perms[i] = m.s.payPerm(m.k, m.p, m.slots[i], at)
	}
	in.Spare = m.spare
	if at.restr == 0 && len(at.Owed) == 0 && !m.spare {
		b := m.sorted()
		if (m.owesAt == NoSlot || m.idle(b)) && b.Asks(&at.Cost) {
			return b.Pays(&at.Cost, solverSteps)
		}
	}
	if at.restr != 0 {
		var rn [kop.NumManaKinds]uint8
		m.s.rbUnits(m.p, at.restr, &rn)
		for c, n := range rn {
			in.Held[c] += n
		}
	}
	in.Cost, in.Owed = at.Cost, nil
	if len(at.Owed) != 0 || m.owesAt != NoSlot {
		m.owed = m.owed[:0]
		for _, sl := range m.slots {
			w := at.Owed[m.s.perms[sl].obj]
			if sl == m.owesAt {
				w = m.owes
			}
			m.owed = append(m.owed, w)
		}
		in.Owed = m.owed
	}
	ok, out = paysolve.PaysWithin(in, solverSteps)
	in.Held = [kop.NumManaKinds]uint8{}
	return ok, out
}

// sortedBoard is the board sorted out for one reading of the permanents in vary.
type sortedBoard struct {
	b    *paysolve.Board
	vary []paysolve.Perm
}

// sorted is the solver's own reading of the board as base has it now, made once.
func (m *solverMenu) sorted() *paysolve.Board {
next:
	for i := range m.boards {
		x := &m.boards[i]
		for j, v := range m.vary {
			if !paysolve.Same(&x.vary[j], &m.base.Perms[v]) {
				continue next
			}
		}
		return x.b
	}
	in := m.base
	x := sortedBoard{}
	if len(m.vary) != 0 {
		in.Perms = append([]paysolve.Perm(nil), in.Perms...)
		for _, v := range m.vary {
			x.vary = append(x.vary, in.Perms[v])
		}
	}
	if n := len(m.spareB); n > 0 {
		x.b, m.spareB = m.spareB[n-1], m.spareB[:n-1]
		x.b.Reset(&in)
	} else {
		x.b = paysolve.NewBoard(&in)
	}
	m.boards = append(m.boards, x)
	return x.b
}

// idle reports that what the play does with its source changes no payment.
func (m *solverMenu) idle(b *paysolve.Board) bool {
	for i, sl := range m.slots {
		if sl == m.owesAt {
			return b.Idle(i)
		}
	}
	return true
}

// walk announces a on copies, answer by answer, until one of the costs met
// can be paid. It is PayJudge.Play without the parts only a judge needs.
func (m *solverMenu) walk(a Action) bool {
	switch a.Kind() {
	case AkTurnFaceUp:
		return m.judge(a)
	case AkActivate:
		if ob := &m.s.objs[Obj(a.Source())]; ob.zone == kop.ZoneBattlefield {
			if cd := &m.k.t.Cards[m.s.cardAt(ob.slot)]; int(a.Mode()) < len(cd.Abilities) && cd.Abilities[a.Mode()].Kind == kop.AbMana {
				return m.old(a)
			}
		}
	}
	tallySolver(StWalk)
	m.seen, m.left, m.leaves, m.bad = m.seen[:0], solverWalk, 0, false
	ok := m.announce(m.s, a, 0)
	if !ok && (m.bad || m.left < 0) {
		return m.old(a)
	}
	return ok
}

// old is the trial the solver replaces, for what it cannot answer.
func (m *solverMenu) old(a Action) bool {
	tallySolver(StOld)
	w := trialStates.Get().(*State)
	ok := m.s.finishes(&w, a, m.p)
	trialStates.Put(w)
	return ok
}

// judge answers for turning a permanent face up, which has no announcement to walk.
func (m *solverMenu) judge(a Action) bool {
	j := new(PayJudge)
	v := j.Play(m.s, m.p, a, solverWalk)
	return v.Payable || (v.Out || v.Bad != "") && m.old(a)
}

func (m *solverMenu) copyAt(depth int) *State {
	for len(m.walked) <= depth {
		w := new(State)
		w.pool = new(ForkPool)
		m.walked = append(m.walked, w)
	}
	return m.walked[depth]
}

// announce plays or answers a on a copy of from and goes on from there.
func (m *solverMenu) announce(from *State, a Action, depth int) bool {
	if m.left--; m.left < 0 {
		return false
	}
	tallySolver(StCopies)
	w := m.copyAt(depth)
	if depth == 0 {
		from.RichTwin(w, m.p)
	} else {
		w.CopyFrom(from)
	}
	ok, sure := m.run(w, a, depth)
	if !sure {
		m.walked[depth] = nil // left half way through a step
		m.walked = m.walked[:depth]
		m.bad = true
	}
	return ok
}

// run applies a on w and follows it; sure is false when the engine gave up.
func (m *solverMenu) run(w *State, a Action, depth int) (ok, sure bool) {
	defer func() {
		if recover() != nil {
			ok, sure = false, false
		}
	}()
	for len(m.asked) <= depth {
		m.asked = append(m.asked, new(Decision))
	}
	d := m.asked[depth]
	d.Kind, d.N = DkNone, 0
	for {
		w.pool.payStop = payStopArmed
		w.Apply(a)
		if w.pool.payStop == payStopArmed {
			w.StepOne(d)
		}
		if w.pool.payStop == payStopHit {
			w.pool.payStop = payStopOff
			return m.cost(w), true
		}
		w.pool.payStop = payStopOff
		if w.ctl != ctlBuild || d.Player != m.p || d.Kind == DkNone || d.Kind == DkPriority {
			return false, true // taken back: nothing is paid this way
		}
		if d.N != 1 {
			break
		}
		a = d.Options[0]
	}
	skip := d.Kind == DkChoose && (d.Sub == ChGenConvoke || d.Sub == ChGenDelve)
	// a price that depends on the target needs every target tried
	priced := d.Kind == DkTarget && w.bld().e.kind == seSpell && w.spellTgtDep(w.k(), m.p, w.bld().e.card, w.bld().e.obj)
	// Modes and targets that change no price: when one answer is out of reach
	// at X = 0, or without an {X}, all of them are.
	flat := !priced && (d.Kind == DkTarget || d.Kind == DkModes && w.modesFree(m.p))
	same := 0
	for i, b := range d.Options[:d.N] {
		if skip && b.Kind() != AkDone {
			continue // the solver decides those (Use, Cost.Free)
		}
		if d.Kind == DkChoose && slices.ContainsFunc(d.Options[:i], func(c Action) bool { return w.sameToPay(c, b) }) {
			continue // a token like one tried already
		}
		if d.Kind == DkChoose && d.Sub == ChMultikick && b.Kind() == AkChoose && b.Mode() == 0 && a.Kind() == AkCast && a.Mode()&1 != 0 {
			continue // cast "with replicate" and then none of it: the plain cast, a play of its own
		}
		n, ns, nl := m.leaves, len(m.seen), m.least
		if m.announce(w, b, depth+1) {
			return true, true
		}
		if m.left < 0 || m.bad {
			return false, true
		}
		if d.Kind == DkChoose && d.Sub == ChX && m.leaves > n && !w.tapsNeedOwing() {
			return false, true // a larger X costs more
		}
		if flat && m.least > nl {
			return false, true
		}
		if m.leaves > n && len(m.seen) == ns && !priced {
			if same++; same == 2 {
				return false, true // the answers here do not change what is paid
			}
		}
	}
	return false, true
}

// modesFree: the modes of the spell or ability being announced, and what they
// target, change nothing of its price.
func (s *State) modesFree(p uint8) bool {
	b := s.bld()
	return b.e.kind != seSpell || !s.k().t.Cards[b.e.card].HasModeCost && !s.spellTgtDep(s.k(), p, b.e.card, b.e.obj)
}

// sameToPay: the two answers name tokens a payment can't tell apart.
func (s *State) sameToPay(a, b Action) bool {
	if a.Kind() != AkChoose || !IsObjTarget(a.Source()) || !IsObjTarget(b.Source()) || !s.likeAnswer(a, b) {
		return false
	}
	x, y := s.objs[Obj(a.Source())].slot, s.objs[Obj(b.Source())].slot
	return x != NoSlot && y != NoSlot && s.objs[Obj(a.Source())].of&ofToken != 0 && s.objs[Obj(b.Source())].of&ofToken != 0 &&
		(s.perms[x].flags^s.perms[y].flags)&(pfTapped|pfSick) == 0
}

// cost reads the cost announced on w and asks whether the board pays it.
func (m *solverMenu) cost(w *State) bool {
	tallySolver(StLeaves)
	m.leaves++
	at := w.PayAtNow()
	least := w.bld().e.x == 0
	u := w.Undos()
	w.finishBuild(w.k())
	if w.Undos() != u {
		m.leaves--
		return false // undone even so: no payment of mana is the reason
	}
	if w.ctl == ctlBuild {
		at.Bad = "payment not finished in one step"
	}
	at.payAtDone(m.s, w, m.p)
	if m.noTaps {
		at.Taps = 0
		if !at.lean {
			at.stays = 0
		}
	}
	if m.noDelve {
		at.Cost.Free = 0
	}
	if at.Bad != "" {
		m.bad = true
		return false
	}
	for i := range m.seen {
		if samePay(&m.seen[i], &at) {
			if least {
				m.least++
			}
			return false
		}
	}
	ok, out := m.solve(&at)
	if !ok && !out && at.stays != 0 && !at.lean {
		alone := at
		alone.Taps, alone.stays = at.Taps&^at.given, 0 // without convoke, what gives it may go for mana
		ok, out = m.solve(&alone)
	}
	if out {
		m.bad = true
	}
	if !ok {
		m.seen = append(m.seen, at)
		if least {
			m.least++
		}
	}
	return ok
}

// solverCardBits is card i's solver bits.
func solverCardBits(t *kop.Table, k *prep, i int) (q uint32) {
	cd := &t.Cards[i]
	pc := &k.cards[i]
	for ai := range cd.Abilities {
		a := &cd.Abilities[ai]
		switch a.Kind {
		case kop.AbStatic:
			switch a.Static.Kind {
			case kop.StatContinuous:
				if a.Static.GrantSt != 0 {
					q |= qPrice
				}
			case kop.StatReduceCost, kop.StatIncreaseCost:
				q |= qAdj
			case kop.StatCantBlock, kop.StatCantBlockBy, kop.StatMustAttack, kop.StatCantAttack, kop.StatCDAPT, kop.StatNoMaxHandSize,
				kop.StatExtraLandPlay, kop.StatPlayerHexproof, kop.StatCantBeCast, kop.StatPanharmonicon, kop.StatHexproofOwnColors,
				kop.StatOverride, kop.StatControl, kop.StatOptionalAttackCost, kop.StatExtraBlock, kop.StatUnspentMana, kop.StatCantTarget,
				kop.StatMustBlock, kop.StatCastWithFlash, kop.StatRetraceGrant, kop.StatDredgeGrant,
				kop.StatUntapAdjust, kop.StatCantActivate, kop.StatCantGainLife, kop.StatCantPreventDamage:
			case kop.StatPayLifeBlack:
				q |= qPriceYou
			case kop.StatStackKw:
				q |= qPriceSp
			case kop.StatMayPlayFrom:
				switch {
				case a.Static.StFlags&kop.StSeatActive != 0:
					q |= qPrice // the active player's
				case a.Static.Zone == kop.ZoneLibrary && a.Static.StFlags&(kop.StFreeOnly|kop.StMayZeroAlt) == 0:
					// (castPrice reads no cast from there)
				default:
					q |= qPriceSp
				}
			default:
				q |= qPrice
			}
		case kop.AbMana:
			if a.ManaRestrict != 0 || a.ManaRestrictAb != 0 || a.AFlags&kop.AfManaNonSpell != 0 || a.ManaReveal {
				q |= qVaries
			}
		}
	}
	if cd.Convoke || cd.Delve || cd.Improvise || cd.SpellWaterbend != 0 || cd.Harmonize || cd.HasOffering || cd.HasMayFlash {
		q |= qCredit
	}
	add := *spellAddCost(k, CardID(i))
	add.Mana = kop.ManaCost{}
	if add == (kop.Cost{}) && !cardTgtDepCost(t, cd) && !pc.land && !cd.NoManaCost && !cd.HasModeCost && !cd.HasOffering && !cd.HasAltAdd && cd.Teamwork == 0 && len(cd.Faces) == 0 && cd.FaceMode == 0 &&
		q&(qPrice|qPriceSp|qPriceYou) == 0 {
		q |= qSole
	}
	return q
}

// richMenu: s is the position of solverPriority's first menu, whose player's
// floating mana pays for anything: no source is counted and nothing is planned.
func (s *State) richMenu() bool { return s.pool != nil && s.pool.rich }

// payStops ends the step at the payment of the play under way; a trigger's
// own build goes on.
func (s *State) payStops(d *Decision) bool {
	if s.bld().e.kind == seTrigger {
		return false
	}
	s.pool.payStop = payStopHit
	d.Kind, d.Player, d.N = DkPriority, SeatIx(s.bld().e.ctrl), 1
	d.Options[0] = MakeAction(AkPass, 0, 0, 0)
	return true
}
