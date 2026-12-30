package dirac

import (
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Which creature is sacrificed for mana (Phyrexian Tower's "{T}, Sacrifice a creature: Add {B}{B}", Phyrexian Altar).
//
// The player who activates such an ability chooses the permanent (CR 601.2h, 602.2b, 701.21a), and needn't activate it at all
// (CR 605.3a). The searches that find a play's mana chose for them: the first creature, or the one of the least mana value. Where
// games are played and not compared with gorge (Config.PlanFees) the play a player names is tried first:
//   - with no such sacrifice. If it can be paid for, it is, and nothing is asked.
//   - else with the fewest that pay for it. Each permanent that can be sacrificed with the play still completed is an option
//     (ChCostSacrifice), asked before anything is tapped. With one option nothing is asked.
//
// The answers bind every search and payment of that play (sacXCands is where they all read their candidates).
//
// A cost the player may pay in more than one amount (an {X}, a Phyrexian pip, a repeated kicker) is always payable with fewer
// sacrifices, so for those the ability can also be activated by itself first: mana_sacoffer.go.

// sacAskMax is the most sacrifices of one play that are asked for; the engine picks any more.
const sacAskMax = 6

const (
	sacOff    uint8 = iota
	sacArmed        // the next applyPriority plays act under the answers
	sacLive         // they bind the play that is starting: the searches before it included
	sacPaying       // they bind its payment, until the next priority
)

// sacAskRec is the question's record. It lives in a cold region, so a table without such a card carries none.
type sacAskRec struct {
	act   Action
	opts  slotMask // the permanents that can be chosen now
	picks [sacAskMax]Obj
	n     uint8 // the answers so far
	max   uint8 // the sacrifices this play takes
	done  uint8 // those made
	mode  uint8
	solo  bool  // act is the sacrifice ability itself (mana_sacoffer.go)
	first bool  // the rest of the cost is paid for before the one sacrifice (mana_sacself.go)
	offer bool  // only whether some sacrifice completes the play is asked, after the searches found none (sacSelfOffers)
	loose bool  // sacLoose's sources are tapped before that
	tap   uint8 // the mana, plus one, that the creature to sacrifice is tapped for before that
	nheld uint8
	held  [maxHeldGrants]heldGrant // the grants of what was sacrificed for the play's mana (trig_heldgrant.go)
}

var coldSacAsk = newCold[sacAskRec]("sacAsk", func(g *genPrep) int {
	if g.uses.has(useSacMana) {
		return 1
	}
	return 0
})

// useSacMana: some card's mana ability sacrifices another permanent.
var useSacMana = newGenUse(func(t *kop.Table) bool {
	for i := range t.Cards {
		for j := range t.Cards[i].Abilities {
			if a := &t.Cards[i].Abilities[j]; a.Kind == kop.AbMana && kop.SacXMana(a) {
				return true
			}
		}
	}
	return false
})

// DebugNoSacAsk leaves the choice to the searches (mutation tests).
var DebugNoSacAsk bool

func (s *State) sacRec() *sacAskRec {
	if r := coldSacAsk.of(s); len(r) != 0 {
		return &r[0]
	}
	return nil
}

// sacBind narrows the candidates m of a sacrifice for mana to what the player answered.
func (s *State) sacBind(m slotMask) slotMask {
	r := s.sacRec()
	if r == nil || r.mode < sacLive {
		return m
	}
	if r.done >= r.max {
		return slotMask{}
	}
	if r.done < r.n {
		o := &s.objs[r.picks[r.done]]
		if o.zone != kop.ZoneBattlefield || o.slot == NoSlot || !m.has(o.slot) || s.costTakes(o.slot) {
			return slotMask{}
		}
		return slotMask{}.with(o.slot)
	}
	return m
}

// sacPromised: o is still to be sacrificed for the mana of the play under way, so it pays no other part of the cost (CR 118.3).
func (s *State) sacPromised(o Obj) bool {
	r := s.sacRec()
	return r != nil && r.mode >= sacLive && r.done < r.n && slices.Contains(r.picks[r.done:r.n], o)
}

// sourceStays is what an ability's cost may ask for with its source gone.
const sourceStays = kop.CostSac | kop.CostDiscard | kop.CostPayLife | kop.CostTapX | kop.CostExileGrave | kop.CostSorcery | kop.CostOncePerTurn |
	kop.CostOncePerGame | kop.CostPayEnergy

// costTakes: the cost of the play under way takes the permanent at sl in another way than for its mana: it is chosen for that, or it is
// the source and the cost sacrifices it, taps it or uses its counters.
func (s *State) costTakes(sl Slot) bool {
	if !s.buildLive() {
		return false
	}
	if s.picked(s.perms[sl].obj) {
		return true
	}
	e := &s.bld().e
	if e.kind != seAbility || e.ab == 255 || s.srcSlot() != sl || int(e.ab) >= len(s.k().t.Cards[e.card].Abilities) {
		return false
	}
	c := &s.k().t.Cards[e.card].Abilities[e.ab].Cost
	return c.Flags&^sourceStays != 0 || c.Exert
}

// sacCount moves the count of sacrifices made by n: one made, or a planner's look at the ones after it.
func (s *State) sacCount(n int) {
	if r := s.sacRec(); r != nil && r.mode >= sacLive {
		r.done = uint8(int(r.done) + n)
	}
}

// sacRelease ends the answers' hold at a priority: the play is complete or taken back. (A search that runs a copy to its priority
// before the play has begun is still bound.)
func (s *State) sacRelease() {
	if r := s.sacRec(); r != nil && r.mode == sacPaying {
		r.mode = sacOff
	}
	s.heldGrantsEnd()
}

// applyPriorityPaying is applyPriority with the priority holder's own table to pay from, under the answers given for this play.
func (s *State) applyPriorityPaying(k *prep, a Action) {
	if s.sacPlayAct(k, a) {
		s.sacPlayDo(k, s.prio, s.objs[Obj(a.Source())].slot)
		return
	}
	if s.freeHostAct(k, a) {
		s.freeHostDo(k, s.prio, s.objs[Obj(a.Source())].slot)
		return
	}
	r := s.sacRec()
	searched := r != nil && r.mode == sacLive // a search for the play's mana acts on its copy: the answers go on binding it
	if r != nil && !searched {
		s.heldGrantsEnd()
		if r.mode == sacArmed && r.solo {
			s.sacSoloDo(k)
			return
		}
		if r.mode == sacArmed {
			r.mode = sacLive
			if r.loose {
				s.sacLooseTap(k, s.prio, a)
			}
			if r.tap != 0 {
				s.sacTapFirst(k, s.prio, s.objs[r.picks[0]].slot, r.tap)
			}
			if r.loose {
				s.sacEnergyTap(k, s.prio, a)
			}
		} else {
			r.mode = sacOff
		}
	}
	// a pass may resolve the top of the stack, which reads the game's own table
	s.applyPriority(s.payTable(k, a.Kind() != AkPass && s.paysLifeForBlack(k, s.prio)), a)
	s.payTableDone(k)
	if r != nil && !searched && r.mode == sacLive {
		r.mode = sacPaying
	}
}

// sacAskBegin tries play a and asks which permanents to sacrifice for its mana; false: nothing to ask, a is played now.
//
//go:noinline
func (s *State) sacAskBegin(k *prep, a Action) bool {
	r := s.sacRec()
	if r == nil || a.Kind() == AkPass || a.Kind() == AkPlayLand || s.offerM&offerTrial != 0 || !s.planFees() || DebugNoSacAsk || s.freeHostAct(k, a) || s.sacPlayAct(k, a) {
		return false
	}
	p := s.prio
	if s.sacSoloAct(k, a) {
		*r = sacAskRec{act: a, max: 1, solo: true}
		return s.sacAskNext(k, p)
	}
	if !s.feeSacs(k, p).any() {
		return false
	}
	if !s.offerAll(p) && s.sacFlexible(k, a) {
		return false // no menu for the ability itself: its dearer answers need the searches' own pick
	}
	*r = sacAskRec{act: a}
	most := s.sacMost(k, p)
	for r.max = 0; !s.sacTry(k, p); r.max++ {
		if r.max == 0 && a.Kind() == AkActivate {
			r.max = 1 // each creature is tried by itself
			if r.opts = s.sacVictims(k, p); r.opts.any() {
				break
			}
		}
		if r.max < most {
			continue
		}
		if r.max = 1; a.Kind() != AkActivate {
			if r.opts = s.sacVictims(k, p); r.opts.any() {
				break
			}
		}
		*r = sacAskRec{}
		return false // no trial completes it: the searches have their way
	}
	return s.sacAskNext(k, p)
}

// sacMost is the most sacrifices for mana of one play that p can make: a source that taps for it makes one.
func (s *State) sacMost(k *prep, p uint8) uint8 {
	n := 0
	for m := s.feeSacs(k, p); m.any(); m = m.rest() {
		if k.tapXAbOf(s.cardAt(m.first())).Cost.Flags&kop.CostTap == 0 {
			return sacAskMax
		}
		n++
	}
	return uint8(min(n, sacAskMax))
}

// sacAskNext finds the permanents that can be sacrificed next and poses them. With one it goes on by itself; with every answer
// given the play is made. true: the question waits.
func (s *State) sacAskNext(k *prep, p uint8) bool {
	r := s.sacRec()
	for r.n < r.max {
		if !r.opts.any() {
			r.opts = s.sacVictims(k, p)
		}
		if !r.opts.any() {
			break
		}
		if r.opts.rest().any() {
			s.ctl = ctlSacAsk
			return true
		}
		r.picks[r.n] = s.perms[r.opts.first()].obj
		r.n++
		r.opts = slotMask{}
	}
	if r.first, r.loose, r.tap = false, false, 0; s.sacFirstOK(r) {
		s.sacTry(k, p) // how it is paid for under this answer
	}
	r.mode, r.opts = sacArmed, slotMask{}
	return false
}

// sacVictims is the permanents that can be the next sacrifice with the play still completed. Of tokens that are alike the first
// stands for all.
func (s *State) sacVictims(k *prep, p uint8) (opts slotMask) {
	r := s.sacRec()
	var all, seen slotMask
	var cs [MaxPerm]Slot
	srcs := s.feeSacs(k, p)
	if r.solo {
		srcs = slotMask{}.with(s.objs[Obj(r.act.Source())].slot)
	}
	for m := srcs; m.any(); m = m.rest() {
		for _, c := range cs[:s.tapXCands(k, p, m.first(), &cs)] {
			all.set(c)
		}
	}
	var order [MaxPerm]Slot
next:
	for _, c := range order[:s.battlefieldOrder(p, all, order[:], 0)] {
		for _, o := range r.picks[:r.n] {
			if s.perms[c].obj == o {
				continue next
			}
		}
		for m := seen; m.any(); m = m.rest() {
			if s.sameToken(c, m.first()) {
				continue next
			}
		}
		seen.set(c)
		r.picks[r.n] = s.perms[c].obj
		r.n++
		if s.sacTry(k, p) {
			opts.set(c)
		}
		r.n--
		if r.offer && opts.any() {
			break
		}
	}
	return opts
}

// sameToken: the tokens at x and y are alike in all that a player could choose between them for. It is read in a main phase with
// nothing on the stack, where neither is a target or in combat.
func (s *State) sameToken(x, y Slot) bool {
	if s.sp != 0 || s.step != kop.StepMain1 && s.step != kop.StepMain2 {
		return false
	}
	px, py := s.perms[x], s.perms[y]
	if s.objs[px.obj].of&ofToken == 0 || s.objs[py.obj].of&ofToken == 0 || s.cardAt(x) != s.cardAt(y) {
		return false
	}
	for m := s.occ; m.any(); m = m.rest() {
		if h := s.perms[m.first()].attached; h == x || h == y {
			return false
		}
	}
	px.obj, py.obj, px.ts, py.ts = 0, 0, 0, 0
	return px == py
}

// sacTry reports whether the play is completed on a copy under the answers so far: as the searches pay for it, or with the one
// sacrifice last (sacTryFirst).
func (s *State) sacTry(k *prep, p uint8) bool {
	r := s.sacRec()
	if r.solo {
		return true
	}
	r.first, r.loose, r.tap = false, false, 0
	if !s.sacFirstOK(r) {
		return s.sacTryLines(k, p, r)
	}
	if r.offer && !s.sacFirstBest(k, r) { // (the searches have been through it, but not where the sacrifice brings more mana)
		return s.sacTryFirst(k, p, r) || s.sacLeavesMana(k, p) && s.sacTryLines(k, p, r)
	}
	if !s.sacFirstBest(k, r) {
		return s.sacTryLines(k, p, r) || s.sacTryFirst(k, p, r)
	}
	return s.sacTryFirst(k, p, r) || !s.sacFirstSearched(k, p, r) && s.sacTryLines(k, p, r)
}

func (s *State) sacTryLines(k *prep, p uint8, r *sacAskRec) bool {
	ctl := s.ctl
	r.mode, s.ctl = sacArmed, ctlPriority
	w := trialStates.Get().(*State)
	defer func() {
		r.mode, s.ctl = sacOff, ctl
		trialStates.Put(w)
	}()
	n := 4
	if r.first && r.act.Kind() != AkActivate && k.t.Cards[s.castFaceCard(k, r.act)].Cost.Hyb[1] != 0 {
		n = 5 // and the hybrid pips in two colours
	}
	more := 0
	if s.planFees() && !DebugSacCostTwoTries && s.sacInCost(k, r.act) {
		more = 2 * sacCostTries // and each of the next candidates for the cost's own sacrifice (mana_saccostfirst.go)
	}
	for i := range n + more { // a split of the convoking creatures that pays first (kw_convokefit.go), then all of them
		picks := picksFit
		if i >= 2 {
			picks = 255
		} else if k.gen == nil || !k.gen.anyConvoke {
			continue
		}
		last := i % 2
		if i >= n {
			picks, last = 1+(i-n)/2, (i-n)%2
		} else if i == 4 {
			last = linesMixed
		}
		ok, asked, crashed := s.tryLine(w, r.act, p, picks, last)
		if ok && w.sacRec().done >= r.n {
			return true
		}
		if crashed {
			w = new(State) // left half way through a step
		}
		if !asked {
			break
		}
	}
	return false
}

// sacAskOptions poses the question.
func (s *State) sacAskOptions(d *Decision) {
	d.Kind, d.Sub, d.Player = DkChoose, ChCostSacrifice, s.prio
	for m := s.sacRec().opts; m.any(); m = m.rest() {
		d.add(MakeAction(AkChoose, TCode(s.perms[m.first()].obj), 0, 0))
	}
}

// applySacAsk takes an answer; the play is made with the last one.
func (s *State) applySacAsk(k *prep, a Action) {
	r := s.sacRec()
	r.picks[r.n] = Obj(a.Source())
	r.n++
	r.opts = slotMask{}
	s.ctl = ctlPriority
	if s.sacAskNext(k, s.prio) {
		return
	}
	s.applyPriorityPaying(k, r.act)
}

// sacAskHash mixes the record into a position's hash.
func (s *State) sacAskHash(h uint64) uint64 {
	r := s.sacRec()
	if r == nil {
		return h
	}
	for _, g := range r.held[:r.nheld] {
		h = hmix(h, uint64(g.host)|uint64(g.key)<<16|uint64(g.st)<<32|uint64(g.ctrl)<<40)
	}
	if s.ctl != ctlSacAsk && r.mode == sacOff {
		return h
	}
	h = hmix(h, uint64(r.act)) // code-ok: hashes the parked play whole
	h = hmix(h, uint64(r.n)|uint64(r.max)<<8|uint64(r.done)<<16|uint64(r.mode)<<24|uint64(r.tap)<<32)
	if r.first {
		h = hmix(h, 1)
	}
	if r.loose {
		h = hmix(h, 2)
	}
	for _, o := range r.picks[:r.n] {
		h = hmix(h, uint64(o))
	}
	return h
}
