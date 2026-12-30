// Package paysolve answers one question for every caller: can this cost be
// paid from this board, and with which permanents?
//
// It is the first stage of the one-payment-solver design (see DESIGN.md in
// this directory). It knows nothing of the engine: a caller describes the
// board as permanents with uses and the cost as needs, and Solve searches
// every combination exactly. The engine is not wired to it yet.
//
// The model. A permanent has two things a payment can spend: its untapped
// state and its place on the battlefield. Each Use spends one or both, may
// also cost life, energy or another permanent, and gives mana (or, for
// convoke and improvise, pays part of the cost directly). A permanent may
// be spent on more than one thing as long as nothing is spent twice and the
// order is possible: an Eldrazi Spawn beside Path of Annihilation taps for
// one mana and is then sacrificed for another; one creature cannot be the
// sacrifice for both emerge and Phyrexian Tower.
package paysolve

import (
	"math/bits"
	"slices"
	"sync"
)

// Mask is a set of mana types.
type Mask uint8

const (
	W Mask = 1 << iota
	U
	B
	R
	G
	C // colourless mana
)

// AnyColour is the five colours; AnyType adds colourless.
const (
	AnyColour = W | U | B | R | G
	AnyType   = AnyColour | C
)

// Phase orders the parts of one cast. Mana abilities are activated before
// the total cost is paid (CR 601.2g, then 601.2h), so a permanent that
// leaves the battlefield for a mana ability cannot afterwards be tapped or
// sacrificed for the cost itself.
type Phase uint8

const (
	ManaStep Phase = iota // while mana abilities are activated
	CostStep              // while the total cost is paid
)

// Class is a set of kinds of permanent a cost may ask for ("a creature",
// "an artifact"). The caller chooses the bits.
type Class uint8

// Pays limits what a unit of mana may be spent on. Zero means no limit.
type Pays uint16

const (
	PayPip Pays = 1 << iota // coloured, colourless, hybrid and Phyrexian symbols
	PayGeneric
	PayX
	PayFee // the mana another mana ability costs
	PayTap // white pips of Cost.Ridden; the other colours' are PayTap<<1 to PayTap<<4

	NotFee = PayPip | PayGeneric | PayX
)

// TapPays is what the tap of a creature of colours m, which is no mana, pays
// for under a permission to spend mana as though it were of any type: a pip of
// one of its colours, or generic (CR 609.4b, 702.51a).
func TapPays(m Mask) Pays { return PayGeneric | PayX | PayTap*Pays(m&AnyColour) }

// Use is one way to spend a permanent.
type Use struct {
	Tap    bool  // spends the untapped state
	Gone   bool  // the permanent itself leaves the battlefield
	Victim Class // ANOTHER permanent of this class leaves too (one bit; 0 = none)
	Life   uint8 // life paid for it (CR 119.4)
	Damage uint8 // damage it deals to the payer: no payment, so it may be more than the life left
	Energy uint8
	Fee    []Mask // mana it costs, one unit of the mask's types each ({R} of Arena of Glory)
	Phase  Phase
	N      uint8 // units given
	Mana   Mask  // the types each unit may be; 0 = the unit pays generic only
	Each   Mask  // when set, N units (at least one) of each of these types instead
	Only   Pays  // what the units may pay; 0 = anything
	Repeat uint8 // a use that spends neither Tap nor Gone may be taken this often (0 = once)
	Worth  uint8 // what taking it gives up for good (Best)
	Stays  bool  // the permanent does not untap in the next untap step (Ways)
}

// Perm is one permanent the payer controls.
type Perm struct {
	Uses  []Use
	Class Class // what it counts as, for Role and Use.Victim

	// Best alone reads these.
	Worth  uint8  // what its leaving the battlefield gives up
	Tapped bool   // tapping it costs more than a land's tap: a creature
	Apart  uint32 // permanents with different numbers are not alike, though they pay alike
}

