package dirac

import (
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/paysolve"
)

// Which payment. The player activates the mana abilities they like (CR 601.2g,
// 602.2b, 605.3a), so where the payments leave different things behind the
// choice is theirs: a Treasure or two energy, one creature or another for
// Phyrexian Tower, a life for a painland or an Eldrazi Spawn.
//
// The solver names the payments that differ in what is given up for good
// (paysolve.Ways: permanents gone or kept from untapping, energy, life) and
// none that gives up more than another for nothing. If there are several, the
// player is asked before any mana is made, one permanent at a time:
//   - which goes next (ChCostSacrifice);
//   - then, of payments that give up the same permanents, which is next used at
//     a cost: energy, life, or its own untapping (ChCostTap).
//
// AkDone, offered where a payment needs no more, says that. What all payments
// left have in common is not asked. The lands and creatures that are only
// tapped the solver picks, by the rule of Config.KeepHand, as before it.

// payAskMax is the most permanents of one payment that are asked for; the cheapest payment that fits has the rest.
const payAskMax = 12

// payAskRec is the answers so far. It is empty but between a question and the payment.
type payAskRec struct {
	picks [payAskMax]Obj
	n     uint8 // the answers in picks
	gone  uint8 // those that go, once the player is done with them (stage 1)
	stage uint8 // 0: what goes is asked; 1: what is used at a cost; 2: nothing more
}

var coldPayAsk = newCold[payAskRec]("payAsk", func(g *genPrep) int {
	if g.uses.has(usePayAsk) {
		return 1
	}
	return 0
})

// usePayAsk is tablePayAsk's bit. prepareGen sets it and it registers no
// detector: a table needs no genPrep for this alone.
var usePayAsk = newGenUse(func(*kop.Table) bool { return false })

// tablePayAsk: some card's mana ability gives up more than a tap.
func tablePayAsk(t *kop.Table) bool {
	for i := range t.Cards {
		cd := &t.Cards[i]
		for j := range cd.Abilities {
			a := &cd.Abilities[j]
			if a.Kind == kop.AbReplacement && a.Repl.Kind == kop.ReplDoesntUntap {
				return true
			}
			if a.Kind != kop.AbMana {
				continue
			}
			_, pain := manaPain(a)
			if pain || a.Cost.Flags&(kop.CostSacSelf|kop.CostSac|kop.CostPayEnergy|kop.CostPayLife) != 0 || a.Cost.Exert {
				return true
			}
		}
	}
	return false
}

// DebugNoPayAsk takes the cheapest payment unasked (mutation tests).
var DebugNoPayAsk bool

// payChoose is the payment for y, or the next question about it (asked). ok is false when there is none.
func (s *State) payChoose(k *prep, p uint8, y *payment, d *Decision) (plan paysolve.Plan, asked, ok bool) {
	var r *payAskRec
	if c := coldPayAsk.of(s); len(c) != 0 {
		r = &c[0]
	}
	if r != nil && !DebugNoPayAsk && y.givesUp() {
		if ways, out := paysolve.Ways(&y.in, solverSteps, y.keep.tie); out {
			tallyPay(PtLimit)
		} else {
			if len(ways) > 1 && s.payAsk(p, y, r, &ways, d) {
				return paysolve.Plan{}, true, true
			}
			gone, used := r.picks[:r.gone], r.picks[r.gone:r.n]
			if r.stage == 0 {
				gone, used = r.picks[:r.n], nil
			}
			defer func() { *r = payAskRec{} }()
			if len(ways) == 0 {
				return paysolve.Plan{}, false, false
			}
			plan = ways[0].Plan
			s.payGive(y, &plan, gone, used)
			return plan, false, true
		}
	}
	if r != nil {
		*r = payAskRec{}
	}
	plan, _, ok, _ = paysolve.Best(&y.in, solverSteps, y.keep.tie)
	return plan, false, ok
}

// givesUp: some use gives up more than a tap.
func (y *payment) givesUp() bool {
	for i := range y.in.Perms {
		for j := range y.in.Perms[i].Uses {
			if y.in.Perms[i].Uses[j].Costly() {
				return true
			}
		}
	}
	return false
}

