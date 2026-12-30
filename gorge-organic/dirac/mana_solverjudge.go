package dirac

import (
	"fmt"
	"maps"
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/paysolve"
)

// PlayVerdict is the solver's answer for one play.
type PlayVerdict struct {
	Payable  bool
	Out      bool   // the walk's budget ran out first
	SolveOut bool   // the solver's own search did
	Bad      string // a cost the model does not hold was met
	Leaves   int    // announcements whose cost was read
	Path     []Action
	At       PayAt
}

// PayJudge walks rich twins. It is a probe's tool: slow, one goroutine.
type PayJudge struct {
	pool []*State
	hit  bool
	at   PayAt
	seen []PayAt // the unpayable costs met for this play
}

func (j *PayJudge) st(depth int) *State {
	for len(j.pool) <= depth {
		j.pool = append(j.pool, new(State))
	}
	return j.pool[depth]
}

// hook runs the twin's payment and reads what it did.
func (j *PayJudge) hook(from, twin *State, p uint8) func(w *State) bool {
	return func(w *State) bool {
		if e := &w.bld().e; w != twin || e.kind == seTrigger || SeatIx(e.ctrl) != p {
			return false
		}
		save := DebugPayHook
		DebugPayHook = nil
		defer func() { DebugPayHook = save }()
		j.hit = true
		j.at = w.PayAtNow()
		u := w.Undos()
		w.finishBuild(w.k())
		if w.Undos() != u {
			j.hit = false // undone even so: no payment of mana is the reason
		}
		if w.ctl == ctlBuild {
			j.at.Bad = "payment not finished in one step"
		}
		j.at.payAtDone(from, w, p)
		return true
	}
}

// step runs twin w to its next decision and reports whether it reached its payment.
func (j *PayJudge) step(from, w *State, p uint8, d *Decision) (paid, ok bool) {
	defer func() {
		if x := recover(); x != nil {
			paid, ok = false, false
			j.pool = nil
		}
		DebugPayHook = nil
	}()
	j.hit = false
	DebugPayHook = j.hook(from, w, p)
	w.StepOne(d)
	return j.hit, true
}

// Menu fills d with the plays the rules allow player p, were mana no matter.
func (j *PayJudge) Menu(s *State, p uint8, d *Decision) bool {
	w := j.st(0)
	s.RichTwin(w, p)
	_, ok := j.step(s, w, p, d)
	return ok && d.Kind == DkPriority && d.Player == p
}

// Play answers whether some announcement of play a can be paid for.
func (j *PayJudge) Play(s *State, p uint8, a Action, budget int) (v PlayVerdict) {
	k := s.k()
	j.seen = j.seen[:0]
	switch a.Kind() {
	case AkTurnFaceUp: // a special action: no build to announce
		sl := s.objs[Obj(a.Source())].slot
		c, _, _, ok := s.turnUpCost(s.payTable(k, s.paysLifeForBlack(k, p)), sl, a.Mode())
		if s.payTableDone(k); ok {
			sp := turnUpSpecial(a.Mode(), k.t.Cards[s.cardAt(sl)].MorphFamily)
			at := PayAt{desc: payDesc{class: pdSpecial, src: NoSlot, sp: sp, tgt: sl}, restr: s.restrPoolSpecialX(k, p, sp, sl, c.X > 0)}
			switch {
			case c.Snow == 0 && c.Phyrexian():
				for i := range c.TbN() {
					at.Cost.Phyrexian = append(at.Cost.Phyrexian, 1<<c.TbCol(i))
				}
			case c.Snow > 0 || c.Tb != 0:
				at.Bad = "turn-up cost"
			default:
				for _, h := range c.Hyb {
					if h != 0 {
						at.Cost.Hybrid = append(at.Cost.Hybrid, paysolve.Mask(h)&paysolve.AnyType)
					}
				}
			}
			at.Cost.Generic, at.Cost.Pips = c.Generic, c.Pips
			v.Leaves, v.At = 1, at
			v.Payable, v.Out = paysolve.PaysWithin(s.PayProblem(p, &at), solverSteps)
			v.Bad = at.Bad
			return v
		}
		v.Bad = "no turn-up cost"
		return v
	case AkActivate:
		if ob := &s.objs[Obj(a.Source())]; ob.zone == kop.ZoneBattlefield {
			if cd := &k.t.Cards[s.cardAt(ob.slot)]; int(a.Mode()) < len(cd.Abilities) && cd.Abilities[a.Mode()].Kind == kop.AbMana {
				// a mana ability taken as a play of its own (Arena of Glory, Rosheen): no build either
				at := PayAt{desc: payDesc{class: pdAct, card: s.cardAt(ob.slot), src: ob.slot}, Owed: map[Obj]paysolve.Owed{Obj(a.Source()): {Tap: true}}}
				m := &cd.Abilities[a.Mode()].Cost.Mana
				at.Cost.Generic, at.Cost.Pips = m.Generic, m.Pips
				v.Leaves, v.At = 1, at
				v.Payable, v.Out = paysolve.PaysWithin(s.PayProblem(p, &at), solverSteps)
				return v
			}
		}
	}
	w := j.st(1)
	s.RichTwin(w, p)
	var d Decision
	if _, ok := j.step(s, w, p, &d); !ok {
		v.Bad = "panic"
		return v
	}
	j.walk(s, w, p, a, 2, &budget, &v, nil)
	return v
}