// Role is a permanent the cost itself takes off the battlefield: emerge's
// sacrifice, an additional cost. Class holds one bit.
type Role struct {
	Class Class
	Phase Phase
}

// Cost is the total cost once it is fixed (CR 601.2f).
type Cost struct {
	Pips    [6]uint8 // W U B R G C
	Generic uint8
	X       uint8  // the part of the generic amount that X chose
	Hybrid  []Mask // each paid by one unit of a type in the mask
	// Ridden are coloured pips that mana of any type pays (Cruelclaw's Heist).
	// A tap for convoke still has to be of the pip's colour: TapPays.
	Ridden    [5]uint8
	Phyrexian []Mask // each paid by one unit of a type in the mask, or 2 life
	Life      uint8
	Energy    uint8
	Roles     []Role
	// Free is how many generic units the cost may leave unpaid at no cost to
	// the board: the graveyard cards delve can exile.
	Free uint8
}

// Owed is what the cost itself does with one permanent, chosen already: the
// source of an ability with {T}, the creature named for the sacrifice.
type Owed struct {
	Tap  bool // the cost taps it
	Gone bool // the cost takes it off the battlefield
}

// Instance is one question.
type Instance struct {
	Perms  []Perm
	Cost   Cost
	Life   int      // life the payer may spend
	Energy int      // energy the payer has
	Pool   [6]uint8 // mana already floating
	Held   [6]uint8 // more of it, of a kind that may pay this cost but no other mana ability's
	Owed   []Owed   // by permanent; nil = nothing
	Spare  bool     // damage of mana abilities must leave the payer some life
}

// Choice is what a plan does with one permanent. Use indexes are into
// Perm.Uses; -1 means none.
type Choice struct {
	TapUse  int16   // the use that spends the untapped state
	GoneUse int16   // a further use that only removes the permanent
	Leaves  Class   // the Role or Victim class the permanent leaves for (0 = none)
	At      Phase   // when it leaves for that
	Free    []uint8 // how often each use that spends neither is taken (by use index)
	order   int16   // of the options of like permanents: the search pays the fees in that order (Steps)
}

// Plan is one way to pay: a Choice per permanent, and the number of
// Phyrexian symbols paid with life.
type Plan struct {
	Perms    []Choice
	LifePips int
}

// Solve reports whether the cost can be paid, and one plan if so.
func Solve(in *Instance) (Plan, bool) {
	p, ok, _ := SolveWithin(in, 0)
	return p, ok
}

var solvers = sync.Pool{New: func() any { return new(solver) }}

// SolveWithin is Solve with at most limit steps of the search (0: no limit);
// out reports that they ran out before an answer.
func SolveWithin(in *Instance, limit int) (plan Plan, ok, out bool) {
	return solve(in, limit, true)
}

// PaysWithin is SolveWithin without the plan.
func PaysWithin(in *Instance, limit int) (ok, out bool) {
	_, ok, out = solve(in, limit, false)
	return ok, out
}

func solve(in *Instance, limit int, want bool) (plan Plan, ok, out bool) {
	sv := solvers.Get().(*solver)
	sv.reset(in, limit)
	sv.prepare()
	ok = sv.walk(0)
	if ok && want {
		plan = sv.plan()
	}
	out = sv.out && !ok
	sv.in = nil
	solvers.Put(sv)
	return plan, ok, out
}

// MaxX returns the largest X (each X costing perX generic) the board can
// pay on top of in.Cost, up to limit, or -1 if even X = 0 cannot be paid.
func MaxX(in *Instance, perX, limit int) int {
	best := -1
	base := in.Cost
	defer func() { in.Cost = base }()
	for x := 0; x <= limit && int(base.Generic)+x*perX <= 255; x++ {
		in.Cost = base
		in.Cost.Generic += uint8(x * perX)
		in.Cost.X += uint8(x * perX)
		if _, ok := Solve(in); !ok {
			break
		}
		best = x
	}
	return best
}