// payAsk narrows ways to those the answers allow and poses the next question; false: there is none, and the first of ways it is.
func (s *State) payAsk(p uint8, y *payment, r *payAskRec, ways *[]paysolve.Way, d *Decision) bool {
	// how many like i way w takes of the kind stage asks about, and how many the player named
	takes := func(w *paysolve.Way, stage uint8, i int) int {
		if stage == 0 {
			return w.Gone(i)
		}
		return w.Costly(&y.in, i)
	}
	at := func(o Obj) int {
		return slices.IndexFunc(y.slots, func(sl Slot) bool { return s.perms[sl].obj == o })
	}
	picks := func(stage uint8) []Obj {
		if stage > 0 {
			return r.picks[r.gone:r.n]
		} else if r.stage > 0 {
			return r.picks[:r.gone]
		}
		return r.picks[:r.n]
	}
	named := func(w *paysolve.Way, stage uint8, i int) (n int) {
		for _, o := range picks(stage) {
			if j := at(o); j >= 0 && w.Like(i, j) {
				n++
			}
		}
		return n
	}
	fits := func(w *paysolve.Way) bool {
		for stage := uint8(0); stage <= min(r.stage, 1); stage++ {
			for i := range y.slots {
				if n, m := named(w, stage, i), takes(w, stage, i); n > m || n < m && stage < r.stage {
					return false
				}
			}
		}
		return true
	}
	for {
		*ways = slices.DeleteFunc(*ways, func(w paysolve.Way) bool { return !fits(&w) })
		if len(*ways) < 2 || r.stage > 1 || int(r.n) == payAskMax {
			return false
		}
		d.N = 0
		done, all := false, NoObj
		for wi := range *ways {
			w := &(*ways)[wi]
			more := false
			for i, sl := range y.slots {
				o := s.perms[sl].obj
				if takes(w, r.stage, i) <= named(w, r.stage, i) || slices.Contains(r.picks[:r.n], o) {
					continue
				}
				more = true
				if slices.ContainsFunc(d.Options[:d.N], func(a Action) bool { return w.Like(i, at(Obj(a.Source()))) }) {
					continue
				}
				for j, x := range y.slots { // the one that goes (payGive)
					if q := s.perms[x].obj; r.stage == 0 && w.Like(i, j) && !slices.Contains(picks(0), q) && s.payWorse(x, s.objs[o].slot) {
						o = q
					}
				}
				d.add(MakeAction(AkChoose, TCode(o), 0, 0))
				if all == NoObj && !slices.ContainsFunc(*ways, func(v paysolve.Way) bool { return takes(&v, r.stage, i) <= named(&v, r.stage, i) }) {
					all = o
				}
			}
			done = done || !more
		}
		switch {
		case all != NoObj: // every payment left takes it
			r.picks[r.n] = all
			r.n++
		case d.N == 0:
			s.payAskDone(r)
		default:
			if done {
				d.add(MakeAction(AkDone, 0, 0, 0))
			}
			d.Kind, d.Sub, d.Player = DkChoose, ChCostSacrifice, p
			if r.stage > 0 {
				d.Sub = ChCostTap
			}
			return true
		}
	}
}

func (s *State) payAskDone(r *payAskRec) {
	if r.stage == 0 {
		r.gone = r.n
	}
	r.stage++
}

// payAnswer takes the answer.
func (s *State) payAnswer(a Action) {
	r := &coldPayAsk.of(s)[0]
	if a.Kind() == AkDone {
		s.payAskDone(r)
		return
	}
	r.picks[r.n] = Obj(a.Source())
	r.n++
}

// payApart gives the permanents of y that may go, or may not untap, different numbers unless they are alike in all a player could choose between them for.
// gives: a creature may go for another permanent's ability.
func (s *State) payApart(y *payment, gives bool) {
	may := func(i int) bool {
		pm := &y.in.Perms[i]
		return gives && pm.Class != 0 || slices.ContainsFunc(pm.Uses, func(u paysolve.Use) bool { return u.Gone || u.Stays })
	}
next:
	for i := range y.slots {
		if !may(i) {
			continue
		}
		for j := range i {
			if may(j) && s.payAlike(y.slots[i], y.slots[j]) {
				y.in.Perms[i].Apart = y.in.Perms[j].Apart
				continue next
			}
		}
		y.in.Perms[i].Apart = 1<<31 | uint32(i)
	}
}

