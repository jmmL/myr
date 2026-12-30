package paysolve

import (
	"cmp"
	"math/bits"
	"slices"
	"sync"
)

// Key ranks the ways to pay, least first: what is given up for good (Worth),
// the creatures and the permanents spent, the mana left over, and then what
// the caller's own look at the whole plan says (Best's tie).
type Key [7]int

const (
	keyWorth = iota
	keyTapped
	keySpent
	keyOver
	keyTie
)

// keyDeath is the Worth of the payer's last life: more than anything else.
const keyDeath = 1 << 20

var choosers = sync.Pool{New: func() any { return new(chooser) }}

// Best is the cheapest way to pay: of all plans the one of least Key. A search
// that limit ends gives the best plan it met, or else any (out reports it).
//
// tie may be nil. It must not keep the choices it is shown.
func Best(in *Instance, limit int, tie func([]Choice) [3]int) (plan Plan, key Key, ok, out bool) {
	ch := choosers.Get().(*chooser)
	defer choosers.Put(ch)
	ch.solver.reset(in, limit)
	*ch = chooser{solver: ch.solver, tie: tie, cost: ch.cost[:0], best: ch.best[:0], try: ch.try[:0], keys: ch.keys[:0], order: ch.order[:0], loss: ch.loss}
	defer func() { ch.in, ch.tie = nil, nil }()
	if !ch.sort() {
		return Plan{}, Key{}, false, false
	}
	ch.pick(0)
	if !ch.found {
		if !ch.out {
			return Plan{}, Key{}, false, false
		}
		plan, ok, _ = SolveWithin(in, limit)
		return plan, Key{}, ok, true
	}
	return Plan{Perms: slices.Clone(ch.best), LifePips: ch.bestPips}, ch.key, true, ch.out
}

// chooser is the solver where every way to pay counts, the idle ones included.
type chooser struct {
	solver
	tie      func([]Choice) [3]int
	cost     [][]Key // by group and option: the first three keys
	now      Key
	found    bool
	key      Key
	best     []Choice
	bestPips int
	try      []Choice
	least    int // units the cost needs at least

	keys  []Key // room for cost
	order []int

	many bool    // Ways
	ways []Way   // those found
	loss []int16 // room for lost
}

// sort groups like permanents, each with every option worth having, the
// cheapest first; false: the cost asks for what no permanent is.
func (ch *chooser) sort() bool {
	in := ch.in
	c := &in.Cost
	ch.life, ch.energy = int(c.Life), int(c.Energy)
	ch.lifeMatters = true // life lost is a price here
	for t, n := range in.Pool {
		if n > 0 {
			ch.pool.add(1<<t, int(n))
		}
	}
	ch.hold()
	for _, r := range c.Roles {
		ch.short[r.Phase][bitOf(r.Class)]++
		ch.victims[r.Phase] |= r.Class
	}
	for i := range in.Perms {
		for _, u := range in.Perms[i].Uses {
			ch.victims[u.Phase] |= u.Victim
		}
	}
	ch.least = int(c.Generic) - int(c.Free) + len(c.Hybrid) + c.ridden()
	for _, n := range c.Pips {
		ch.least += int(n)
	}
	ch.try = slices.Grow(ch.try[:0], len(in.Perms))[:len(in.Perms)]
	clear(ch.try)
next:
	for i := range in.Perms {
		p := &in.Perms[i]
		if len(p.Uses) == 0 && p.Class&(ch.victims[0]|ch.victims[1]) == 0 {
			ch.try[i] = Choice{TapUse: -1, GoneUse: -1}
			continue // it takes no part
		}
		for g := range ch.groups {
			if j := ch.groups[g].perms[0]; samePerm(p, &in.Perms[j]) && sameOwed(in, i, j) {
				ch.groups[g].perms = append(ch.groups[g].perms, i)
				continue next
			}
		}
		var w Owed
		if in.Owed != nil {
			w = in.Owed[i]
		}
		opts := ch.options(p, w)
		var room [16]Key
		keys := room[:0]
		order := ch.order[:0]
		for k := range opts {
			keys = append(keys, optionKey(p, &opts[k]))
			order = append(order, k)
		}
		ch.order = order
		if len(order) > 1 {
			slices.SortStableFunc(order, func(a, b int) int { return slices.Compare(keys[a][:], keys[b][:]) })
		}
		at, from := len(ch.arena), len(ch.keys)
	option:
		for _, k := range order {
			for j := range ch.arena[at:] {
				if ch.covers(&ch.arena[at+j], &opts[k]) && ch.arena[at+j].units() <= opts[k].units() &&
					(!ch.many || noWorse(p, &ch.arena[at+j], &opts[k])) {
					continue option // as good, and no dearer
				}
			}
			ch.arena = append(ch.arena, opts[k])
			ch.keys = append(ch.keys, keys[k])
		}
		g := ch.group(i, ch.arena[at:len(ch.arena):len(ch.arena)])
		for k := range g.opts {
			g.most = max(g.most, g.opts[k].units())
		}
		ch.cost = append(ch.cost, ch.keys[from:len(ch.keys):len(ch.keys)])
	}
	ch.sum()
	return true
}