// How the search stays small. Most permanents have one best use: a land taps,
// a Treasure is sacrificed, and mana left over does no harm, so they are taken
// without a choice (settle). What is left is grouped: like permanents with a
// real choice are one group, and the search only counts how many of them take
// each option. Whether a pool pays a cost is then a count per colour set
// (Hall's theorem), not a matching.

// pool counts units of mana: by the types each may be, for each limit on what
// it may pay.
type pool struct {
	n     [64]int32
	total int
	masks uint64 // the types in use
}

func (p *pool) add(m Mask, n int) {
	p.n[m] += int32(n)
	p.total += n
	p.masks |= 1 << m
}

func (p *pool) sub(m Mask, n int) {
	p.n[m] -= int32(n)
	p.total -= n
	if p.n[m] == 0 {
		p.masks &^= 1 << m
	}
}

// option is one way to spend one permanent.
type option struct {
	c      Choice
	run    [7]run // the mana it gives
	runs   int
	life   int
	damage int
	energy int
	needs  [8]int8 // by class: + another permanent it needs, - what it is itself given as; both by phase
	needs1 [8]int8 // the same at CostStep
	fee    []Mask
	only   bool // some mana is limited in what it pays
	leaves bool
}

type run struct {
	mana Mask
	only Pays
	n    int16
}

// group is some like permanents and their options.
type group struct {
	perms []int
	opts  []option
	most  int // most units one of them gives
}

type unit struct {
	mana Mask
	only Pays
	src  int16 // which fee ability made it, in the order they are used; 0 = none
	n    int16
}

type solver struct {
	in     *Instance
	groups []group
	fixed  []Choice // by permanent, those with one option
	tail   []int
	count  [][]int16 // per group, how many take each option

	pool         pool
	special      []unit // units with a limit or a fee: the slow leaf reads them
	fees         []need
	life, energy int
	damage       int
	feeN         int16       // fee abilities taken so far
	short        [2][8]int16 // what is still owed by phase and class
	lifeMatters  bool
	victims      [2]Class // the classes something may ask for
	lifePips     int

	nodes, limit int
	out          bool

	arena  []option // what options returned; its room serves the next reset
	counts []int16  // count's room
}

// reset readies sv, used or new, for in.
func (sv *solver) reset(in *Instance, limit int) {
	*sv = solver{in: in, limit: limit, groups: sv.groups[:0], fixed: sv.fixed[:0], tail: sv.tail[:0], count: sv.count[:0],
		special: sv.special[:0], fees: sv.fees[:0], arena: sv.arena[:0], counts: sv.counts[:0]}
}

// group adds a group with perm i alone.
func (sv *solver) group(i int, opts []option) *group {
	n := len(sv.groups)
	if n < cap(sv.groups) {
		sv.groups = sv.groups[:n+1]
	} else {
		sv.groups = append(sv.groups, group{})
	}
	g := &sv.groups[n]
	*g = group{perms: append(g.perms[:0], i), opts: opts}
	for k := range opts {
		opts[k].c.order = int16(k)
	}
	return g
}

// sum adds up the most that the groups from each on give, and clears the counts.
func (sv *solver) sum() {
	n := 0
	for g := range sv.groups {
		n += len(sv.groups[g].opts)
	}
	sv.counts = slices.Grow(sv.counts[:0], n)[:n]
	clear(sv.counts)
	sv.tail = slices.Grow(sv.tail[:0], len(sv.groups)+1)[:len(sv.groups)+1]
	sv.tail[len(sv.groups)] = 0
	left := sv.counts
	for g := range sv.groups {
		n := len(sv.groups[g].opts)
		sv.count = append(sv.count, left[:n:n])
		left = left[n:]
	}
	for g := len(sv.groups) - 1; g >= 0; g-- {
		sv.tail[g] = sv.tail[g+1] + sv.groups[g].most*len(sv.groups[g].perms)
	}
}

