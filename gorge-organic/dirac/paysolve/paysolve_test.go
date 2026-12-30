package paysolve

import (
	"math/rand"
	"testing"
)

const (
	creature Class = 1 << iota
	artifact
)

func land(m Mask) Perm { return Perm{Uses: []Use{{Tap: true, N: 1, Mana: m}}} }

// The board on which the engine's window offered Ulalek, Fused Atrocity
// and always took it back (27 Dec 2026): the two-colour land has to give
// red, not blue.
func TestUlalek(t *testing.T) {
	sage := Perm{Class: creature, Uses: []Use{{Tap: true, N: 1, Mana: C}}}
	in := &Instance{
		Perms: []Perm{land(G), land(B), sage, land(U | R), land(U)},
		Cost:  Cost{Hybrid: []Mask{C | W, C | U, C | B, C | R, C | G}},
	}
	if _, ok := Solve(in); !ok {
		t.Fatal("Ulalek is payable")
	}
	in.Perms[3] = land(U | G)
	if _, ok := Solve(in); ok {
		t.Fatal("no source for the {C/R} or {C/W} symbol")
	}
}

// Expel the Unworthy ({1}{W}) with Path of Annihilation and one Eldrazi
// Spawn: tap the Spawn for {W}, then sacrifice it for {C}.
func TestSpawnTwice(t *testing.T) {
	spawn := Perm{Class: creature, Uses: []Use{
		{Tap: true, N: 1, Mana: AnyColour}, // Path of Annihilation's grant
		{Gone: true, N: 1, Mana: C},
	}}
	in := &Instance{Perms: []Perm{spawn}, Cost: Cost{Generic: 1}}
	in.Cost.Pips[0] = 1
	p, ok := Solve(in)
	if !ok || p.Perms[0].TapUse != 0 || p.Perms[0].GoneUse != 1 {
		t.Fatalf("one Spawn pays {1}{W}: %v %+v", ok, p)
	}
	in.Cost.Generic = 2
	if _, ok := Solve(in); ok {
		t.Fatal("one Spawn gives two mana at most")
	}
}

// One creature cannot be sacrificed to emerge and to Phyrexian Tower, and
// a creature tapped for convoke is still there when the Tower is used.
func TestTower(t *testing.T) {
	tower := Perm{Uses: []Use{
		{Tap: true, N: 1, Mana: C},
		{Tap: true, Victim: creature, N: 2, Mana: B},
	}}
	bear := Perm{Class: creature}
	in := &Instance{
		Perms: []Perm{tower, bear},
		Cost:  Cost{Roles: []Role{{creature, CostStep}}},
	}
	in.Cost.Pips[2] = 2
	if _, ok := Solve(in); ok {
		t.Fatal("one creature pays emerge and the Tower")
	}
	in.Perms = append(in.Perms, bear)
	if _, ok := Solve(in); !ok {
		t.Fatal("two creatures: one for emerge, one for the Tower")
	}
	// convoke: the creature's tap pays {1} as the cost is paid, after the
	// Tower's sacrifice, so one creature cannot do both
	conv := Perm{Class: creature, Uses: []Use{{Tap: true, N: 1, Phase: CostStep}}}
	in = &Instance{Perms: []Perm{tower, conv}, Cost: Cost{Generic: 1}}
	in.Cost.Pips[2] = 2
	if _, ok := Solve(in); ok {
		t.Fatal("convoke tap after the Tower's sacrifice")
	}
	// but a mana creature taps first and is then sacrificed
	elf := Perm{Class: creature, Uses: []Use{{Tap: true, N: 1, Mana: G}}}
	in.Perms[1] = elf
	if _, ok := Solve(in); !ok {
		t.Fatal("tap the elf for mana, then sacrifice it to the Tower")
	}
}

func TestPhyrexianAndLife(t *testing.T) {
	in := &Instance{Perms: []Perm{land(G)}, Cost: Cost{Generic: 1, Phyrexian: []Mask{B, B}}, Life: 3}
	if _, ok := Solve(in); ok {
		t.Fatal("3 life pays one symbol only")
	}
	in.Life = 4
	if p, ok := Solve(in); !ok || p.LifePips != 2 {
		t.Fatal("4 life pays both symbols")
	}
}

