package paysolve

import (
	"math/rand"
	"slices"
	"testing"
)

// planKey is Best's key of a plan, read from the plan alone.
func planKey(in *Instance, p *Plan) (k Key) {
	for _, n := range in.Pool {
		k[keyOver] += int(n)
	}
	for _, n := range in.Held {
		k[keyOver] += int(n)
	}
	for i := range p.Perms {
		c, pm := &p.Perms[i], &in.Perms[i]
		var used []int
		if c.TapUse >= 0 {
			used = append(used, int(c.TapUse))
		}
		if c.GoneUse >= 0 {
			used = append(used, int(c.GoneUse))
		}
		for u, n := range c.Free {
			for ; n > 0; n-- {
				used = append(used, u)
			}
		}
		for _, j := range used {
			u := &pm.Uses[j]
			k[keyWorth] += int(u.Worth)
			if u.Gone {
				k[keyWorth] += int(pm.Worth)
			}
			if u.Tap && pm.Tapped {
				k[keyTapped]++
			}
			k[keySpent]++
			if u.Each == 0 {
				k[keyOver] += int(u.N)
				continue
			}
			for t := W; t <= C; t <<= 1 {
				if u.Each&t != 0 {
					k[keyOver] += int(max(u.N, 1))
				}
			}
		}
		if c.Leaves != 0 {
			k[keyWorth] += int(pm.Worth)
		}
	}
	hurt := int(in.Cost.Life) + 2*p.LifePips
	for i := range p.Perms {
		for _, u := range planUses(&in.Perms[i], &p.Perms[i]) {
			hurt += int(u.Life) + int(u.Damage)
		}
	}
	if hurt > 0 && hurt >= in.Life {
		k[keyWorth] += keyDeath
	}
	return k
}

// TestBest: Best finds a plan when there is one, no plan is cheaper, and Steps
// carries it out: every fee is there when it is owed, and what floats at the
// end pays the cost.
func TestBest(t *testing.T) {
	rng := rand.New(rand.NewSource(3))
	paid := 0
	for it := 0; it < 8000; it++ {
		in := randomInstance(rng)
		in.Perms = in.Perms[:min(len(in.Perms), 6)]
		if in.Owed != nil {
			in.Owed = in.Owed[:len(in.Perms)]
		}
		for i := range in.Perms {
			p := &in.Perms[i]
			p.Uses = slices.Clone(p.Uses)
			p.Tapped = p.Class&creature != 0
			if p.Class != 0 {
				p.Worth = uint8(10 * rng.Intn(3))
			}
			for j := range p.Uses {
				p.Uses[j].Worth = 3*(p.Uses[j].Life+p.Uses[j].Damage) + 2*p.Uses[j].Energy
			}
		}
		plan, key, ok, out := Best(in, 0, nil)
		ref := newSolver(in, true)
		var least *Key
		ref.each = func(p *Plan) {
			if k := planKey(in, p); least == nil || slices.Compare(k[:], least[:]) < 0 {
				least = &k
			}
		}
		ref.walk(0)
		if out || ok != (least != nil) || ok && (key != *least || planKey(in, &plan) != key) {
			t.Fatalf("instance %d: Best %v %v %v, the reference %v: %+v", it, ok, key, planKey(in, &plan), least, in)
		}
		if !ok {
			continue
		}
		paid++
		limited := false
		for i := range in.Perms {
			for _, u := range in.Perms[i].Uses {
				limited = limited || u.Only != 0
			}
		}
		if acts, ok := Steps(in, &plan); !ok || !limited && !carriesOut(in, &plan, acts) {
			t.Fatalf("instance %d: %+v is not carried out by %v %+v", it, plan, ok, acts)
		}
	}
	t.Logf("%d of 8000 payable", paid)
}

func carriesOut(in *Instance, plan *Plan, acts []Act) bool {
	pool, cost := in.Pool, in.Cost
	for _, a := range acts {
		u := &in.Perms[a.Perm].Uses[a.Use]
		if len(a.Pays) != len(u.Fee) {
			return false
		}
		for i, m := range a.Pays {
			t := bitOf(Class(m))
			if m&u.Fee[i] == 0 || pool[t] == 0 {
				return false
			}
			pool[t]--
		}
		switch {
		case u.Each != 0:
			for t := range pool {
				if u.Each>>t&1 != 0 {
					pool[t] += max(u.N, 1)
				}
			}
		case u.Mana == 0:
			cost.Generic -= min(u.N, cost.Generic)
		default:
			if a.Gives&u.Mana == 0 || a.Gives&(a.Gives-1) != 0 {
				return false
			}
			pool[bitOf(Class(a.Gives))] += u.N
		}
	}
	cost.Phyrexian = cost.Phyrexian[plan.LifePips:]
	cost.Life, cost.Energy, cost.Roles, cost.X = 0, 0, nil, 0
	_, ok := refSolve(&Instance{Cost: cost, Pool: pool, Held: in.Held, Life: 0})
	return ok
}

// planUses is the uses of permanent p that c takes.
func planUses(p *Perm, c *Choice) (us []*Use) {
	for _, i := range []int16{c.TapUse, c.GoneUse} {
		if i >= 0 {
			us = append(us, &p.Uses[i])
		}
	}
	for i, n := range c.Free {
		for ; n > 0; n-- {
			us = append(us, &p.Uses[i])
		}
	}
	return us
}