// plain: tapping p for its one use costs nothing else, and nothing else asks
// for p: a land.
func (sv *solver) plain(p *Perm, w Owed) bool {
	if len(p.Uses) != 1 || w != (Owed{}) || p.Class&(sv.victims[0]|sv.victims[1]) != 0 {
		return false
	}
	u := &p.Uses[0]
	return u.Tap && !u.Gone && u.Victim == 0 && u.Life == 0 && u.Damage == 0 && u.Energy == 0 && len(u.Fee) == 0 && u.Only == 0 && u.Each == 0 && u.N > 0
}

type need struct {
	mask Mask
	kind Pays
	src  int16
}

func bitOf(c Class) int {
	for i := 0; i < 8; i++ {
		if c&(1<<i) != 0 {
			return i
		}
	}
	return -1
}

// options lists every legal way to spend perm p, whose own permanent the cost
// uses as w says. One is left out: a use that costs mana, of a permanent that
// then leaves for mana too (Three Tree Mascot and Phyrexian Tower).
func (sv *solver) options(p *Perm, w Owed) []option {
	type leave struct {
		use, bit int
		ph       Phase
	}
	var room [24]leave
	leaves := append(room[:0], leave{-1, -1, 0})
	for i, u := range p.Uses {
		if !u.Tap && u.Gone {
			leaves = append(leaves, leave{i, -1, u.Phase})
		}
	}
	for b := 0; b < 8; b++ {
		for ph := ManaStep; ph <= CostStep; ph++ {
			if p.Class&sv.victims[ph]&(1<<b) != 0 {
				leaves = append(leaves, leave{-1, b, ph})
			}
		}
	}
	from := len(sv.arena)
	free := false
	for i := range p.Uses {
		free = free || !p.Uses[i].Tap && !p.Uses[i].Gone
	}
	add := func(o *option, i int) {
		u := &p.Uses[i]
		o.life += int(u.Life)
		o.damage += int(u.Damage)
		o.energy += int(u.Energy)
		if len(u.Fee) != 0 {
			o.fee = append(o.fee[:len(o.fee):len(o.fee)], u.Fee...)
		}
		o.leaves = o.leaves || u.Gone
		o.only = o.only || u.Only != 0
		put := func(m Mask, n int16) {
			for j := 0; j < o.runs; j++ {
				if o.run[j].mana == m && o.run[j].only == u.Only {
					o.run[j].n += n
					return
				}
			}
			if o.runs == len(o.run) {
				panic("paysolve: a permanent with too many kinds of mana")
			}
			o.run[o.runs] = run{m, u.Only, n}
			o.runs++
		}
		if u.Each != 0 {
			for t := W; t <= C; t <<= 1 {
				if u.Each&t != 0 {
					put(t, int16(max(u.N, 1)))
				}
			}
		} else if u.N > 0 {
			put(u.Mana, int16(u.N))
		}
		if u.Victim != 0 {
			if u.Phase == ManaStep {
				o.needs[bitOf(u.Victim)]++
			} else {
				o.needs1[bitOf(u.Victim)]++
			}
		}
	}
	for ti := -1; ti < len(p.Uses); ti++ {
		if ti >= 0 && (!p.Uses[ti].Tap || w.Tap || p.Uses[ti].Gone && w.Gone) {
			continue
		}
		for _, lv := range leaves {
			o := option{c: Choice{TapUse: -1, GoneUse: -1}}
			going := lv.use >= 0 || lv.bit >= 0
			if going && (w.Gone || w.Tap && lv.ph == ManaStep) {
				continue // the cost itself needs it
			}
			if ti >= 0 {
				if tu := &p.Uses[ti]; going && (tu.Gone || tu.Phase > lv.ph || len(tu.Fee) != 0 && lv.ph == ManaStep) {
					continue // it cannot leave twice, nor tap once gone; uses with a fee come last (Steps)
				}
				o.c.TapUse = int16(ti)
				add(&o, ti)
			}
			if lv.use >= 0 {
				o.c.GoneUse = int16(lv.use)
				add(&o, lv.use)
			}
			if lv.bit >= 0 {
				o.c.Leaves, o.c.At = 1<<lv.bit, lv.ph
				o.leaves = true
				if lv.ph == ManaStep {
					o.needs[lv.bit]--
				} else {
					o.needs1[lv.bit]--
				}
			}
			if !free {
				sv.arena = append(sv.arena, o)
				continue
			}
			// the uses that spend neither, each up to its number of times
			opts := []option{o}
			for i, u := range p.Uses {
				if u.Tap || u.Gone || len(u.Fee) != 0 && (going && lv.ph == ManaStep || ti >= 0 && p.Uses[ti].Gone && p.Uses[ti].Phase == ManaStep) {
					continue
				}
				for _, b := range opts[:len(opts):len(opts)] {
					for n := uint8(1); n <= max(u.Repeat, 1); n++ {
						add(&b, i)
						if b.c.Free == nil {
							b.c.Free = make([]uint8, len(p.Uses))
						} else {
							b.c.Free = append([]uint8(nil), b.c.Free...)
						}
						b.c.Free[i] = n
						opts = append(opts, b)
					}
				}
			}
			sv.arena = append(sv.arena, opts...)
		}
	}
	return sv.arena[from:len(sv.arena):len(sv.arena)]
}