func TestRestrictedAndX(t *testing.T) {
	// two lands and a source whose mana pays X only
	xonly := Perm{Uses: []Use{{Tap: true, N: 2, Mana: C, Only: PayX}}}
	in := &Instance{Perms: []Perm{land(R), land(R), xonly}}
	in.Cost.Pips[3] = 1
	if x := MaxX(in, 1, 10); x != 3 {
		t.Fatalf("X = %d, want 3", x)
	}
	in.Cost.Generic = 2
	if x := MaxX(in, 1, 10); x != -1 {
		t.Fatalf("X = %d, want none: the restricted mana cannot pay {2}", x)
	}
}

// The solver must agree with the slow reference (reference_test.go).
var kindsOfPerm = []Perm{
	land(W), land(U), land(U | R), land(G | W), land(C),
	{Class: creature, Uses: []Use{{Tap: true, N: 1, Mana: G}}},
	{Class: creature, Uses: []Use{{Tap: true, N: 1, Mana: AnyColour}, {Gone: true, N: 1, Mana: C}}},
	{Class: artifact, Uses: []Use{{Tap: true, Gone: true, N: 1, Mana: AnyColour}}},
	{Uses: []Use{{Tap: true, N: 1, Mana: C}, {Tap: true, Victim: creature, N: 2, Mana: B}}},
	{Class: creature, Uses: []Use{{Tap: true, N: 1, Phase: CostStep}}},
	{Class: creature | artifact},
	{Uses: []Use{{Tap: true, N: 1, Mana: C}, {Tap: true, Life: 1, N: 1, Mana: B | R}}},
	{Uses: []Use{{Energy: 1, N: 1, Mana: AnyColour, Repeat: 2}}},
	{Uses: []Use{{Tap: true, N: 1, Mana: R}, {Tap: true, N: 2, Mana: R, Fee: []Mask{R}}}},    // Arena of Glory
	{Uses: []Use{{Tap: true, N: 1, Mana: R, Damage: 1}}},                                     // Barbarian Ring
	{Class: creature, Uses: []Use{{Tap: true, N: 1, Mana: G}, {Tap: true, N: 4, Mana: G}}},   // Fanatic of Rhonas
	{Uses: []Use{{Tap: true, N: 1, Mana: C}, {Tap: true, Energy: 1, N: 1, Mana: AnyColour}}}, // Solar Transformer
	{Uses: []Use{{Tap: true, Each: W | G}}},                                                  // Bloom Tender
	{Uses: []Use{{Tap: true, N: 2, Mana: C, Only: PayX}}},
	{Uses: []Use{{Tap: true, N: 1, Mana: AnyColour, Only: NotFee}}}, // Clement's Frogs
}

// randomInstance is a small board of the kinds below and a cost.
func randomInstance(rng *rand.Rand) *Instance {
	kinds := kindsOfPerm
	in := &Instance{Life: rng.Intn(5), Energy: rng.Intn(3)}
	if rng.Intn(4) == 0 {
		in.Held[rng.Intn(6)] = uint8(1 + rng.Intn(2))
	}
	for k := rng.Intn(9); k > 0; k-- {
		in.Perms = append(in.Perms, kinds[rng.Intn(len(kinds))])
	}
	for k := rng.Intn(4); k > 0; k-- {
		in.Cost.Pips[rng.Intn(6)]++
	}
	in.Cost.Generic = uint8(rng.Intn(4))
	if rng.Intn(4) == 0 {
		in.Cost.Hybrid = append(in.Cost.Hybrid, Mask(1<<rng.Intn(5)|1<<rng.Intn(6)))
	}
	if rng.Intn(4) == 0 {
		in.Cost.Phyrexian = append(in.Cost.Phyrexian, B)
	}
	if rng.Intn(5) == 0 {
		in.Cost.Roles = append(in.Cost.Roles, Role{[]Class{creature, artifact}[rng.Intn(2)], CostStep})
	}
	if rng.Intn(3) == 0 {
		in.Owed = make([]Owed, len(in.Perms))
		for i := range in.Owed {
			if rng.Intn(3) == 0 {
				in.Owed[i] = Owed{Tap: rng.Intn(2) == 0, Gone: rng.Intn(2) == 0}
			}
		}
	}
	if rng.Intn(4) == 0 {
		in.Cost.Life = uint8(rng.Intn(3))
	}
	if rng.Intn(4) == 0 {
		in.Cost.Free = uint8(rng.Intn(3))
	}
	if in.Cost.Generic > 0 && rng.Intn(3) == 0 {
		in.Cost.X = uint8(rng.Intn(int(in.Cost.Generic) + 1))
	}
	return in
}

