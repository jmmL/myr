package paysolve

import (
	"slices"
	"testing"
)

// TestHugeBoards: counts of permanents, of mana and of fees past what a byte holds.
func TestHugeBoards(t *testing.T) {
	some := func(n int, ps ...Perm) (r []Perm) { // n of each, by turns
		for range n {
			r = append(r, ps...)
		}
		return r
	}
	taps := func(n uint8, m Mask, fee ...Mask) Perm {
		return Perm{Uses: []Use{{Tap: true, N: n, Mana: m, Fee: fee}}}
	}
	victim, tower := Perm{Class: 1, Worth: 20}, Perm{Uses: []Use{{Tap: true, N: 2, Mana: B, Victim: 1}}}
	land, prism, ring := taps(1, G), taps(2, C, AnyType), taps(3, C)
	for _, tc := range []struct {
		name  string
		perms []Perm
		cost  Cost
		ok    bool
	}{
		{"140 abilities with a fee, all used", append(some(140, prism), land), Cost{Generic: 141}, true},
		{"one unit more than 140 give", append(some(140, prism), land), Cost{Generic: 142}, false},
		{"240 abilities with a fee, all used", append(some(240, prism), land), Cost{Generic: 241}, true},
		{"260 mana of a type", some(130, taps(2, G)), Cost{Pips: [6]uint8{4: 200}}, true},
		{"256 mana of a type", some(128, taps(2, G)), Cost{Pips: [6]uint8{4: 1}}, true},
		{"300 mana with a fee beside", append(some(5, taps(60, G)), prism), Cost{Pips: [6]uint8{4: 200}}, true},
		{"130 sacrifices", append(some(130, tower), some(130, victim)...), Cost{Pips: [6]uint8{2: 250}}, true},
		{"130 sacrifices and 129 to sacrifice", append(some(130, tower), some(124, victim)...), Cost{Pips: [6]uint8{2: 250}}, false},
		// 15 lands' {W} makes {U}{U} each, and that {W}{W}: every first kind goes before the second, which is not how they lie
		{"two kinds of fee, mixed up", slices.Concat(some(15, taps(1, W)), some(1, taps(2, U, W)), some(15, taps(2, W, U)), some(14, taps(2, U, W))),
			Cost{Pips: [6]uint8{0: 30}}, true},
		{"40,000 mana of a type", some(200, taps(200, G)), Cost{Pips: [6]uint8{4: 3}}, true},
		{"rings", some(80, ring), Cost{Generic: 240}, true},
	} {
		in := &Instance{Perms: tc.perms, Cost: tc.cost, Life: 20}
		const limit = 200000
		plan, ok, _ := SolveWithin(in, limit)
		if ok != tc.ok {
			t.Errorf("%s: solved %v, want %v", tc.name, ok, tc.ok)
		}
		if !ok {
			continue
		}
		if _, ok := Steps(in, &plan); !ok {
			t.Errorf("%s: SolveWithin's plan can't be carried out", tc.name)
		}
		if plan, _, ok, _ = Best(in, limit, nil); !ok {
			t.Errorf("%s: Best finds none", tc.name)
		} else if acts, ok := Steps(in, &plan); !ok || !carriesOut(in, &plan, acts) {
			t.Errorf("%s: Best's plan can't be carried out", tc.name)
		}
	}
}

// TestHugeWays: where unlike permanents give thousands of ways, the search ends by its step limit.
func TestHugeWays(t *testing.T) {
	in := &Instance{Cost: Cost{Generic: 5}, Life: 20}
	for i := range 20 {
		in.Perms = append(in.Perms, Perm{Apart: uint32(i + 1), Uses: []Use{{Gone: true, N: 1, Mana: C}}})
	}
	if ways, out := Ways(in, 200000, nil); !out || len(ways) > 5000 {
		t.Errorf("%d ways, out %v: comparing the 15,504 took 12 s", len(ways), out)
	}
	in.Perms = in.Perms[:12]
	if ways, out := Ways(in, 200000, nil); out || len(ways) != 792 {
		t.Errorf("12 permanents: %d ways, out %v, want 792", len(ways), out)
	}
}

// TestStepsOrder: each of nine permanents makes {W}{W} for {U} or, not lost, {U}{U} for {W}. Best counts the second way first, so
// Steps has to pay its fees first.
func TestStepsOrder(t *testing.T) {
	in := &Instance{Cost: Cost{Pips: [6]uint8{0: 12}}, Life: 20}
	for range 3 {
		in.Perms = append(in.Perms, Perm{Uses: []Use{{Tap: true, N: 1, Mana: W}}})
	}
	for range 9 {
		in.Perms = append(in.Perms, Perm{Worth: 10, Uses: []Use{
			{Tap: true, Gone: true, N: 2, Mana: W, Fee: []Mask{U}}, {Tap: true, N: 2, Mana: U, Fee: []Mask{W}}}})
	}
	plan, _, ok, _ := Best(in, 0, nil)
	if !ok {
		t.Fatal("no payment")
	}
	if acts, ok := Steps(in, &plan); !ok || !carriesOut(in, &plan, acts) {
		t.Errorf("%+v is not carried out", plan)
	}
}
