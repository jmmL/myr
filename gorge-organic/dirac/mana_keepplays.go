package dirac

import (
	"slices"
	"sync"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// The plays Config.KeepBest keeps mana for. Rather than a list of the ways to spend mana, they come from the engine's own menu: a copy
// of the game, at a quiet priority with mana of every kind floating, is asked what it offers the player, and each offer is begun on
// a further copy to read the cost the engine sets for it. So kicked, bestowed, overloaded and emerged casts, casts from the
// graveyard and exile, cycling and every activated ability count, at their reduced or raised costs.
//
// The menu leaves out what has no target yet (a counterspell, a trick with no creature out). The cards of the hand, the flashback cards and
// the plain abilities are therefore counted whether or not they are on it. The parts of a cost that the engine asks for only after the
// play has begun (replicate, escalate, an either-or cost) are read from the card.

// keepOption is a play, with the ways to make it and the chance in quarters that the player wants it.
type keepOption struct {
	o    Obj
	ab   int // the ability's index, or -1 for a card's own play
	q    uint8
	ways []keepWay
}

type keepList struct {
	plays []keepOption
	lands []uint8 // the masks of the lands that could be played untapped
}

// add notes one way to make the play (o, ab). Its chance is that of the first way: a card that is an instant is asked for as one.
func (l *keepList) add(o Obj, ab int, q uint8, y *keepWay) {
	if y.total == 0 {
		return
	}
	i := slices.IndexFunc(l.plays, func(x keepOption) bool { return x.o == o && x.ab == ab })
	if i < 0 {
		l.plays = append(l.plays, keepOption{o: o, ab: ab, q: q, ways: []keepWay{*y}})
		return
	}
	x := &l.plays[i]
	if slices.ContainsFunc(x.ways, func(z keepWay) bool { return z.covers(y) }) {
		return
	}
	x.ways = append(slices.DeleteFunc(x.ways, func(z keepWay) bool { return y.covers(&z) }), *y)
}

// keepWorth is the value of a play that costs mv: a card's own is worth one more than an ability's.
func keepWorth(card bool, mv int) uint8 {
	w := 1 + min(max(mv, 0), 40)
	if card {
		w++
	}
	return uint8(w)
}

// keepPlays lists the plays that seat p could still make before its next untap step, exclude's cast being paid for now.
func (s *State) keepPlays(k *prep, p uint8, exclude Obj, l *keepList) {
	main := s.active == p && s.step <= kop.StepMain2
	s.keepPrinted(k, p, main, exclude, l)
	if main {
		s.keepTriggers(k, p, l)
	}
	s.keepMenu(k, p, main, exclude, l)
}

// keepPrinted lists the cards of the hand, the flashback cards and the plain abilities, whether or not they have a target now.
func (s *State) keepPrinted(k *prep, p uint8, main bool, exclude Obj, l *keepList) {
	pl := &s.pl[p]
	card := func(o Obj, cost kop.ManaCost) {
		c := s.objs[o].card
		cd := &k.t.Cards[c]
		q := uint8(keepQSorcery)
		if cd.Types&kop.TInstant != 0 || cd.Keywords&kop.KwFlash != 0 {
			q = keepQInstant
		} else if !main {
			return
		}
		mv := cost.MV()
		if cd.HasAltAdd && !s.pickCostPayable(k, p, &cd.SpellCost, o) {
			return // keepMenu has its other cost
		}
		l.addCast(o, q, cd, s.featCost(k, SeatIx(p), c, o, cost), mv, true)
		if cd.Keywords&kop.KwKicker != 0 && !cd.HasMultikicker {
			l.addCast(o, q, cd, s.featCost(k, SeatIx(p), c, o, addCost(cost, cd.Kicker)), mv+cd.Kicker.MV(), true)
		}
	}
	for _, o := range pl.hand[:pl.handN] {
		if pc := &k.cards[s.objs[o].card]; o != exclude && !pc.land {
			card(o, pc.cost)
		}
	}
	for _, o := range pl.grave[:pl.graveN] {
		if cd := &k.t.Cards[s.objs[o].card]; o != exclude && cd.Keywords&kop.KwFlashback != 0 {
			card(o, cd.AltCost)
		}
	}
	s.eachKeepAbility(k, p, exclude, func(o Obj, ai int, c *kop.ManaCost) {
		y := keepWay{w: keepWorth(false, c.MV())}
		if y.setCost(c) {
			l.add(o, ai, keepQAbility, &y)
		}
	})
}

// keepPool is the mana of each kind that floats while the menu is read. The engine pays generic costs from {C} first.
const keepPool = 60

// keepStates are the copies the menu is read on.
var keepStates = sync.Pool{New: func() any { return new([2]State) }}

// DebugKeepMenu, when set, is called with what a failed look at the menu panicked with. The tests set it.
var DebugKeepMenu func(any)

// keepMenu adds what the engine offers p with mana to spare: in a main phase of this turn if one is left, and at the end of
// another player's turn.
func (s *State) keepMenu(k *prep, p uint8, main bool, exclude Obj, l *keepList) {
	ws := keepStates.Get().(*[2]State)
	defer func() {
		if e := recover(); e != nil { // the copies are left half way through a step, and the printed plays stand alone
			if DebugKeepMenu != nil {
				DebugKeepMenu(e)
			}
			return
		}
		keepStates.Put(ws)
	}()
	w, x := &ws[0], &ws[1]
	var d Decision
	for _, own := range [2]bool{false, true} {
		if own && !main {
			continue
		}
		s.keepQuiet(k, w, p, own, exclude)
		d.N = 0
		w.priorityOptions(k, &d)
		for _, a := range d.Options[:d.N] {
			w.keepOffer(k, x, a, own, l)
		}
	}
}

// keepQuiet makes w the game as s, with nothing on the stack or half done, exclude out of the hand, and p at priority with mana of
// every kind: in p's main phase (own), or at the end of the next player's turn.
func (s *State) keepQuiet(k *prep, w *State, p uint8, own bool, exclude Obj) {
	w.CopyFrom(s)
	w.keepM, w.offerM = 0, 0
	w.sp, w.npend, w.ndly = 0, 0, 0
	w.res = resCtx{}
	w.g.nask, w.g.winMode, w.g.availX = 0, winNone, 0
	w.g.scr = [scrWords]uint64{}
	w.heldN = 0
	if exclude != NoObj && w.objs[exclude].zone == kop.ZoneHand {
		w.detach(exclude)
		w.objs[exclude].zone = kop.ZoneNone
	}
	w.ctl, w.prio, w.passes = ctlPriority, p, 0
	if own {
		w.active, w.step = p, kop.StepMain2
	} else if w.active == p {
		w.active, w.step = s.aliveFrom(p).s[1], kop.StepEnd
	}
	for c := range w.pl[p].pool {
		w.pl[p].pool[c] = keepPool
	}
}

// keepOffer begins the offer a of w on x and notes its cost.
func (w *State) keepOffer(k *prep, x *State, a Action, own bool, l *keepList) {
	if a.Kind() == AkPass {
		return
	}
	p := w.prio
	o := Obj(a.Source())
	x.CopyFrom(w)
	x.Apply(a)
	ob := &w.objs[o]
	if a.Kind() == AkPlayLand {
		if sl := x.objs[o].slot; sl != NoSlot && x.perms[sl].flags&pfTapped == 0 {
			if m := x.srcMaskAt(x.manaPCAt(k, sl), sl); m != 0 {
				l.lands = append(l.lands, m)
			}
		}
		return
	}
	var cost kop.ManaCost
	if x.buildLive() {
		cost = x.buildCost(k)
	} else { // a special action, paid at once
		cost = paidFromPool(&x.pl[p].pool)
	}
	var y keepWay
	if a.Kind() == AkActivate {
		sl := ob.slot
		card, ab := ob.card, -1
		if sl != NoSlot {
			card, ab = w.cardAt(sl), int(a.Mode())
		}
		if cd := &k.t.Cards[card]; int(a.Mode()) < len(cd.Abilities) {
			ability := &cd.Abilities[a.Mode()]
			if ability.Kind == kop.AbMana {
				return
			}
			if sl != NoSlot && ability.Cost.Flags&kop.CostTap != 0 {
				if m := w.srcMaskAt(w.manaPCAt(k, sl), sl); m != 0 {
					y.pip(m, 1) // its source can't make mana as well
				}
			}
		}
		y.w = keepWorth(false, cost.MV())
		if (cost.MV() > 0 || cost.X > 0) && y.setCost(&cost) {
			l.add(o, ab, keepQAbility, &y)
		}
		return
	}
	cd := &k.t.Cards[ob.card]
	q := uint8(keepQSorcery)
	if !own {
		q = keepQInstant
	}
	extra := cost.MV() - w.featCost(k, SeatIx(p), ob.card, o, cd.Cost).MV() // what this way costs beyond the plain cast
	l.addCast(o, q, cd, cost, cd.Cost.MV()+extra, !cd.HasAltAdd || w.pickCostPayable(k, p, &cd.SpellCost, o))
}

// addCast notes a cast of o (cd) at cost, worth mv mana, and the same cast with each addition that the engine asks for only once
// it has begun. plain is whether it can be cast without one.
func (l *keepList) addCast(o Obj, q uint8, cd *kop.CardDef, cost kop.ManaCost, mv int, plain bool) {
	cast := func(c kop.ManaCost, mv int) {
		y := keepWay{w: keepWorth(true, mv)}
		if y.setCost(&c) {
			l.add(o, -1, q, &y)
		}
	}
	if plain {
		cast(cost, mv)
	}
	for _, more := range [...]*kop.ManaCost{&cd.AltAddCost.Mana, &cd.Multikicker, &cd.Escalate} {
		if more.MV() != 0 {
			cast(addCost(cost, *more), mv+more.MV())
		}
	}
}

// keepTriggers lists what p's own triggered abilities may ask it to pay in the rest of its turn (Springheart Nantuko's landfall).
func (s *State) keepTriggers(k *prep, p uint8, l *keepList) {
	pl := &s.pl[p]
	land := s.freeLandable(k, p) && slices.ContainsFunc(pl.hand[:pl.handN], func(o Obj) bool { return k.cards[s.objs[o].card].land })
	note := func(o Obj, cd *kop.CardDef, zone kop.Zone) {
		for ai := range cd.Abilities {
			a := &cd.Abilities[ai]
			if a.Kind != kop.AbTriggered || a.Trig.Zone != zone && (zone != kop.ZoneBattlefield || a.Trig.Zone != kop.ZoneNone) {
				continue
			}
			switch a.Trig.Event {
			case kop.TrigAttacks, kop.TrigAttackersDeclared:
				if s.step >= kop.StepAttackers {
					continue
				}
			case kop.TrigPhase:
				if s.step >= a.Trig.Step {
					continue
				}
			case kop.TrigETB, kop.TrigLandPlayed:
				if !land || a.Trig.Flags&kop.TfSelf != 0 {
					continue
				}
			default:
				continue
			}
			for i := range a.Prog {
				in := &a.Prog[i]
				if !in.IsPayMana() || in.Obj != kop.RefController || in.A.K != kop.VConst {
					continue
				}
				c := manaOf(int(in.A.N), in.B.N)
				kop.PayManaHyb(in.F, &c)
				y := keepWay{w: keepWorth(false, c.MV())}
				if y.setCost(&c) {
					l.add(o, ai, keepQAbility, &y)
				}
			}
		}
	}
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		if s.perms[sl].ovr.flags&(ovLoseAll|ovLoseAllEOT) == 0 && !(k.gen != nil && s.genLost(k, sl)) {
			note(s.perms[sl].obj, &k.t.Cards[s.cardAt(sl)], kop.ZoneBattlefield)
		}
	}
	for _, o := range pl.grave[:pl.graveN] {
		note(o, &k.t.Cards[s.objs[o].card], kop.ZoneGraveyard)
	}
}

// keepWindowTap taps for a payment that an effect asks for (ward, "unless you pay") as for a cast, so that it too leaves the best
// plays open. The window itself takes the sources in the order they entered; it still pays what this leaves owing.
func (s *State) keepWindowTap(k *prep, p uint8, cost *kop.ManaCost) {
	if cost.Hyb[0] != 0 || cost.Tb != 0 || cost.Snow != 0 || cost.X != 0 || s.poolPays(p, cost) {
		return
	}
	var pk planner
	pk.try = true
	s.tapForPK(k, p, cost, 0, NoObj, false, false, &pk)
}
