package paysolve

import (
	"fmt"
	"math/rand"
	"slices"
	"testing"
)

// planLoss is what a plan gives up for good, read from the plan alone: by group of like permanents those gone and those that stay
// tapped, then the energy and the life.
func planLoss(in *Instance, p *Plan) []int16 {
	n := len(in.Perms)
	l := make([]int16, 2*n+2)
	l[2*n], l[2*n+1] = int16(in.Cost.Energy), int16(int(in.Cost.Life)+2*p.LifePips)
	for i := range p.Perms {
		g := slices.IndexFunc(in.Perms, func(q Perm) bool { return samePerm(&q, &in.Perms[i]) })
		for !sameOwed(in, g, i) || !samePerm(&in.Perms[g], &in.Perms[i]) {
			g++
		}
		gone, stays := p.Perms[i].Leaves != 0, false
		for _, u := range planUses(&in.Perms[i], &p.Perms[i]) {
			gone, stays = gone || u.Gone, stays || u.Tap && u.Stays
			l[2*n] += int16(u.Energy)
			l[2*n+1] += int16(u.Life) + int16(u.Damage)
		}
		if gone {
			l[2*g]++
		} else if stays {
			l[2*g+1]++
		}
	}
	return l
}

// TestWays: Ways names each thing a payment can give up that no other payment undercuts, once, with the least Key there is for it; the
// reference goes through every plan.
func TestWays(t *testing.T) {
	rng := rand.New(rand.NewSource(5))
	several := 0
	for it := range 8000 {
		in := randomInstance(rng)
		in.Perms = in.Perms[:min(len(in.Perms), 6)]
		if in.Owed != nil {
			in.Owed = in.Owed[:len(in.Perms)]
		}
		stays := false
		for i := range in.Perms {
			p := &in.Perms[i]
			p.Uses = slices.Clone(p.Uses)
			p.Tapped = p.Class&creature != 0
			p.Worth = uint8(10 + 10*rng.Intn(3))
			for j := range p.Uses {
				u := &p.Uses[j]
				u.Worth = 3*(u.Life+u.Damage) + 2*u.Energy
				if u.Stays = u.Tap && rng.Intn(12) == 0; u.Stays {
					u.Worth += 25
					stays = true
				}
			}
		}
		type end struct {
			loss []int16
			key  Key
		}
		var ends []end
		ref := newSolver(in, true)
		ref.each = func(p *Plan) {
			l, k := planLoss(in, p), planKey(in, p)
			for _, e := range ends {
				if le, eq := lossCmp(e.loss, l); le && (!eq || slices.Compare(e.key[:], k[:]) <= 0) {
					return
				}
			}
			ends = slices.DeleteFunc(ends, func(e end) bool { le, _ := lossCmp(l, e.loss); return le })
			ends = append(ends, end{l, k})
		}
		ref.walk(0)
		if slices.ContainsFunc(ends, func(e end) bool { return e.key[keyWorth] < keyDeath }) {
			ends = slices.DeleteFunc(ends, func(e end) bool { return e.key[keyWorth] >= keyDeath })
		}
		ways, out := Ways(in, 0, nil)
		var want, got []string
		for _, e := range ends {
			want = append(want, fmt.Sprint(e.loss, e.key))
		}
		for i := range ways {
			w := &ways[i]
			got = append(got, fmt.Sprint(planLoss(in, &w.Plan), planKey(in, &w.Plan)))
			if planKey(in, &w.Plan) != w.Key {
				t.Fatalf("instance %d: key %v of a plan of %v", it, w.Key, planKey(in, &w.Plan))
			}
			for j := range in.Perms {
				if n := planLoss(in, &w.Plan)[2*j]; n > 0 && int(n) != w.Gone(j) {
					t.Fatalf("instance %d: %d like permanent %d gone, want %d", it, w.Gone(j), j, n)
				}
			}
			if _, ok := Steps(in, &w.Plan); !ok {
				t.Fatalf("instance %d: %+v is not carried out", it, w.Plan)
			}
		}
		slices.Sort(want)
		slices.Sort(got)
		if out || !slices.Equal(want, got) {
			t.Fatalf("instance %d: Ways %v, the reference %v: %+v", it, got, want, in)
		}
		if len(ways) > 0 && len(in.Cost.Phyrexian) == 0 && !stays {
			// (Key does not count a symbol's life, which the engine settles before, and counts Stays for a permanent that then goes)
			if _, key, _, _ := Best(in, 0, nil); key != ways[0].Key {
				t.Fatalf("instance %d: the first way has key %v, Best %v", it, ways[0].Key, key)
			}
		}
		if len(ways) > 1 {
			several++
		}
	}
	if several < 200 {
		t.Errorf("only %d of 8000 had a choice", several)
	}
	t.Logf("%d of 8000 had a choice", several)
}