// covers reports whether whatever option b pays, a pays too: b is not needed.
func (sv *solver) covers(a, b *option) bool {
	if a.needs != b.needs || a.needs1 != b.needs1 || a.energy > b.energy || a.life > b.life ||
		sv.lifeMatters && a.damage > b.damage || len(a.fee) != 0 || a.only && b.runs != 0 {
		return false
	}
	if b.only {
		return false
	}
	// each unit of b against its own unit of a: exact for one kind of each,
	// and a safe "no" when a's kinds would have to be shared out
	left := a.run
	for i := 0; i < b.runs; i++ {
		n := b.run[i].n
		for j := 0; j < a.runs && n > 0; j++ {
			if left[j].mana&b.run[i].mana == b.run[i].mana {
				k := min(n, left[j].n)
				left[j].n -= k
				n -= k
			}
		}
		if n > 0 {
			return false
		}
	}
	return true
}

// settle drops the options another covers.
func (sv *solver) settle(opts []option) []option {
	out := opts[:0]
next:
	for i := range opts {
		o := opts[i]
		for j := range out {
			if sv.covers(&out[j], &o) {
				continue next
			}
		}
		keep := out[:0]
		for j := range out {
			if !sv.covers(&o, &out[j]) {
				keep = append(keep, out[j])
			}
		}
		out = append(keep, o)
	}
	return out
}

func sameOwed(in *Instance, i, j int) bool {
	return in.Owed == nil || in.Owed[i] == in.Owed[j]
}

func samePerm(a, b *Perm) bool {
	if a.Class != b.Class || len(a.Uses) != len(b.Uses) || a.Worth != b.Worth || a.Tapped != b.Tapped || a.Apart != b.Apart {
		return false
	}
	for i := range a.Uses {
		x, y := &a.Uses[i], &b.Uses[i]
		if x.Tap != y.Tap || x.Gone != y.Gone || x.Victim != y.Victim || x.Life != y.Life || x.Damage != y.Damage ||
			x.Energy != y.Energy || x.Phase != y.Phase || x.N != y.N || x.Mana != y.Mana || x.Each != y.Each ||
			x.Only != y.Only || x.Repeat != y.Repeat || x.Worth != y.Worth || x.Stays != y.Stays || len(x.Fee) != len(y.Fee) {
			return false
		}
		for k := range x.Fee {
			if x.Fee[k] != y.Fee[k] {
				return false
			}
		}
	}
	return true
}