// payAlike: nothing that happens later tells the permanents at x and y apart, or only that one of them is tapped or came this turn:
// then that one goes (payWorse), which is never the worse choice.
func (s *State) payAlike(x, y Slot) bool {
	px, py := s.perms[x], s.perms[y]
	ox, oy := &s.objs[px.obj], &s.objs[py.obj]
	if s.cardAt(x) != s.cardAt(y) || ox.card != oy.card || ox.of&ofToken != oy.of&ofToken || ox.acts != oy.acts || ox.chosen != oy.chosen {
		return false
	}
	if s.payNoted(x) || s.payNoted(y) || !s.coldSameSlot(x, y) {
		return false
	}
	for m := s.occ; m.any(); m = m.rest() {
		q := &s.perms[m.first()]
		if q.attached == x || q.attached == y || q.flags&pfBlocking != 0 && (q.blocking == x || q.blocking == y) {
			return false
		}
	}
	for i := range int(s.sp) {
		e := &s.stack[i]
		for _, t := range e.tgt[:e.nt] {
			if t == TCode(px.obj) || t == TCode(py.obj) {
				return false
			}
		}
	}
	for _, q := range []*perm{&px, &py} {
		if q.flags&pfAttacking == 0 { // (marks of an earlier combat)
			q.atk, q.nblock = 0, 0
			q.flags &^= pfTapped | pfSick
		}
		if q.flags&pfBlocking == 0 {
			q.blocking = NoSlot
		}
		q.obj, q.ts, q.bord = 0, 0, 0
	}
	return px == py
}

// payNoted: a record outside perm names the permanent at x, so it may be told from a like one (the end step's sacrifice of
// one of two like tokens, a card one of them exiled until it leaves).
func (s *State) payNoted(x Slot) bool {
	pm, g := &s.perms[x], &s.g
	o := pm.obj
	if pm.damage == 255 || pm.ck[ctrSlots-1] != 0 || s.fxM.has(x) || s.netLocked(o) {
		return true
	}
	return slices.ContainsFunc(s.dly[:s.ndly], func(d delayed) bool { return d.obj == o || d.creator == o }) ||
		slices.ContainsFunc(s.ptx[:s.nptx], func(r ptRepX) bool { return r.sl == x }) ||
		slices.ContainsFunc(s.kwx[:s.nkwx], func(r kwRepX) bool { return r.sl == x }) ||
		slices.Contains(g.pgT[:], o+1) || slices.Contains(g.pgH[:], o+1) || slices.Contains(g.qgH[:], o+1) ||
		slices.ContainsFunc(s.cold.objSets[:s.osLen()], func(r osRec) bool { return r.o == o || r.src == o }) ||
		s.hasLink(o)
}

// hasLink: the permanent o holds a card in exile until it leaves.
func (s *State) hasLink(o Obj) bool {
	for i := range int(s.g.nlinks) {
		if s.g.links[i].src == o {
			return true
		}
	}
	return false
}

// payWorse: of two alike permanents the one at x is worth less to its player, as it is tapped or came this turn.
func (s *State) payWorse(x, y Slot) bool {
	rank := func(sl Slot) int {
		f := s.perms[sl].flags
		return int(f&pfTapped)*2 + int(f&pfSick)/2 // seat-ok: two flags
	}
	return rank(x) > rank(y)
}

// payGive has plan give up, of alike permanents, those the player named and then the worse ones (gone), and use at a price those
// they named for that (used).
func (s *State) payGive(y *payment, plan *paysolve.Plan, gone, used []Obj) {
	c, in := plan.Perms, y.in.Perms
	named := func(l []Obj, i int) bool { return slices.Contains(l, s.perms[y.slots[i]].obj) }
	for i := range c {
		if !c[i].Gone(&in[i]) {
			continue
		}
		best := i
		for j := range c {
			if a, b := named(gone, j), named(gone, best); !c[j].Gone(&in[j]) && (a && !b || a == b && s.payWorse(y.slots[j], y.slots[best])) && paysolve.Alike(&y.in, i, j) {
				best = j
			}
		}
		c[i], c[best] = c[best], c[i]
	}
	for i := range c {
		if c[i].Gone(&in[i]) || !c[i].Costly(&in[i]) || named(used, i) {
			continue
		}
		for j := range c {
			if named(used, j) && !c[j].Gone(&in[j]) && !c[j].Costly(&in[j]) && paysolve.Alike(&y.in, i, j) {
				c[i], c[j] = c[j], c[i]
				break
			}
		}
	}
}
