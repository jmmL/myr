package paysolve

import "slices"

// Way is one payment that Ways names.
type Way struct {
	Plan Plan
	Key  Key
	loss []int16
	tag  []int // by permanent, its group
}

// Ways is the ways to pay that leave the payer with different things for good,
// the cheapest first. What counts is which permanents are gone (like ones are
// the same), which won't untap, and the life and the energy spent. A way that
// gives up all that another does and more is left out, and so is one that takes the
// payer's last life where another does not. Of the ways that give up
// the same, which differ in what is only tapped, there is the one of least Key.
//
// out reports that limit ended the search: then some may be missing.
func Ways(in *Instance, limit int, tie func([]Choice) [3]int) (ways []Way, out bool) {
	ch := choosers.Get().(*chooser)
	defer choosers.Put(ch)
	ch.solver.reset(in, limit)
	*ch = chooser{solver: ch.solver, tie: tie, cost: ch.cost[:0], best: ch.best[:0], try: ch.try[:0], keys: ch.keys[:0], order: ch.order[:0], many: true, loss: ch.loss}
	defer func() { ch.in, ch.tie, ch.ways = nil, nil, nil }()
	if !ch.sort() {
		return nil, false
	}
	ch.pick(0)
	slices.SortStableFunc(ch.ways, func(a, b Way) int { return slices.Compare(a.Key[:], b.Key[:]) })
	if n := slices.IndexFunc(ch.ways, func(w Way) bool { return w.Key[keyWorth] >= keyDeath }); n > 0 {
		ch.ways = ch.ways[:n]
	}
	return ch.ways, ch.out
}

// What is lost with one permanent, and with the payer: lossN numbers a group,
// then the energy and the life.
const (
	lossGone = iota
	lossStays
	lossN
)

func optionLoss(p *Perm, o *option) (l [lossN]int16) {
	if o.leaves {
		l[lossGone] = 1
	} else if o.c.TapUse >= 0 && p.Uses[o.c.TapUse].Stays {
		l[lossStays] = 1
	}
	return l
}

// noWorse: option a gives up no more for good than b, of permanent p.
func noWorse(p *Perm, a, b *option) bool {
	x, y := optionLoss(p, a), optionLoss(p, b)
	return x[lossGone] <= y[lossGone] && x[lossStays] <= y[lossStays]
}

// lost is what the plan so far gives up, with the groups before g decided.
func (ch *chooser) lost(g int) []int16 {
	n := lossN*len(ch.groups) + 2
	ch.loss = slices.Grow(ch.loss[:0], n)[:n]
	clear(ch.loss)
	for i := range ch.groups[:g] {
		gr := &ch.groups[i]
		p := &ch.in.Perms[gr.perms[0]]
		for k, c := range ch.count[i] {
			if c != 0 {
				l := optionLoss(p, &gr.opts[k])
				ch.loss[lossN*i+lossGone] += c * l[lossGone]
				ch.loss[lossN*i+lossStays] += c * l[lossStays]
			}
		}
	}
	ch.loss[n-2] = int16(ch.energy)
	ch.loss[n-1] = int16(ch.life + ch.damage)
	return ch.loss
}

// lossCmp: a gives up no more than b (le), and just the same (eq).
func lossCmp(a, b []int16) (le, eq bool) {
	eq = true
	for i := range a {
		if a[i] > b[i] {
			return false, false
		}
		eq = eq && a[i] == b[i]
	}
	return true, eq
}

// dearWay is dear for Ways: a way found gives up less than any plan from here.
func (ch *chooser) dearWay(g int) bool {
	if len(ch.ways) == 0 {
		return false
	}
	ch.nodes += len(ch.ways) * len(ch.groups) >> 12 // where there are many, comparing with them all takes the time of many steps
	l := ch.lost(g)
	for i := range ch.ways {
		w := &ch.ways[i]
		if le, eq := lossCmp(w.loss, l); le && (!eq || ch.over(g, &w.Key)) {
			return true
		}
	}
	return false
}

// endWay is end for Ways.
func (ch *chooser) endWay() {
	if ch.dearWay(len(ch.groups)) || !ch.leaf() {
		return
	}
	now := ch.whole()
	l := ch.lost(len(ch.groups))
	l[len(l)-1] += int16(2 * ch.lifePips)
	for i := range ch.ways {
		w := &ch.ways[i]
		if le, eq := lossCmp(w.loss, l); le && (!eq || slices.Compare(w.Key[:], now[:]) <= 0) {
			return
		}
	}
	ch.ways = slices.DeleteFunc(ch.ways, func(w Way) bool { le, _ := lossCmp(l, w.loss); return le })
	tag := make([]int, len(ch.in.Perms))
	for i := range tag {
		tag[i] = -1
	}
	for g := range ch.groups {
		for _, i := range ch.groups[g].perms {
			tag[i] = g
		}
	}
	ch.ways = append(ch.ways, Way{Plan: Plan{Perms: slices.Clone(ch.try), LifePips: ch.lifePips}, Key: now, loss: slices.Clone(l), tag: tag})
}

// Gone reports how many permanents like i the way takes off the battlefield.
func (w *Way) Gone(i int) int {
	if w.tag[i] < 0 {
		return 0
	}
	return int(w.loss[lossN*w.tag[i]+lossGone])
}

// Like reports that permanents i and j are alike to the payment.
func (w *Way) Like(i, j int) bool { return i == j || w.tag[i] >= 0 && w.tag[i] == w.tag[j] }

// Costly reports how many permanents like i the way uses at a price (Use.Costly) other than losing them.
func (w *Way) Costly(in *Instance, i int) (n int) {
	for j := range w.Plan.Perms {
		if w.Like(i, j) && w.Plan.Perms[j].Costly(&in.Perms[j]) {
			n++
		}
	}
	return n
}

// Costly: the use gives up more than a tap.
func (u *Use) Costly() bool { return u.Gone || u.Victim != 0 || u.priced() }

func (u *Use) priced() bool { return u.Life|u.Damage|u.Energy != 0 || u.Stays }

// Spent is the energy and the life the way takes, the cost's own included.
func (w *Way) Spent() (energy, life int) {
	n := len(w.loss)
	return int(w.loss[n-2]), int(w.loss[n-1])
}

// Gone reports whether the choice takes permanent p off the battlefield.
func (c *Choice) Gone(p *Perm) bool {
	return c.Leaves != 0 || c.GoneUse >= 0 || c.TapUse >= 0 && p.Uses[c.TapUse].Gone
}

// Costly reports whether the choice uses permanent p at a price (energy, life, its own untapping) other than losing it.
func (c *Choice) Costly(p *Perm) bool {
	if c.TapUse >= 0 && p.Uses[c.TapUse].priced() || c.GoneUse >= 0 && p.Uses[c.GoneUse].priced() {
		return true
	}
	for u, k := range c.Free {
		if k > 0 && p.Uses[u].priced() {
			return true
		}
	}
	return false
}

// Alike reports that permanents i and j can take each other's place in any plan.
func Alike(in *Instance, i, j int) bool {
	return samePerm(&in.Perms[i], &in.Perms[j]) && sameOwed(in, i, j)
}