func (o *option) units() (n int) {
	for _, r := range o.run[:o.runs] {
		n += int(r.n)
	}
	return n
}

func optionKey(p *Perm, o *option) (k Key) {
	use := func(i int16) {
		if i < 0 {
			return
		}
		u := &p.Uses[i]
		k[keyWorth] += int(u.Worth)
		if u.Gone {
			k[keyWorth] += int(p.Worth)
		}
		if u.Tap && p.Tapped {
			k[keyTapped]++
		}
		k[keySpent]++
	}
	use(o.c.TapUse)
	use(o.c.GoneUse)
	for i, n := range o.c.Free {
		for ; n > 0; n-- {
			use(int16(i))
		}
	}
	if o.c.Leaves != 0 {
		k[keyWorth] += int(p.Worth)
	}
	return k
}

func (ch *chooser) add(k *Key, n int) {
	for i := range keyOver {
		ch.now[i] += n * k[i]
	}
}

// dear reports that no plan from here beats the one found: some of the units
// still short come from the groups from g on, each at the price of a source.
func (ch *chooser) dear(g int) bool {
	if ch.many {
		return ch.dearWay(g)
	}
	return ch.found && ch.over(g, &ch.key)
}

// over: every plan from here has a greater key than key, what is left over and the ties apart.
func (ch *chooser) over(g int, key *Key) bool {
	now := ch.now
	if short := ch.least - ch.units(); short > 0 {
		most := 1
		for i := g; i < len(ch.groups); i++ {
			most = max(most, ch.groups[i].most)
		}
		now[keySpent] += (short + most - 1) / most
	}
	return slices.Compare(now[:keyOver], key[:keyOver]) > 0
}

func (ch *chooser) pick(g int) {
	ch.nodes++
	if ch.limit > 0 && ch.nodes > ch.limit {
		ch.out = true
		return
	}
	if ch.life > ch.in.Life || ch.energy > ch.in.Energy || ch.units()+ch.tail[g] < ch.least || ch.dear(g) {
		return
	}
	if g == len(ch.groups) {
		ch.end()
		return
	}
	ch.split(g, 0, len(ch.groups[g].perms))
}

// split tries each number of the left permanents of group g on option k.
func (ch *chooser) split(g, k, left int) {
	gr := &ch.groups[g]
	o := &gr.opts[k]
	least := 0
	if k == len(gr.opts)-1 {
		least = left
	}
	for n := left; n >= least && !ch.out; n-- {
		ch.count[g][k] = int16(n)
		if n > 0 {
			ch.take(o, n)
			ch.add(&ch.cost[g][k], n)
		}
		if k == len(gr.opts)-1 {
			ch.pick(g + 1)
		} else {
			ch.split(g, k+1, left-n)
		}
		if n > 0 {
			ch.take(o, -n)
			ch.add(&ch.cost[g][k], -n)
		}
	}
}

// end looks at a whole plan.
func (ch *chooser) end() {
	if ch.many {
		ch.endWay()
		return
	}
	now := ch.now
	now[keyOver] = ch.units()
	if ch.found && slices.Compare(now[:keyTie], ch.key[:keyTie]) > 0 || !ch.leaf() {
		return
	}
	now = ch.whole()
	if ch.found && slices.Compare(now[:], ch.key[:]) >= 0 {
		return
	}
	ch.found, ch.key, ch.bestPips = true, now, ch.lifePips
	ch.best = append(ch.best[:0], ch.try...)
}

// whole is the key of the plan the search is at, which it writes to try.
func (ch *chooser) whole() Key {
	now := ch.now
	now[keyOver] = ch.units()
	for g := range ch.groups {
		gr, i := &ch.groups[g], 0
		for k, n := range ch.count[g] {
			for ; n > 0; n-- {
				ch.try[gr.perms[i]] = gr.opts[k].c
				i++
			}
		}
	}
	if ch.life+2*ch.lifePips+ch.damage >= ch.in.Life && ch.life+2*ch.lifePips+ch.damage > 0 {
		now[keyWorth] += keyDeath
	}
	if ch.tie != nil {
		t := ch.tie(ch.try)
		copy(now[keyTie:], t[:])
	}
	return now
}

// Act is one step of a payment: permanent Perm's use Use, giving mana of the
// types in Gives (one type, or every type of Use.Each). Use is -1 for a
// permanent that is only given to another's use or to the cost.
type Act struct {
	Perm, Use int
	Gives     Mask
	Pays      []Mask   // the types its fee is paid with, by Use.Fee
	Spent     [6]uint8 // of its mana, how much of each type the payment uses
}