func TestAgreesWithReference(t *testing.T) {
	rng := rand.New(rand.NewSource(1))
	yes, nodes, nodesExact := 0, 0, 0
	const n = 20000
	for it := 0; it < n; it++ {
		in := randomInstance(rng)
		a, b := solver{in: in}, newSolver(in, true)
		a.prepare()
		ga, gb := a.walk(0), b.walk(0)
		if ga != gb {
			t.Fatalf("instance %d: solver %v, reference %v: %+v", it, ga, gb, in)
		}
		if ga {
			yes++
		}
		nodes += a.nodes
		nodesExact += b.Nodes
	}
	t.Logf("%d instances, %d payable; search nodes per instance: %.1f, the reference %.1f", n, yes, float64(nodes)/n, float64(nodesExact)/n)
}

func BenchmarkSolve(b *testing.B) {
	// 8 lands of 4 kinds, a Tower, two Spawns beside Path, a Treasure; a cost that is one short
	spawn := Perm{Class: creature, Uses: []Use{{Tap: true, N: 1, Mana: AnyColour}, {Gone: true, N: 1, Mana: C}}}
	in := &Instance{Perms: []Perm{
		land(G), land(G), land(G), land(B), land(B), land(U | R), land(U), land(U),
		{Uses: []Use{{Tap: true, N: 1, Mana: C}, {Tap: true, Victim: creature, N: 2, Mana: B}}},
		spawn, spawn,
		{Class: artifact, Uses: []Use{{Tap: true, Gone: true, N: 1, Mana: AnyColour}}},
	}}
	in.Cost.Pips[0] = 3
	in.Cost.Pips[3] = 2
	in.Cost.Generic = 10
	for i := 0; i < b.N; i++ {
		if _, ok := Solve(in); ok {
			b.Fatal("not payable")
		}
	}
}

// A Board asked about one cost after another answers as a fresh search does.
func TestBoardAgreesWithSolve(t *testing.T) {
	rng := rand.New(rand.NewSource(2))
	kinds := []Perm{
		land(W), land(U | R), land(C),
		{Class: creature, Uses: []Use{{Tap: true, N: 1, Mana: AnyColour}, {Gone: true, N: 1, Mana: C}}},
		{Class: artifact, Uses: []Use{{Tap: true, Gone: true, N: 1, Mana: AnyColour}}},
		{Uses: []Use{{Tap: true, N: 1, Mana: C}, {Tap: true, Victim: creature, N: 2, Mana: B}}},
		{Class: creature},
		{Uses: []Use{{Tap: true, N: 1, Mana: C}, {Tap: true, Life: 1, N: 1, Mana: B | R}}},
		{Uses: []Use{{Energy: 1, N: 1, Mana: AnyColour, Repeat: 2}}},
		{Uses: []Use{{Tap: true, N: 1, Mana: R}, {Tap: true, N: 2, Mana: R, Fee: []Mask{R}}}},
		{Uses: []Use{{Tap: true, N: 1, Mana: R, Damage: 1}}},
		{Uses: []Use{{Tap: true, N: 2, Mana: C, Only: PayX}}},
		{Uses: []Use{{Tap: true, N: 1, Mana: AnyColour, Only: NotFee}}}, // Clement's Frogs
	}
	yes, asked := 0, 0
	for it := 0; it < 1000; it++ {
		in := &Instance{Life: rng.Intn(5), Energy: rng.Intn(3)}
		if rng.Intn(4) == 0 {
			in.Held[rng.Intn(6)] = uint8(1 + rng.Intn(2))
		}
		for k := rng.Intn(9); k > 0; k-- {
			in.Perms = append(in.Perms, kinds[rng.Intn(len(kinds))])
		}
		in.Pool[rng.Intn(6)] = uint8(rng.Intn(2))
		b := NewBoard(in)
		for q := 0; q < 20; q++ {
			c := Cost{Generic: uint8(rng.Intn(5)), Energy: uint8(rng.Intn(2)), Free: uint8(rng.Intn(2))}
			for k := rng.Intn(4); k > 0; k-- {
				c.Pips[rng.Intn(6)]++
			}
			if rng.Intn(4) == 0 {
				c.Hybrid = []Mask{W | B}
			}
			c.X = uint8(rng.Intn(int(c.Generic) + 1))
			in.Cost, in.Owed = c, nil
			_, want := Solve(in)
			if got, _ := b.Pays(&c, 0); got != want {
				t.Fatalf("board %d, cost %+v: %v, a fresh search %v: %+v", it, c, got, want, in)
			}
			asked++
			if want {
				yes++
			}
			for i := range in.Perms {
				if b.Idle(i) {
					in.Owed = make([]Owed, len(in.Perms))
					in.Owed[i] = Owed{Tap: true, Gone: true}
					if _, ok := Solve(in); ok != want {
						t.Fatalf("board %d: permanent %d is not idle: %+v", it, i, in)
					}
				}
			}
		}
	}
	t.Logf("%d costs, %d payable", asked, yes)
}

