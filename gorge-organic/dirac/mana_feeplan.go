package dirac

import (
	"math/bits"
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Config.PlanFees: how the mana of a ward or an "unless you pay" cost is found.
//
// The window (payWindow) taps the untapped sources in the order they entered until the pool pays. gorge poses that window to its
// player, who may tap anything; the lockstep's answer to it is the first useful source, and the kernel plays that answer. So a fee
// that could be paid was sometimes not (Fetid Heath before a Swamp for {1}{B}), and one that was paid could take more lands
// than it needed (three Islands before a Forest for {1}{G}).
//
// With PlanFees the kernel looks for a whole payment first, on a fork, with the transitions that spend for real:
//
//  1. the pool, with the floating restricted mana that may pay a fee (CR 106.6);
//  2. the planner of casts and activations (tapForPK), so a fee is paid as well as a spell is;
//  3. abilities whose cost is counters or {E}, and the filters the planner has no unit for: a source funds the filter, the filter's mana pays (CR 605.3b), feeSearch;
//  4. the window as it was, for the sources none of these know, and for the sacrifice of another permanent (mana_feesac.go).
//     Not finding a payment in 1 to 3 never makes a fee unpayable.
//
// A payment that would take the payer's last life is not made for them. A fee that cannot be paid taps nothing and spends nothing,
// except where the window has to ask which permanent to tap (a tap-another source): its earlier taps are real by then.
//
// Off in the lockstep, whose reference answers the window in order. It covers every seat of a game.

// feeNodes bounds feeSearch. Running out finds nothing, and the window has its turn.
const feeNodes = 400

func (s *State) planFees() bool { return s.divO&divPlanFees != 0 }

// SetPlanFees switches Config.PlanFees on or off in a live game.
func (s *State) SetPlanFees(on bool) {
	s.divO &^= divPlanFees
	if on {
		s.divO |= divPlanFees
	}
}

// payFee is payWindow under PlanFees.
//
//go:noinline
func (s *State) payFee(k *prep, p uint8, cost *kop.ManaCost, unless bool) (paused, short bool) {
	if paused, short = s.payFeeLiving(k, p, cost, unless); !short || paused || !k.painMana || s.pl[SeatIx(p)].life <= 0 {
		return paused, short
	}
	// only damage that takes the last life is left: an effect, not a cost, so the player may (CR 120.3, 605.3a, 704.5a)
	t := s.fork()
	defer s.unfork()
	if !t.feeFind(k, p, cost, unless, true) {
		return false, true
	}
	s.CopyFrom(t)
	return false, false
}

// payFeeLiving is payFee with a payment that leaves the payer a life.
func (s *State) payFeeLiving(k *prep, p uint8, cost *kop.ManaCost, unless bool) (paused, short bool) {
	t := s.fork()
	paid := t.feeFind(k, p, cost, unless, false)
	if paid {
		s.CopyFrom(t)
	}
	s.unfork()
	if paid {
		return false, false
	}
	t = s.fork()
	defer s.unfork()
	life := t.pl[SeatIx(p)].life
	paused, short = t.payWindowWalk(k, p, cost, unless)
	switch {
	case paused || t.manaAskWaiting():
		return s.payWindowWalk(k, p, cost, unless) // it stops to ask, such as which permanent to tap
	case short || t.feeKills(p, life):
		if t.g.stalled != 0 && s.g.stalled == 0 {
			s.capFull(t.g.stalled) // the walk met a source the kernel does not model: say so, not "unpaid"
		}
		return false, true
	}
	s.CopyFrom(t)
	return false, false
}

// feePayable reports whether payFee would pay cost now: the offer's question.
//
//go:noinline
func (s *State) feePayable(k *prep, p uint8, cost *kop.ManaCost, unless bool) bool {
	t := s.fork()
	defer s.unfork()
	paused, short := t.payFee(k, p, cost, unless)
	return paused || !short
}

// payFeeLeaving is payFee for a cost that also asks for life: it pays the mana only if the payer can still pay life afterwards.
// A payment that stops to ask counts as made.
//
//go:noinline
func (s *State) payFeeLeaving(k *prep, p uint8, cost *kop.ManaCost, life int, unless bool) bool {
	t := s.fork()
	defer s.unfork()
	if paused, short := t.payFee(k, p, cost, unless); !paused && (short || life > 0 && t.payLife(k, p) < life) {
		return false
	}
	s.CopyFrom(t)
	return true
}

// feeOffered is the offer of an instruction's mana fee, with the life it may also cost (F's, Ripples of Undeath's {1} and 3 life).
//
//go:noinline
func (s *State) feeOffered(k *prep, p uint8, skip uint16, amt int, pips int16, f kop.FilterID) bool {
	c := s.numTimesCost(k, amt, pips)
	s.payManaHyb(k, f, &c)
	s.announcedHyb(&c)
	t := s.fork()
	defer s.unfork()
	return t.payFeeLeaving(k, p, &c, int(kop.PayManaLife(f)), skip&pfWard == 0)
}

// payTrigCost pays the mana of a trigger's own "you may pay" (extort). Under PlanFees a whole payment is looked for first (feeFind), one
// that leaves the life the cost also takes; then, as without it, the plan and the window.
func (s *State) payTrigCost(k *prep, p uint8, cost *kop.ManaCost) bool {
	if s.planFees() {
		life := s.trigCostLife(k)
		if s.payTrigFee(k, p, cost, life) {
			return true
		}
		if kept, ok := s.trigSacPlan(k, p, cost, life); ok {
			s.g.winMode = winPay // the payer picks what to sacrifice (raGenWinTap); the answer finishes the payment (applyAskWinTap)
			paused, short := s.payWindowTail(k, p, cost, false, s.feeSacWalk(k, p, cost, kept, true))
			if !paused {
				s.g.winMode = winNone
			}
			return !paused && !short
		}
	}
	return s.payReplanned(k, p, cost)
}

// trigSacPlan reports whether a trigger's own cost, with life beside it, is paid only by sacrificing another permanent for mana
// (Phyrexian Tower's {B}{B} for extort; CR 605.3a), and which sources give no plain mana to it (feeSacPlan).
//
//go:noinline
func (s *State) trigSacPlan(k *prep, p uint8, cost *kop.ManaCost, life int) (kept slotMask, ok bool) {
	if kept, ok = s.feeSacPlan(k, p, cost, false); !ok {
		return kept, false
	}
	for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() { // a source the payment does without stays untapped
		if sl := m.first(); !kept.has(sl) && s.windowCanTap(k, sl) && s.feeSacTry(k, p, cost, false, kept.with(sl), true) {
			kept = kept.with(sl)
		}
	}
	if life == 0 {
		return kept, true
	}
	t := s.fork()
	defer s.unfork()
	t.g.winMode = winNone
	_, short := t.payWindowTail(k, p, cost, false, t.feeSacWalk(k, p, cost, kept, true))
	return kept, !short && t.payLife(k, p) >= life
}

// payTrigFee is payTrigCost's whole payment; on false nothing is tapped or spent.
//
//go:noinline
func (s *State) payTrigFee(k *prep, p uint8, cost *kop.ManaCost, life int) bool {
	t := s.fork()
	defer s.unfork()
	if !t.feeFind(k, p, cost, false, false) || life > 0 && t.payLife(k, p) < life {
		return false
	}
	s.CopyFrom(t)
	return true
}

// trigFeePayable reports whether payTrigCost would pay cost, with life beside it, now: the offer's question. A payment that stops to
// ask counts as made.
//
//go:noinline
func (s *State) trigFeePayable(k *prep, p uint8, cost *kop.ManaCost, life int) bool {
	t := s.fork()
	defer s.unfork()
	if t.payTrigFee(k, p, cost, life) {
		return true
	}
	if _, ok := t.trigSacPlan(k, p, cost, life); ok {
		return true
	}
	before := t.pl[SeatIx(p)].life
	paid := t.payReplanned(k, p, cost)
	return t.manaAskWaiting() || t.res.ask == raGenWinTap ||
		paid && !t.feeKills(p, before) && (life == 0 || t.payLife(k, p) >= life)
}

// trigCostLife is the life the parked PayMana ask takes beside its mana.
func (s *State) trigCostLife(k *prep) int {
	in := &s.prog(k)[s.res.pc]
	if !in.IsPayMana() || in.C&0xF == kop.PayManaX {
		return 0
	}
	return int(kop.PayManaLife(in.F)) + s.payPipLife(k)
}

// feeFind pays cost on s, a fork, or reports false and leaves s in any state. lethal: its sources' damage may take the last life.
func (s *State) feeFind(k *prep, p uint8, cost *kop.ManaCost, unless, lethal bool) bool {
	pl := &s.pl[SeatIx(p)]
	for c := range s.g.winHeld {
		pl.pool[c] += s.g.winHeld[c] // what the window kept aside before it stopped to ask
	}
	s.g.winHeld = [kop.NumManaKinds]uint8{}
	s.setUnlessWin(unless)
	fs := feeSearch{k: k, p: p, cost: *cost, life: pl.life, stalled: s.g.stalled, nodes: feeNodes}
	if lethal {
		fs.life = 0 // (feeKills)
	}
	if !fs.pays(s) && !fs.plan(s) && !fs.counters(s, 0, feeCounters) && !fs.filters(s) {
		return false
	}
	s.setUnlessWin(false)
	if m := s.restrPoolNonSpell(k, p); m != 0 {
		s.payRestrSpend(k, p, m, cost, 0, NoObj, false)
	} else {
		s.payFromPool(p, cost, 0)
	}
	return !s.unlessLifeShort(k, p) // the fee's own life, after a painland's damage (cost_unlesslife.go)
}

// feeKills: p had life left before the payment and has none after it.
func (s *State) feeKills(p uint8, before int16) bool {
	return before > 0 && s.pl[SeatIx(p)].life <= 0
}

type feeSearch struct {
	k       *prep
	p       uint8
	cost    kop.ManaCost // a copy: the closures below would send the caller's to the heap
	life    int16
	stalled uint8
	nodes   int
	open    int   // the sources the payment must leave untapped
	least   int16 // the life the payment must leave
}

// ok: the transitions that led to t may stand.
func (fs *feeSearch) ok(t *State) bool {
	return !t.feeKills(fs.p, fs.life) && (fs.least == 0 || t.pl[SeatIx(fs.p)].life >= fs.least) && t.g.stalled == fs.stalled && !t.manaAskWaiting()
}

// pays: t's pool, with the restricted mana a fee may spend, covers the cost.
func (fs *feeSearch) pays(t *State) bool {
	c := t.restrShortNonSpell(fs.k, fs.p, fs.cost)
	return t.poolPays(fs.p, &c)
}

// plan taps t's sources as the planner would for a spell of this cost; on false t is as it was.
func (fs *feeSearch) plan(t *State) bool {
	u := t.fork()
	defer t.unfork()
	c := u.restrShortNonSpell(fs.k, fs.p, fs.cost)
	var pk planner
	pk.try, pk.noSpare = true, true
	u.tapForPK(fs.k, fs.p, &c, 0, NoObj, false, false, &pk)
	if !fs.ok(u) || !fs.pays(u) || u.planSacs() != t.planSacs() {
		return false // the planner picks what an altar sacrifices; here the payer does (mana_feesac.go)
	}
	t.CopyFrom(u)
	return true
}

// feeCounters is the most sources feeSearch pays with an ability that costs counters or energy.
const feeCounters = 3

// counters pays with up to n sources, from slot from up, whose mana costs counters or {E} (Solar Transformer's "{T}, Pay {E}: Add one
// mana of any color"): the plan knows such a source by its first ability only. On true t holds the payment's mana, on false t is as
// it was.
func (fs *feeSearch) counters(t *State, from Slot, n int) bool {
	k := fs.k
	if !k.ctrMana || n == 0 {
		return false
	}
	for m := t.scriptCtr(k, fs.p); m.any(); m = m.rest() {
		sl := m.first()
		a := k.ctrAbOf(t.cardAt(sl))
		if sl < from || a == nil || sacCtrManaAb(a) || kop.StoreManaAb(a) {
			continue
		}
		pool := t.pl[SeatIx(fs.p)].pool
		col, tried := -1, false
		for c := 0; c < 5 && ctrAnyColour(a); c++ {
			if fs.cost.Pips[c] <= pool[c] || uint8(a.ManaColors)&(1<<c) == 0 {
				continue
			}
			tried = true
			if col = c; fs.counter(t, sl, col, n) {
				return true
			}
		}
		if !tried && fs.counter(t, sl, -1, n) {
			return true
		}
	}
	return false
}

// counter activates the source at sl for colour col (-1: the one it makes, or its first) and pays the cost with what that leaves and
// up to n-1 more such sources.
func (fs *feeSearch) counter(t *State, sl Slot, col, n int) bool {
	if fs.nodes--; fs.nodes < 0 {
		return false
	}
	u := t.fork()
	defer t.unfork()
	u.ctrGap(fs.k, fs.p, sl, col)
	if !fs.ok(u) || !fs.pays(u) && !fs.plan(u) && !fs.counters(u, sl, n-1) && !fs.filters(u) {
		return false
	}
	t.CopyFrom(u)
	return true
}

// filters pays with filters: the first payment found, or one that uses fewer sources if there is one. On true t holds the payment's
// mana, on false t is as it was.
func (fs *feeSearch) filters(t *State) bool {
	if fs.k.gen == nil || !fs.k.gen.anyFilt {
		return false
	}
	most := 0
	for m := t.ctrlM[SeatIx(fs.p)].and(t.occ); m.any(); m = m.rest() {
		if fs.filter(t, m.first()) {
			most++
		}
	}
	if most == 0 {
		return false
	}
	u := t.fork()
	defer t.unfork()
	open := fs.untapped(t)
	if !fs.within(u, most, 0) {
		return false
	}
	used := open - fs.untapped(u)
	for n := 1; n < used && fs.least == 0; n++ { // (to keep a life any payment will do: a cast is paid many times over in a search)
		fs.nodes = feeNodes
		v := t.fork()
		if fs.within(v, min(n, most), open-n) {
			u.CopyFrom(v)
			used = n
		}
		t.unfork()
	}
	t.CopyFrom(u)
	return true
}

// within pays with up to most filters, the fewest that do it, and leaves at least open sources untapped.
func (fs *feeSearch) within(t *State, most, open int) bool {
	fs.open = open
	for n := 1; n <= most; n++ {
		if fs.oneMore(t, n) {
			return true
		}
	}
	return false
}

// untapped counts p's untapped permanents: what a payment taps or sacrifices is no longer one.
func (fs *feeSearch) untapped(t *State) (n int) {
	for m := t.ctrlM[SeatIx(fs.p)].and(t.occ); m.any(); m = m.rest() {
		if t.perms[m.first()].flags&pfTapped == 0 {
			n++
		}
	}
	return n
}

// filter: feeSearch may activate the filter at sl now. One with no {T} and no limit (mana_filterrepeat.go) is the window's.
func (fs *feeSearch) filter(t *State, sl Slot) bool {
	return fs.k.gen.has(t.cardAt(sl), gfFilt) && !t.filtRepeat(fs.k, sl) && t.filtUsable(fs.k, sl)
}

// oneMore pays with exactly n more filters.
func (fs *feeSearch) oneMore(t *State, n int) bool {
	for m := t.ctrlM[SeatIx(fs.p)].and(t.occ); m.any(); m = m.rest() {
		if sl := m.first(); fs.filter(t, sl) && fs.fund(t, sl, 0, t.filtFee(fs.k, sl), n) {
			return true
		}
	}
	return false
}

// fund activates the filter at f, for its fee tapping up to taps sources from slot from up where the pool does not do, and pays the
// cost with what that leaves and n-1 filters more.
func (fs *feeSearch) fund(t *State, f, from Slot, taps, n int) bool {
	if fs.nodes--; fs.nodes < 0 {
		return false
	}
	if t.filtPaid(fs.k, fs.p, f) && fs.answer(t, f, n) {
		return true
	}
	if taps == 0 {
		return false
	}
	kinds := uint8(0x3f) // the mana that pays the filter's fee
	if c, ok := t.filtPip(fs.k, f); ok {
		kinds = 1 << c
	} else if a, b, ok := t.filtHyb(fs.k, f); ok {
		kinds = 1<<a | 1<<b
	}
	for m := t.ctrlM[SeatIx(fs.p)].and(t.occ); m.any(); m = m.rest() {
		sl := m.first()
		if sl < from || sl == f || !t.canTapForMana(fs.k, sl) {
			continue
		}
		for c := t.srcMaskAt(t.manaPCGen(fs.k, sl), sl) & kinds; c != 0; c &= c - 1 {
			if fs.step(t, filtStep{sl: sl, ans: uint8(bits.TrailingZeros8(c))}, func(u *State) bool { return fs.fund(u, f, sl+1, taps-1, n) }) {
				return true
			}
		}
	}
	return false
}

// answer activates the filter at f, whose fee t's pool covers, for each mana it can make.
func (fs *feeSearch) answer(t *State, f Slot, n int) bool {
	ab := t.filtAb(fs.k, f)
	mask := uint8(ab.ManaColors) & 0x3f
	if ab.ManaColors == kop.ColAny {
		mask = 0x1f
	}
	for c := mask; c != 0; c &= c - 1 {
		if fs.spend(t, filtStep{sl: f, ans: 1 + uint8(bits.TrailingZeros8(c)), gap: true}, n) {
			return true
		}
	}
	if kop.HybridFilterManaAb(ab) { // one of each, the answer between {W}{W} and {B}{B}
		st := filtStep{sl: f, ans: 1 + uint8(bits.TrailingZeros8(mask)), gap: true}
		for c := mask; c != 0; c &= c - 1 {
			st.alloc[bits.TrailingZeros8(c)] = 1
		}
		return fs.spend(t, st, n)
	}
	return false
}

// spend takes the filter's step st and pays the cost with what it leaves and n-1 filters more. Which floating mana pays the
// filter's fee is the kernel's choice first; if that leaves the cost unpaid, each colour that floats is tried.
func (fs *feeSearch) spend(t *State, st filtStep, n int) bool {
	rest := func(u *State) bool {
		switch {
		case fs.untapped(u) < fs.open:
			return false
		case n > 1:
			return fs.oneMore(u, n-1)
		}
		return fs.pays(u) || fs.plan(u) && fs.untapped(u) >= fs.open
	}
	if fs.step(t, st, rest) {
		return true
	}
	pool := t.pl[SeatIx(fs.p)].pool
	if t.filtFee(fs.k, st.sl) != 1 || int(slices.Max(pool[:])) == poolTotal(&t.pl[SeatIx(fs.p)]) {
		return false // the fee has no choice of colour
	}
	for c := range pool {
		if st.feeCol = uint8(1 + c); pool[c] != 0 && fs.step(t, st, rest) {
			return true
		}
	}
	return false
}

// step takes st on a copy and goes on from there; on true t is the copy.
func (fs *feeSearch) step(t *State, st filtStep, next func(*State) bool) bool {
	u := t.fork()
	defer t.unfork()
	u.filtDo(fs.k, fs.p, st)
	if !fs.ok(u) || !next(u) {
		return false
	}
	t.CopyFrom(u)
	return true
}