// Steps is plan as the player carries it out: the sources that only tap, then
// those that leave the battlefield or take another permanent with them, then
// those that cost mana. It names the type each source makes and pays with.
func Steps(in *Instance, plan *Plan) ([]Act, bool) {
	var acts, fees []Act
	rank := func(a *Act) int {
		if u := &in.Perms[a.Perm].Uses[a.Use]; u.Gone || u.Victim != 0 {
			return 1
		}
		return 0
	}
	for i := range plan.Perms {
		c := &plan.Perms[i]
		put := func(u int) {
			if a := (Act{Perm: i, Use: u}); len(in.Perms[i].Uses[u].Fee) != 0 {
				fees = append(fees, a)
			} else {
				acts = append(acts, a)
			}
		}
		if c.TapUse >= 0 {
			put(int(c.TapUse))
		}
		if c.GoneUse >= 0 {
			put(int(c.GoneUse))
		}
		for u, n := range c.Free {
			for ; n > 0; n-- {
				put(u)
			}
		}
	}
	slices.SortStableFunc(acts, func(a, b Act) int { return rank(&a) - rank(&b) })
	// The search paid the fees kind by kind, and of like permanents option by option (takeSpecial).
	first := make([]int, len(in.Perms)) // the first permanent like each
	for _, a := range fees {
		for first[a.Perm] < a.Perm && !Alike(in, first[a.Perm], a.Perm) {
			first[a.Perm]++
		}
	}
	slices.SortStableFunc(fees, func(a, b Act) int {
		return cmp.Or(first[a.Perm]-first[b.Perm], int(plan.Perms[a.Perm].order)-int(plan.Perms[b.Perm].order))
	})
	ok := name(in, plan, acts, fees)
	return append(acts, fees...), ok
}

// name matches each symbol of the cost, and of the fees in the order given,
// with the unit that pays it, and so finds the type each unit is.
func name(in *Instance, plan *Plan, acts, fees []Act) bool {
	c := &in.Cost
	var units []unit
	var from []*Act // the step that makes each
	for t, n := range in.Pool {
		for ; n > 0; n-- {
			units = append(units, unit{mana: 1 << t})
			from = append(from, nil)
		}
	}
	for t, n := range in.Held {
		for ; n > 0; n-- {
			units = append(units, unit{mana: 1 << t, only: NotFee})
			from = append(from, nil)
		}
	}
	put := func(a *Act, src int16) {
		a.Spent = [6]uint8{}
		u := &in.Perms[a.Perm].Uses[a.Use]
		if u.Each != 0 {
			a.Gives = u.Each
			for t := W; t <= C; t <<= 1 {
				if u.Each&t != 0 {
					for n := max(u.N, 1); n > 0; n-- {
						units = append(units, unit{mana: t, only: u.Only, src: src})
						from = append(from, a)
					}
				}
			}
			return
		}
		a.Gives = u.Mana & -u.Mana
		for n := u.N; n > 0; n-- {
			units = append(units, unit{mana: u.Mana, only: u.Only, src: src})
			from = append(from, a)
		}
	}
	var needs []need
	for i := range acts {
		put(&acts[i], 0)
	}
	for i := range fees {
		put(&fees[i], int16(i+1))
		fees[i].Pays = make([]Mask, 0, len(in.Perms[fees[i].Perm].Uses[fees[i].Use].Fee))
		for _, m := range in.Perms[fees[i].Perm].Uses[fees[i].Use].Fee {
			needs = append(needs, need{mask: m, kind: PayFee, src: int16(i + 1)})
		}
	}
	nfee := len(needs)
	for t, n := range c.Pips {
		for ; n > 0; n-- {
			needs = append(needs, need{mask: 1 << t, kind: PayPip})
		}
	}
	for _, m := range c.Hybrid {
		needs = append(needs, need{mask: m, kind: PayPip})
	}
	needs = c.riddenNeeds(needs)
	for _, m := range c.Phyrexian[min(plan.LifePips, len(c.Phyrexian)):] {
		needs = append(needs, need{mask: m, kind: PayPip})
	}
	for i := c.Free; i < c.Generic; i++ {
		kind := PayGeneric
		if i >= c.Generic-c.X {
			kind = PayX
		}
		needs = append(needs, need{mask: AnyType, kind: kind})
	}
	owner := match(needs, units)
	if owner == nil {
		return false
	}
	for u, n := range owner {
		if n < 0 {
			continue
		}
		m := units[u].mana
		if x := m & needs[n].mask; x != 0 {
			m = x
		}
		m &= -m
		if a := from[u]; a != nil {
			if in.Perms[a.Perm].Uses[a.Use].Each == 0 {
				a.Gives = m
			}
			if m != 0 {
				a.Spent[bits.TrailingZeros8(uint8(m))]++
			}
		}
		if n < nfee {
			a := &fees[needs[n].src-1]
			a.Pays = append(a.Pays, Mask(1)<<bits.TrailingZeros8(uint8(m)))
		}
	}
	return true
}

// Pool is mana, some of it of a type still open, that a cost may be asked of.
type Pool struct{ p pool }

// Add puts n units in, each of any type of m.
func (p *Pool) Add(m Mask, n int) { p.p.add(m, n) }

// Pays reports whether the pool pays c's symbols and generic mana.
func (p *Pool) Pays(c *Cost) bool { return p.p.pays(c, 0) }