func (sv *solver) prepare() {
	in := sv.in
	c := &in.Cost
	sv.life, sv.energy = int(c.Life), int(c.Energy)
	sv.lifeMatters = in.Spare || c.Life > 0 || len(c.Phyrexian) > 0
	for t, n := range in.Pool {
		if n > 0 {
			sv.pool.add(1<<t, int(n))
		}
	}
	sv.hold()
	for _, r := range c.Roles {
		sv.short[r.Phase][bitOf(r.Class)]++
		sv.victims[r.Phase] |= r.Class
	}
	for i := range in.Perms {
		for _, u := range in.Perms[i].Uses {
			sv.victims[u.Phase] |= u.Victim
		}
	}
	sv.fixed = slices.Grow(sv.fixed[:0], len(in.Perms))[:len(in.Perms)]
	clear(sv.fixed)
	for i := range in.Perms {
		p := &in.Perms[i]
		if (in.Owed == nil || in.Owed[i] == Owed{}) && sv.plain(p, Owed{}) {
			sv.fixed[i] = Choice{TapUse: 0, GoneUse: -1}
			sv.pool.add(p.Uses[0].Mana, int(p.Uses[0].N))
			continue
		}
		joined := false
		for g := range sv.groups {
			if j := sv.groups[g].perms[0]; samePerm(p, &in.Perms[j]) && sameOwed(in, i, j) {
				sv.groups[g].perms = append(sv.groups[g].perms, i)
				joined = true
				break
			}
		}
		if joined {
			continue
		}
		var w Owed
		if in.Owed != nil {
			w = in.Owed[i]
		}
		opts := sv.settle(sv.options(p, w))
		if o := &opts[0]; len(opts) == 1 && o.free() {
			sv.fixed[i] = o.c
			sv.take(o, 1)
			continue
		}
		g := sv.group(i, opts)
		for k := range opts {
			g.most = max(g.most, opts[k].units())
		}
	}
	sv.sum()
}

// hold adds the mana of Instance.Held.
func (sv *solver) hold() {
	in := sv.in
	if in.Held == [6]uint8{} {
		return
	}
	fee := slices.ContainsFunc(in.Perms, func(p Perm) bool {
		return slices.ContainsFunc(p.Uses, func(u Use) bool { return len(u.Fee) != 0 })
	})
	for t, n := range in.Held {
		if n == 0 {
			continue
		}
		if fee {
			sv.special = append(sv.special, unit{mana: 1 << t, only: NotFee, n: int16(n)})
		} else {
			sv.pool.add(1<<t, int(n))
		}
	}
}

// free: taking the option costs nothing that anything else could want.
func (o *option) free() bool {
	return o.life == 0 && o.energy == 0 && o.needs == [8]int8{} && o.needs1 == [8]int8{} && len(o.fee) == 0
}

// take spends n like permanents on option o; n < 0 gives them back.
func (sv *solver) take(o *option, n int) {
	if o.only || len(o.fee) > 0 {
		sv.takeSpecial(o, n)
	} else {
		for _, r := range o.run[:o.runs] {
			if k := n * int(r.n); k > 0 {
				sv.pool.add(r.mana, k)
			} else {
				sv.pool.sub(r.mana, -k)
			}
		}
	}
	sv.life += n * o.life
	sv.damage += n * o.damage
	sv.energy += n * o.energy
	for i := range o.needs {
		sv.short[0][i] += int16(n) * int16(o.needs[i])
		sv.short[1][i] += int16(n) * int16(o.needs1[i])
	}
}

// takeSpecial is take for mana with a limit or a fee, kept unit by unit.
func (sv *solver) takeSpecial(o *option, n int) {
	if n < 0 {
		sv.special = sv.special[:len(sv.special)+n*o.runs]
		sv.fees = sv.fees[:len(sv.fees)+n*len(o.fee)]
		if len(o.fee) > 0 {
			sv.feeN += int16(n)
		}
		return
	}
	for ; n > 0; n-- {
		src := int16(0)
		if len(o.fee) > 0 {
			sv.feeN++
			src = sv.feeN
		}
		for _, r := range o.run[:o.runs] {
			sv.special = append(sv.special, unit{mana: r.mana, only: r.only, n: r.n, src: src})
		}
		for _, m := range o.fee {
			sv.fees = append(sv.fees, need{mask: m, kind: PayFee, src: src})
		}
	}
}