func (j *PayJudge) walk(s, from *State, p uint8, a Action, depth int, budget *int, v *PlayVerdict, path []Action) {
	if *budget <= 0 {
		v.Out = true
		return
	}
	*budget--
	w := j.st(depth)
	w.CopyFrom(from)
	var d Decision
	ok := func() (ok bool) {
		defer func() {
			if x := recover(); x != nil {
				j.pool = nil
			}
			DebugPayHook = nil
		}()
		j.hit = false
		DebugPayHook = j.hook(s, w, p)
		w.Apply(a)
		if !j.hit {
			w.StepOne(&d)
		}
		return true
	}()
	path = append(path, a)
	if !ok {
		v.Bad = "panic"
		v.Out = true
		*budget = 0
		return
	}
	if j.hit {
		at := j.at
		v.Leaves++
		in := s.PayProblem(p, &at)
		if at.Bad != "" {
			v.Bad = at.Bad
		}
		_, ok, out := paysolve.SolveWithin(in, 200000)
		if out {
			v.Out, v.SolveOut, v.At = true, true, at
			return
		}
		if ok {
			v.Payable = true
			v.Path = append([]Action(nil), path...)
			v.At = at
			return
		}
		if v.Leaves == 1 {
			v.At = at
		}
		for i := range j.seen {
			if samePay(&j.seen[i], &at) {
				return
			}
		}
		j.seen = append(j.seen, at)
		return
	}
	if w.ctl != ctlBuild || d.Player != p || d.Kind == DkNone || d.Kind == DkPriority {
		return // reversed, or no build: nothing is paid this way
	}
	skip := d.Kind == DkChoose && (d.Sub == ChGenConvoke || d.Sub == ChGenDelve)
	// a price that depends on the target (Luminous Rebuke) needs every target tried
	priced := d.Kind == DkTarget && w.bld().e.kind == seSpell && s.spellTgtDep(s.k(), p, w.bld().e.card, w.bld().e.obj)
	same := 0
	for _, b := range d.Options[:d.N] {
		if d.Kind == DkChoose && d.Sub == ChMultikick && b.Kind() == AkChoose && b.Mode() == 0 && a.Kind() == AkCast && a.Mode()&1 != 0 {
			continue // cast "with replicate" and then none of it: the plain cast, a play of its own
		}
		if skip && b.Kind() != AkDone {
			continue // the solver decides those (Use, Cost.Free)
		}
		n, ns := v.Leaves, len(j.seen)
		j.walk(s, w, p, b, depth+1, budget, v, path)
		if v.Payable || v.Out {
			return
		}
		if d.Kind == DkChoose && d.Sub == ChX && v.Leaves > n {
			return // a larger X costs more
		}
		if v.Leaves > n && len(j.seen) == ns && !priced {
			if same++; same == 2 {
				return // the answers here (targets, graveyard cards) do not change what is paid
			}
		}
	}
}

