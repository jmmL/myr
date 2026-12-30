package paysolve

import "fmt"

// The reference refSolver: the first, slow one, kept to check the real one
// against. It tries every way to spend every permanent and matches units of
// mana to the needs of the cost one by one.

type refUnit struct {
	mana Mask
	only Pays
	src  int8 // 1 + the permanent whose mana ability with a Fee made it; 0 = no fee
}

type refSolver struct {
	in      *Instance
	opts    [][]refOption
	sig     []string
	maxTail []int // most units the permanents from i on can give
	needN   int   // units the cost needs if every Phyrexian symbol takes mana
	exact   bool  // no pruning, no symmetry breaking (tests)

	units          []refUnit
	life, energy   int
	damage         int
	fees           []refNeed
	demand, supply [8][2]int
	pick           []int
	Nodes          int
	limit          int
	out            bool
	plan           Plan
	each           func(*Plan) // set: sees every plan, and the search goes on
}

type refOption struct {
	feeStays bool // a use with a fee leaves the permanent there
	c        Choice
	units    []refUnit
	life     int
	damage   int
	energy   int
	fee      []Mask
	leaves   bool     // it leaves the battlefield
	early    bool     // ... before the cost is paid
	victim   [][2]int // class bit, phase
	leave    [2]int   // class bit, phase; bit -1 = none
}

// refSolve is the reference: it tries every choice of every permanent.
func refSolve(in *Instance) (Plan, bool) {
	sv := newSolver(in, true)
	ok := sv.walk(0)
	return sv.plan, ok
}

// refBoard is a set of permanents prepared once, to be solved for many costs
// (every card in hand at one decision).
type refBoard struct {
	opts    [][]refOption
	sig     []string
	maxTail []int // most units the permanents from i on can give
}

// NewrefBoard prepares perms. Like permanents should be adjacent: the search
// then tries each split of them once.
func NewrefBoard(perms []Perm) *refBoard {
	b := &refBoard{
		opts:    make([][]refOption, len(perms)),
		sig:     make([]string, len(perms)),
		maxTail: make([]int, len(perms)+1),
	}
	for i := range perms {
		b.opts[i] = refOptions(&perms[i])
		b.sig[i] = fmt.Sprint(perms[i])
	}
	for i := len(perms) - 1; i >= 0; i-- {
		m := 0
		for _, o := range b.opts[i] {
			m = max(m, len(o.units))
		}
		b.maxTail[i] = b.maxTail[i+1] + m
	}
	return b
}

func newSolver(in *Instance, exact bool) *refSolver {
	return newSolverOn(NewrefBoard(in.Perms), in, exact)
}

func newSolverOn(b *refBoard, in *Instance, exact bool) *refSolver {
	sv := &refSolver{in: in, exact: exact, opts: b.opts, sig: b.sig, maxTail: b.maxTail}
	c := &in.Cost
	for _, n := range c.Pips {
		sv.needN += int(n)
	}
	sv.needN += int(c.Generic) + len(c.Hybrid) + len(c.Phyrexian)
	for _, r := range c.Roles {
		sv.demand[bitOf(r.Class)][r.Phase]++
	}
	sv.life, sv.energy = int(c.Life), int(c.Energy)
	for t, n := range in.Pool {
		for ; n > 0; n-- {
			sv.units = append(sv.units, refUnit{mana: 1 << t})
		}
	}
	for t, n := range in.Held {
		for ; n > 0; n-- {
			sv.units = append(sv.units, refUnit{mana: 1 << t, only: NotFee})
		}
	}
	sv.pick = make([]int, len(b.opts))
	return sv
}