// TestTapsUnderARider: mana of any type pays Ridden pips, a creature tapped for convoke only those of its colour.
func TestTapsUnderARider(t *testing.T) {
	tap := func(m Mask) Perm {
		return Perm{Uses: []Use{{Tap: true, Phase: CostStep, N: 1, Mana: m, Only: TapPays(m)}}}
	}
	land := func(m Mask) Perm { return Perm{Uses: []Use{{Tap: true, N: 1, Mana: m}}} }
	overrun := Cost{Generic: 2, Ridden: [5]uint8{0, 0, 0, 0, 3}} // {2}{G}{G}{G}
	for _, tc := range []struct {
		name  string
		perms []Perm
		want  bool
	}{
		{"lands of any colour", []Perm{land(W), land(U), land(B), land(R), land(C)}, true},
		{"two creatures for the generic part", []Perm{land(W), land(U), land(B), tap(R), tap(0)}, true},
		{"three creatures, none green", []Perm{land(W), land(U), tap(B), tap(R), tap(0)}, false},
		{"one of them green", []Perm{land(W), land(U), tap(G), tap(R), tap(0)}, true},
		{"five green ones", []Perm{tap(G), tap(G), tap(G | W), tap(G), tap(G)}, true},
		{"four units", []Perm{land(W), land(U), land(B), tap(G)}, false},
	} {
		in := &Instance{Perms: tc.perms, Cost: overrun, Life: 20}
		if ok, _ := PaysWithin(in, 0); ok != tc.want {
			t.Errorf("%s: pays %v, want %v", tc.name, ok, tc.want)
		}
		if plan, _, ok, _ := Best(in, 0, func([]Choice) [3]int { return [3]int{} }); ok != tc.want {
			t.Errorf("%s: Best %v, want %v", tc.name, ok, tc.want)
		} else if ok {
			if _, ok := Steps(in, &plan); !ok {
				t.Errorf("%s: no Steps for %v", tc.name, plan)
			}
		}
	}
}

// TestTapsUnderARiderAreQuick: creatures of many colours that can't pay the pips are no choice each.
func TestTapsUnderARiderAreQuick(t *testing.T) {
	in := &Instance{Cost: Cost{Generic: 2, Ridden: [5]uint8{0, 0, 0, 0, 3}}, Life: 20}
	for i := range 20 {
		m := Mask(i % 16) // not green
		in.Perms = append(in.Perms, Perm{Uses: []Use{{Tap: true, Phase: CostStep, N: 1, Mana: m, Only: TapPays(m)}}})
	}
	if ok, out := PaysWithin(in, 1000); ok || out {
		t.Errorf("pays %v, out of steps %v", ok, out)
	}
}