// samePay: the two costs ask the same of the board.
func samePay(a, b *PayAt) bool {
	x, y := a.Cost, b.Cost
	if x.Pips != y.Pips || x.Generic != y.Generic || x.X != y.X || x.Life != y.Life || x.Energy != y.Energy || x.Free != y.Free || x.Ridden != y.Ridden ||
		!slices.Equal(x.Hybrid, y.Hybrid) || !slices.Equal(x.Phyrexian, y.Phyrexian) || a.Taps != b.Taps || a.stays != b.stays || a.lean != b.lean || a.restr != b.restr || len(a.Owed) != len(b.Owed) {
		return false
	}
	for o, w := range a.Owed {
		if b.Owed[o] != w {
			return false
		}
	}
	return true
}

// ChoiceVerdict is one answer inside a play on which the engine and the solver differ.
type ChoiceVerdict struct {
	Kind DecisionKind
	Sub  ChoiceKind
	Opt  Action
	Pay  bool // the solver finds a payment after it
	In   bool // the engine offers it
	Path []Action
	At   PayAt
}

// TargetLives reports whether the play can still be paid with the target that c names left on the battlefield.
func (j *PayJudge) TargetLives(s *State, p uint8, c ChoiceVerdict) bool {
	at := c.At
	at.Owed = maps.Clone(at.Owed)
	if at.Owed == nil {
		at.Owed = map[Obj]paysolve.Owed{}
	}
	o := Obj(c.Opt.Target())
	w := at.Owed[o]
	w.Gone = true
	at.Owed[o] = w
	_, ok, _ := paysolve.SolveWithin(s.PayProblem(p, &at), 200000)
	return ok
}