// refOptions lists every legal way to spend one permanent, the ones that give
// most first.
func refOptions(p *Perm) []refOption {
	var taps, gones, frees []int
	for i, u := range p.Uses {
		switch {
		case u.Tap:
			taps = append(taps, i)
		case u.Gone:
			gones = append(gones, i)
		default:
			frees = append(frees, i)
		}
	}
	type leave struct {
		use int // a Gone-only use, or -1
		bit int // a class bit to leave for, or -1
		ph  Phase
	}
	leaves := []leave{{-1, -1, 0}}
	for _, g := range gones {
		leaves = append(leaves, leave{g, -1, p.Uses[g].Phase})
	}
	for b := 0; b < 8; b++ {
		if p.Class&(1<<b) != 0 {
			leaves = append(leaves, leave{-1, b, ManaStep}, leave{-1, b, CostStep})
		}
	}
	var out []refOption
	var free []uint8
	var rec func(k int, base refOption)
	add := func(o *refOption, i int) {
		u := &p.Uses[i]
		for n := uint8(0); n < u.N && u.Each == 0; n++ {
			o.units = append(o.units, refUnit{mana: u.Mana, only: u.Only})
		}
		for t := W; t <= C; t <<= 1 {
			for n := max(u.N, 1); n > 0 && u.Each&t != 0; n-- {
				o.units = append(o.units, refUnit{mana: t, only: u.Only})
			}
		}
		if len(u.Fee) > 0 {
			for j := range o.units {
				o.units[j].src = 1 // the walk names the permanent
			}
			o.fee = append(o.fee, u.Fee...)
			o.feeStays = o.feeStays || !u.Gone
		}
		o.leaves = o.leaves || u.Gone
		o.early = o.early || u.Gone && u.Phase == ManaStep
		o.life += int(u.Life)
		o.damage += int(u.Damage)
		o.energy += int(u.Energy)
		if u.Victim != 0 {
			o.victim = append(o.victim, [2]int{bitOf(u.Victim), int(u.Phase)})
		}
	}
	rec = func(k int, base refOption) {
		if k == len(frees) {
			if base.early && base.feeStays {
				return // (options leaves it out)
			}
			base.c.Free = append([]uint8(nil), free...)
			out = append(out, base)
			return
		}
		u := &p.Uses[frees[k]]
		for n := int(max(u.Repeat, 1)); n >= 0; n-- {
			o := base
			o.units = append([]refUnit(nil), base.units...)
			o.victim = append([][2]int(nil), base.victim...)
			o.fee = append([]Mask(nil), base.fee...)
			for j := 0; j < n; j++ {
				add(&o, frees[k])
			}
			free[frees[k]] = uint8(n)
			rec(k+1, o)
		}
		free[frees[k]] = 0
	}
	free = make([]uint8, len(p.Uses))
	for ti := len(taps); ti >= 0; ti-- { // ti == 0: no tap use
		for _, lv := range leaves {
			o := refOption{c: Choice{TapUse: -1, GoneUse: -1}, leave: [2]int{-1, 0}}
			if ti > 0 {
				t := taps[ti-1]
				tu := &p.Uses[t]
				if tu.Gone && (lv.use >= 0 || lv.bit >= 0) {
					continue // it cannot leave twice
				}
				if !tu.Gone && (lv.use >= 0 || lv.bit >= 0) && tu.Phase > lv.ph {
					continue // it would be gone before the tap
				}
				o.c.TapUse = int16(t)
				add(&o, t)
			}
			if lv.use >= 0 {
				o.c.GoneUse = int16(lv.use)
				add(&o, lv.use)
			}
			if lv.bit >= 0 {
				o.c.Leaves, o.c.At = 1<<lv.bit, lv.ph
				o.leave = [2]int{lv.bit, int(lv.ph)}
				o.leaves = true
				o.early = o.early || lv.ph == ManaStep
			}
			rec(0, o)
		}
	}
	return out
}

func (sv *refSolver) walk(i int) bool {
	sv.Nodes++
	if sv.limit > 0 && sv.Nodes > sv.limit {
		sv.out = true
		return false
	}
	if i == len(sv.opts) {
		return sv.leaf()
	}
	if !sv.exact && len(sv.units)+sv.maxTail[i] < sv.needN-len(sv.in.Cost.Phyrexian)-int(sv.in.Cost.Free) {
		return false
	}
	from := 0
	if !sv.exact && i > 0 && sv.sig[i] == sv.sig[i-1] && (sv.in.Owed == nil || sv.in.Owed[i] == sv.in.Owed[i-1]) {
		from = sv.pick[i-1] // like permanents: only non-decreasing choices
	}
	for k := from; k < len(sv.opts[i]); k++ {
		o := &sv.opts[i][k]
		if sv.in.Owed != nil {
			if w := sv.in.Owed[i]; w.Tap && (o.c.TapUse >= 0 || o.early) || w.Gone && o.leaves {
				continue // the cost itself needs it
			}
		}
		nu, nf := len(sv.units), len(sv.fees)
		sv.units = append(sv.units, o.units...)
		for j := nu; j < len(sv.units) && len(o.fee) > 0; j++ {
			if sv.units[j].src != 0 {
				sv.units[j].src = int8(i + 1)
			}
		}
		for _, m := range o.fee {
			sv.fees = append(sv.fees, refNeed{mask: m, kind: PayFee, src: int8(i + 1)})
		}
		sv.damage += o.damage
		sv.life += o.life
		sv.energy += o.energy
		for _, v := range o.victim {
			sv.demand[v[0]][v[1]]++
		}
		if o.leave[0] >= 0 {
			sv.supply[o.leave[0]][o.leave[1]]++
		}
		sv.pick[i] = k
		ok := sv.life <= sv.in.Life && sv.energy <= sv.in.Energy && sv.walk(i+1)
		sv.units, sv.fees = sv.units[:nu], sv.fees[:nf]
		sv.damage -= o.damage
		sv.life -= o.life
		sv.energy -= o.energy
		for _, v := range o.victim {
			sv.demand[v[0]][v[1]]--
		}
		if o.leave[0] >= 0 {
			sv.supply[o.leave[0]][o.leave[1]]--
		}
		if ok {
			return true
		}
	}
	return false
}