func (sv *solver) units() int {
	n := sv.pool.total
	for _, u := range sv.special {
		n += int(u.n)
	}
	return n
}

func (sv *solver) walk(g int) bool {
	sv.nodes++
	if sv.limit > 0 && sv.nodes > sv.limit {
		sv.out = true
		return false
	}
	if sv.life > sv.in.Life || sv.energy > sv.in.Energy {
		return false
	}
	if g == len(sv.groups) {
		return sv.leaf()
	}
	c := &sv.in.Cost
	least := int(c.Generic) - int(c.Free) + len(c.Hybrid) + c.ridden()
	for _, n := range c.Pips {
		least += int(n)
	}
	if sv.units()+sv.tail[g] < least {
		return false
	}
	return sv.share(g, 0, len(sv.groups[g].perms))
}

// share tries each number of the left permanents of group g on option k.
func (sv *solver) share(g, k, left int) bool {
	gr := &sv.groups[g]
	o := &gr.opts[k]
	if k == len(gr.opts)-1 {
		sv.count[g][k] = int16(left)
		if left > 0 {
			sv.take(o, left)
		}
		ok := sv.walk(g + 1)
		if left > 0 {
			sv.take(o, -left)
		}
		return ok
	}
	for n := left; n >= 0; n-- {
		if sv.out {
			return false
		}
		sv.count[g][k] = int16(n)
		if n > 0 {
			sv.take(o, n)
		}
		ok := sv.share(g, k+1, left-n)
		if n > 0 {
			sv.take(o, -n)
		}
		if ok {
			return true
		}
	}
	return false
}

func (sv *solver) leaf() bool {
	if sv.short != [2][8]int16{} {
		return false
	}
	c := &sv.in.Cost
	np := len(c.Phyrexian)
	for sub := 0; sub < 1<<np; sub++ { // bit set: that symbol is paid with life
		life := 0
		for j := 0; j < np; j++ {
			life += sub >> j & 1
		}
		if n := sv.life + 2*life; n > sv.in.Life || int(c.Life)+2*life > 0 && n+sv.damage > sv.in.Life {
			continue // the damage of mana abilities comes before the cost is paid (CR 601.2g, 601.2h)
		} else if sv.in.Spare && sv.damage > 0 && n+sv.damage >= sv.in.Life {
			continue
		}
		if len(sv.special) > 0 || len(sv.fees) > 0 {
			if !sv.match(sub) {
				continue
			}
		} else if !sv.hall(sub) {
			continue
		}
		sv.lifePips = life
		return true
	}
	return false
}

// hall reports whether the pool pays the cost: for every set of types, the
// symbols payable by those types alone are no more than the units that can
// be one of them; and there are units enough in all.
func (sv *solver) hall(sub int) bool { return sv.pool.pays(&sv.in.Cost, sub) }

func (p *pool) pays(c *Cost, sub int) bool {
	var want Mask
	owed := 0
	for t, n := range c.Pips {
		if n > 0 {
			want |= 1 << t
			owed += int(n)
		}
	}
	for _, m := range c.Hybrid {
		want |= m
		owed++
	}
	for j, m := range c.Phyrexian {
		if sub>>j&1 == 0 {
			want |= m
			owed++
		}
	}
	ridden := c.ridden()
	if owed += ridden; ridden > 0 {
		want |= AnyType
	}
	if p.total < owed+max(0, int(c.Generic)-int(c.Free)) {
		return false
	}
	for s := want; s != 0; s = (s - 1) & want {
		n := 0
		for t, k := range c.Pips {
			if s>>t&1 != 0 {
				n += int(k)
			}
		}
		for _, m := range c.Hybrid {
			if m&^s == 0 {
				n++
			}
		}
		for j, m := range c.Phyrexian {
			if sub>>j&1 == 0 && m&^s == 0 {
				n++
			}
		}
		if s == AnyType {
			n += ridden
		}
		if n == 0 {
			continue
		}
		for ms := p.masks; ms != 0 && n > 0; ms &= ms - 1 {
			if m := Mask(bits.TrailingZeros64(ms)); m&s != 0 {
				n -= int(p.n[m])
			}
		}
		if n > 0 {
			return false
		}
	}
	return true
}