// Choices follows play a in the engine itself, one random answer at a time,
// and compares each question's answers with those the solver can still pay
// after. end says how the walk ended.
func (j *PayJudge) Choices(s *State, p uint8, a Action, budget int, pick func(n int) int) (diff []ChoiceVerdict, asked int, end string) {
	r, tw := new(State), new(State)
	r.CopyFrom(s)
	s.RichTwin(tw, p)
	var d, td Decision
	if _, ok := j.step(s, tw, p, &td); !ok {
		return nil, 0, "panic"
	}
	path := []Action{a}
	r.Apply(a)
	if ok := j.apply(s, tw, p, a, &td); !ok {
		return nil, 0, "panic"
	}
	for depth := 0; depth < 40; depth++ {
		if r.ctl != ctlBuild {
			return diff, asked, "done"
		}
		u := r.Undos()
		r.StepOne(&d)
		if r.Undos() != u {
			return diff, asked, "taken back"
		}
		if r.ctl != ctlBuild || r.bld().e.kind == seTrigger || d.Player != p || d.Kind == DkNone || d.Kind == DkPriority {
			return diff, asked, "done"
		}
		if d.Kind == DkChoose && (d.Sub == ChGenConvoke || d.Sub == ChGenDelve) {
			return diff, asked, "stopped at convoke or delve"
		}
		if j.hit {
			return diff, asked, "a question the twin does not ask (colour or order of payment)"
		}
		if (td.Kind != d.Kind || td.Sub != d.Sub) && td.N > 1 {
			// the twin may go on asking (a further mode) where the engine has
			// stopped: right only when "done" is the one answer that can be paid
			for _, o := range td.Options[:td.N] {
				if o.Kind() == AkDone {
					for _, x := range td.Options[:td.N] {
						var v PlayVerdict
						b := budget
						j.seen = j.seen[:0]
						if x != o {
							j.walk(s, tw, p, x, 2, &b, &v, nil)
						}
						if v.Payable && v.Bad == "" {
							diff = append(diff, ChoiceVerdict{Kind: td.Kind, Sub: td.Sub, Opt: x, Pay: true, Path: append([]Action(nil), path...), At: v.At})
						}
					}
					if ok := j.apply(s, tw, p, o, &td); !ok {
						return diff, asked, "panic"
					}
					break
				}
			}
		}
		if td.Kind != d.Kind || td.Sub != d.Sub || td.Player != d.Player {
			return diff, asked, fmt.Sprintf("different question: %d.%d, twin %d.%d", d.Kind, d.Sub, td.Kind, td.Sub)
		}
		asked++
		var good []Action
		over := false // an X already too large
		for _, o := range td.Options[:td.N] {
			in := false
			for _, x := range d.Options[:d.N] {
				in = in || x == o || s.likeAnswer(x, o)
			}
			var v PlayVerdict
			if !over {
				b := budget
				j.seen = j.seen[:0]
				hold := j.hit
				j.walk(s, tw, p, o, 2, &b, &v, nil)
				j.hit = hold
				if v.Out || v.Bad != "" {
					continue
				}
				over = td.Kind == DkChoose && td.Sub == ChX && !v.Payable && v.Leaves > 0
			}
			if v.Payable != in {
				diff = append(diff, ChoiceVerdict{Kind: d.Kind, Sub: d.Sub, Opt: o, Pay: v.Payable, In: in, Path: append([]Action(nil), path...), At: v.At})
			}
			if v.Payable && in {
				good = append(good, o)
			}
		}
		if len(good) == 0 {
			return diff, asked, "no common answer"
		}
		o := good[pick(len(good))]
		path = append(path, o)
		r.Apply(o)
		if ok := j.apply(s, tw, p, o, &td); !ok {
			return diff, asked, "panic"
		}
	}
	return diff, asked, "too long"
}

// likeAnswer: the two answers name like permanents, as good as each other
// (three Eldrazi Spawns, of which the engine has tapped the first two).
func (s *State) likeAnswer(a, b Action) bool {
	if a.Kind() != b.Kind() || a.Mode() != b.Mode() {
		return false
	}
	like := func(x, y TCode) bool {
		if x == y {
			return true
		}
		if !IsObjTarget(x) || !IsObjTarget(y) || int(x) >= int(s.nobj) || int(y) >= int(s.nobj) {
			return false
		}
		p, q := &s.objs[Obj(x)], &s.objs[Obj(y)]
		if p.zone != q.zone || p.card != q.card || p.owner() != q.owner() {
			return false
		}
		if p.zone != kop.ZoneBattlefield {
			return true
		}
		c, d := s.perms[p.slot], s.perms[q.slot]
		d.obj, d.ts = c.obj, c.ts
		if a.Kind() == AkChoose {
			// sacrificed or tapped for the cost: what the turn has done to each
			// (summoning sick, attacked, ability used) is no difference in the cost
			d.flags, d.actUsed, d.atk, d.atkPl, d.atkVer = c.flags, c.actUsed, c.atk, c.atkPl, c.atkVer
			d.blocking, d.bord, d.nblock, d.damage, d.attached = c.blocking, c.bord, c.nblock, c.damage, c.attached
		}
		return c == d
	}
	return like(a.Source(), b.Source()) && like(a.Target(), b.Target())
}

// apply answers o on the twin and steps it to its next question or its payment (j.hit).
func (j *PayJudge) apply(s, tw *State, p uint8, o Action, d *Decision) (ok bool) {
	defer func() {
		if x := recover(); x != nil {
			ok = false
		}
		DebugPayHook = nil
	}()
	j.hit = false
	DebugPayHook = j.hook(s, tw, p)
	tw.Apply(o)
	if !j.hit {
		tw.StepOne(d)
	}
	return true
}