type refNeed struct {
	mask Mask
	kind Pays
	src  int8 // a fee: 1 + the permanent it is for
}

func (sv *refSolver) leaf() bool {
	if sv.demand != sv.supply {
		return false
	}
	c := &sv.in.Cost
	needs := append([]refNeed(nil), sv.fees...)
	for t, n := range c.Pips {
		for ; n > 0; n-- {
			needs = append(needs, refNeed{mask: 1 << t, kind: PayPip})
		}
	}
	for _, m := range c.Hybrid {
		needs = append(needs, refNeed{mask: m, kind: PayPip})
	}
	fixed := len(needs)
	np := len(c.Phyrexian)
	for sub := 0; sub < 1<<np; sub++ { // bit set: that symbol is paid with life
		needs = needs[:fixed]
		lifePips := 0
		for j, m := range c.Phyrexian {
			if sub&(1<<j) != 0 {
				lifePips++
			} else {
				needs = append(needs, refNeed{mask: m, kind: PayPip})
			}
		}
		if n := sv.life + 2*lifePips; n > sv.in.Life || int(c.Life)+2*lifePips > 0 && n+sv.damage > sv.in.Life {
			continue // the damage of mana abilities comes before the cost is paid (CR 601.2g, 601.2h)
		}
		free := c.Free
		for n := c.Generic - c.X; n > 0; n-- {
			if free > 0 {
				free--
				continue
			}
			needs = append(needs, refNeed{mask: AnyType, kind: PayGeneric})
		}
		for n := c.X; n > 0; n-- {
			if free > 0 {
				free--
				continue
			}
			needs = append(needs, refNeed{mask: AnyType, kind: PayX})
		}
		if refMatch(needs, sv.units) {
			sv.plan = Plan{LifePips: lifePips}
			for i, k := range sv.pick {
				sv.plan.Perms = append(sv.plan.Perms, sv.opts[i][k].c)
			}
			if sv.each != nil {
				sv.each(&sv.plan)
				continue
			}
			return true
		}
	}
	return false
}

func refPays(u refUnit, n refNeed) bool {
	if u.only != 0 && u.only&n.kind == 0 {
		return false
	}
	if n.kind == PayFee {
		// its own mana, or that of a later fee ability, comes too late: a
		// chain of them is paid for in one order (the lower first)
		return u.mana&n.mask != 0 && (u.src == 0 || u.src < n.src)
	}
	return n.kind != PayPip || u.mana&n.mask != 0
}

// refMatch reports whether every refNeed can take its own unit (Kuhn's
// augmenting paths; both sides are a few dozen at most).
func refMatch(needs []refNeed, units []refUnit) bool {
	if len(units) < len(needs) {
		return false
	}
	owner := make([]int, len(units))
	for i := range owner {
		owner[i] = -1
	}
	var seen []bool
	var try func(n int) bool
	try = func(n int) bool {
		for u := range units {
			if seen[u] || !refPays(units[u], needs[n]) {
				continue
			}
			seen[u] = true
			if owner[u] < 0 || try(owner[u]) {
				owner[u] = n
				return true
			}
		}
		return false
	}
	for n := range needs {
		seen = make([]bool, len(units))
		if !try(n) {
			return false
		}
	}
	return true
}

func fmtPerm(p Perm) string { return fmt.Sprint(p) }
