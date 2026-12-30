package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// openBoard is seat 0's 7/7 blocked by a 2/2, two 3/3s and two 0/9s, up to its
// damage. That is 330 splits.
func openBoard(t *testing.T, open uint8, atk CardID) (*scen, Obj, []Obj) {
	t.Helper()
	sc := divisionBoard(t)
	sc.s.divO = open
	a := sc.perm(atk, 0)
	bs := []Obj{sc.perm(dfBear, 1), sc.perm(dfThree, 1), sc.perm(dfThree, 1), sc.perm(dfWall, 1), sc.perm(dfWall, 1)}
	blockAll(t, sc, a, bs...)
	return sc, a, bs
}

// toDamage passes until the pending decision is a division or combat is over.
func toDamage(t *testing.T, sc *scen) Decision {
	t.Helper()
	for range 40 {
		d := sc.s.Step()
		if d.Kind == DkChoose && d.Sub == ChDivide || sc.s.step > kop.StepDamage {
			return d
		}
		sc.s.Apply(d.Options[0])
	}
	t.Fatal("no combat damage")
	return Decision{}
}

func damageOn(sc *scen, bs []Obj) (out []int) {
	for _, b := range bs {
		if sc.s.objs[b].zone != kop.ZoneBattlefield {
			out = append(out, -1) // died
			continue
		}
		out = append(out, int(sc.s.perms[sc.s.objs[b].slot].damage))
	}
	return out
}

// For a bot (AutoTrample) nothing is asked, as before; a person's seat is asked,
// and its one option is the same assignment.
func TestOpenDivideOneOptionIsTheKernelsOwnAssignment(t *testing.T) {
	for _, atk := range []CardID{dfWurm, dfTwins} { // trample, and not
		var got [2][]int
		var life [2]int
		for i, open := range []uint8{divAuto, divAuto | 1} {
			sc, _, bs := openBoard(t, open, atk)
			d := toDamage(t, sc)
			if asked := d.Sub == ChDivide && d.Kind == DkChoose; asked != (i == 1) {
				t.Fatalf("open %b: asked %v", open, asked)
			}
			if i == 1 {
				if d.N != 1 || d.Player != 0 || !sc.s.FeatDivisionOpen() {
					t.Fatalf("%d options for player %d", d.N, d.Player)
				}
				sc.s.Apply(d.Options[0])
				toDamage(t, sc)
			}
			got[i], life[i] = damageOn(sc, bs), sc.s.Life(1)
		}
		if !slices.Equal(got[0], got[1]) || life[0] != life[1] {
			t.Fatalf("unasked %v life %d, asked %v life %d", got[0], life[0], got[1], life[1])
		}
	}
}

func TestOpenDivideDealsTheSharesGiven(t *testing.T) {
	sc, _, bs := openBoard(t, 1, dfWurm)
	toDamage(t, sc)
	for _, bad := range [][]int{{7, 0, 0, 0}, {7, 0, 0, 0, 1}, {-1, 8, 0, 0, 0}, {2, 0, 0, 0, 0}, {0, 3, 3, 0, 0}} {
		if _, err := sc.s.SetDivision(bad); err == nil {
			t.Errorf("%v was taken", bad)
		}
	}
	a, err := sc.s.SetDivision([]int{0, 3, 3, 1, 0})
	if err != nil {
		t.Fatal(err)
	}
	sc.s.Apply(a)
	toDamage(t, sc)
	if got, want := damageOn(sc, bs), []int{0, -1, -1, 1, 0}; !slices.Equal(got, want) {
		t.Fatalf("damage %v, want %v", got, want)
	}
}

// Lethal to all four small blockers leaves an excess that may trample over.
func TestOpenDivideTramplesPastLethal(t *testing.T) {
	sc := divisionBoard(t)
	sc.s.divO = 1
	w := sc.perm(dfWurm, 0)
	bs := []Obj{sc.perm(dfThree, 1), sc.perm(dfThree, 1), sc.perm(dfThree, 1), sc.perm(dfThree, 1)}
	for _, b := range bs {
		sc.s.perms[sc.slot(b)].damage = 2
	}
	blockAll(t, sc, w, bs...)
	toDamage(t, sc)
	life := sc.s.Life(1)
	a, err := sc.s.SetDivision([]int{1, 1, 2, 1})
	if err != nil {
		t.Fatal(err)
	}
	sc.s.Apply(a)
	toDamage(t, sc)
	if got := damageOn(sc, bs); !slices.Equal(got, []int{-1, -1, -1, -1}) || sc.s.Life(1) != life-2 {
		t.Fatalf("damage %v, life %d from %d", got, sc.s.Life(1), life)
	}
}

// A blocker of two attackers with too much power to list: its controller is asked.
func TestOpenDivideBlockerOfTwoAttackers(t *testing.T) {
	for _, open := range []uint8{divAuto, divAuto | 1, divAuto | 2} { // only the blocker's controller, seat 1, counts
		sc := divisionBoard(t)
		sc.s.divO = open
		a1, a2 := sc.perm(dfWall, 0), sc.perm(dfWall, 0)
		tw := sc.perm(dfTwins, 1)
		sc.s.perms[sc.slot(tw)].p1 = 125 // 132 power: 133 splits
		xbAttack(t, sc, a1, a2)
		sc.do(t, AkBlock, TCode(tw), TCode(a1))
		sc.do(t, AkBlock, TCode(tw), TCode(a2))
		sc.do(t, AkDone, scAny, scAny)
		d := toDamage(t, sc)
		if asked := d.Sub == ChDivide && d.Kind == DkChoose; asked != (open == divAuto|2) {
			t.Fatalf("open %b: asked %v", open, asked)
		}
		if open != divAuto|2 {
			continue
		}
		if d.Player != 1 {
			t.Fatalf("asked of player %d", d.Player)
		}
		a, err := sc.s.SetDivision([]int{3, 129})
		if err != nil {
			t.Fatal(err)
		}
		sc.s.Apply(a)
		toDamage(t, sc)
		if got := damageOn(sc, []Obj{a1, a2}); !slices.Equal(got, []int{3, -1}) {
			t.Fatalf("damage %v", got)
		}
	}
}

// A search's copy of a position with an open division pending takes the
// kernel's assignment in place, and plays on as if it had never been asked.
func TestOpenDivideClearedCopyPlaysAsBefore(t *testing.T) {
	var hash [2]uint64
	for i, open := range []uint8{divAuto, divAuto | 1} {
		sc := divisionBoard(t)
		sc.s.divO = open
		w := sc.perm(dfWurm, 0)
		var bs []Obj
		for _, c := range []CardID{dfBear, dfThree, dfThree, dfWall, dfWall} {
			bs = append(bs, sc.perm(c, 1))
		}
		blockAll(t, sc, w, bs...)
		if i == 1 {
			toDamage(t, sc)
			sc.s.ClearOpenDivide()
		}
		sc.s.SetNoElide(false)
		d := sc.s.Step()
		if d.Sub == ChDivide && d.Kind == DkChoose {
			t.Fatal("the copy is asked")
		}
		hash[i] = sc.s.DecisionHash(&d)
	}
	if hash[0] != hash[1] {
		t.Fatal("the copy plays on differently")
	}
}