// match is hall for mana with a limit or a fee: a matching, one need at a time.
func (sv *solver) match(sub int) bool {
	c := &sv.in.Cost
	needs := append([]need(nil), sv.fees...)
	for t, n := range c.Pips {
		for ; n > 0; n-- {
			needs = append(needs, need{mask: 1 << t, kind: PayPip})
		}
	}
	for _, m := range c.Hybrid {
		needs = append(needs, need{mask: m, kind: PayPip})
	}
	needs = c.riddenNeeds(needs)
	for j, m := range c.Phyrexian {
		if sub>>j&1 == 0 {
			needs = append(needs, need{mask: m, kind: PayPip})
		}
	}
	free := c.Free
	for i := uint8(0); i < c.Generic; i++ {
		if free > 0 {
			free--
		} else if i < c.Generic-c.X {
			needs = append(needs, need{mask: AnyType, kind: PayGeneric})
		} else {
			needs = append(needs, need{mask: AnyType, kind: PayX})
		}
	}
	var units []unit
	for ms := sv.pool.masks; ms != 0; ms &= ms - 1 {
		m := Mask(bits.TrailingZeros64(ms))
		for n := sv.pool.n[m]; n > 0; n-- {
			units = append(units, unit{mana: m})
		}
	}
	for _, u := range sv.special {
		for n := u.n; n > 0; n-- {
			units = append(units, unit{mana: u.mana, only: u.only, src: u.src})
		}
	}
	if w := len(needs) * len(units); w > 1<<15 {
		sv.nodes += w >> 9 // on a huge board a matching takes the time of many steps
	}
	return match(needs, units) != nil
}

func pays(u unit, n need) bool {
	if u.only != 0 && u.only&n.kind == 0 {
		return false
	}
	if n.kind == PayFee {
		// its own mana, or that of a later fee ability, comes too late
		return u.mana&n.mask != 0 && (u.src == 0 || u.src < n.src)
	}
	return n.kind&PayPip == 0 || u.mana&n.mask != 0
}

func (c *Cost) ridden() (n int) {
	for _, r := range c.Ridden {
		n += int(r)
	}
	return n
}

// riddenNeeds adds the needs of c.Ridden.
func (c *Cost) riddenNeeds(needs []need) []need {
	for t, n := range c.Ridden {
		for ; n > 0; n-- {
			needs = append(needs, need{mask: AnyType, kind: PayPip | PayTap<<t})
		}
	}
	return needs
}

// match gives every need its own unit (Kuhn's augmenting paths; both sides are
// a few dozen at most): by unit the need it pays, -1 for none; nil when it can't.
func match(needs []need, units []unit) []int {
	if len(units) < len(needs) {
		return nil
	}
	owner := make([]int, len(units))
	for i := range owner {
		owner[i] = -1
	}
	seen := make([]int, len(units)) // 1 + the last need that asked for it
	var try func(n, by int) bool
	try = func(n, by int) bool {
		for u := range units {
			if seen[u] == by || !pays(units[u], needs[n]) {
				continue
			}
			seen[u] = by
			if owner[u] < 0 || try(owner[u], by) {
				owner[u] = n
				return true
			}
		}
		return false
	}
	for n := range needs {
		if !try(n, n+1) {
			return nil
		}
	}
	return owner
}

func (sv *solver) plan() Plan {
	p := Plan{Perms: slices.Clone(sv.fixed), LifePips: sv.lifePips}
	for g := range sv.groups {
		gr := &sv.groups[g]
		i := 0
		for k, n := range sv.count[g] {
			for ; n > 0; n-- {
				p.Perms[gr.perms[i]] = gr.opts[k].c
				i++
			}
		}
	}
	return p
}
