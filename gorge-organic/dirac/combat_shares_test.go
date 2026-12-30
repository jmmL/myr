package dirac

import (
	"fmt"
	"slices"
	"testing"
)

// shareRows answers the pending share-by-share division in every way, and
// returns each finished division: what every recipient got.
func shareRows(t *testing.T, s *State, d Decision) (rows [][]int) {
	t.Helper()
	q, ok := s.FeatDivisionShare()
	if !ok {
		t.Fatalf("not asked share by share: %+v", d.Sub)
	}
	a := s.divA
	k := s.k()
	var to [MaxPerm]Slot
	var needs [MaxPerm]int16
	n, _ := s.shareNeeds(k, &to, &needs)
	if n != q.N || q.To != s.perms[to[q.I-1]].obj {
		t.Fatalf("asks about %d of %d, want %d recipients", q.I, q.N, n)
	}
	for _, act := range d.Options[:d.N] {
		var c State
		c.CopyFrom(s)
		c.applyDivide(c.k(), act)
		if c.divA != NoSlot {
			var next Decision
			c.divideOptions(c.k(), &next)
			rows = append(rows, shareRows(t, &c, next)...)
			continue
		}
		if !c.combatArm().divDone.has(a) || c.divRem != 0 {
			t.Fatal("closed without an answer recorded")
		}
		row := make([]int, n)
		rest := c.combatAmount(k, a)
		for i, x := range to[:n] {
			switch {
			case c.perms[a].flags&pfBlocking == 0:
				row[i] = c.divShare(x, a)
			case c.perms[a].blocking != x:
				row[i] = int(c.xblkAt(a, x).div)
			}
			rest -= row[i]
		}
		if c.perms[a].flags&pfBlocking != 0 { // the first attacker's is what the others leave
			row[slices.Index(to[:n], c.perms[a].blocking)] = rest
		}
		rows = append(rows, row)
	}
	return rows
}

// legalRows lists every legal division of pw among recipients with these lethal
// needs, straight from CR 510.1c and 702.19b.
func legalRows(pw int, needs []int, trample bool) (rows [][]int) {
	var rec func(row []int, left int)
	rec = func(row []int, left int) {
		if len(row) == len(needs) {
			lethal := true
			for i, x := range row {
				lethal = lethal && x >= needs[i]
			}
			if left == 0 || trample && lethal {
				rows = append(rows, slices.Clone(row))
			}
			return
		}
		for x := 0; x <= left; x++ {
			rec(append(row, x), left-x)
		}
	}
	rec(nil, pw)
	return rows
}

func sameRows(t *testing.T, got, want [][]int) {
	t.Helper()
	slices.SortFunc(got, slices.Compare)
	slices.SortFunc(want, slices.Compare)
	if !slices.EqualFunc(got, want, slices.Equal) {
		t.Fatalf("%d divisions reached, want the %d legal ones", len(got), len(want))
	}
}

// CR 510.1c, 702.19b: every legal division can be chosen when there are too many
// to list, each in one way, no other, and the first answers throughout are the
// kernel's own assignment.
func TestSharesReachEveryLegalDivision(t *testing.T) {
	for _, c := range []struct {
		name    string
		atk     CardID
		plus    int
		blk     []CardID
		needs   []int
		trample bool
		first   []int
	}{
		{"7 among five", dfTwins, 0, []CardID{dfBear, dfThree, dfThree, dfWall, dfWall}, []int{2, 3, 3, 9, 9}, false, []int{2, 3, 2, 0, 0}},
		{"7 trample among five, no excess", dfWurm, 0, []CardID{dfBear, dfThree, dfThree, dfWall, dfWall}, []int{2, 3, 3, 9, 9}, true, []int{2, 3, 2, 0, 0}},
		{"9 among four", dfTwins, 2, []CardID{dfBear, dfBear, dfBear, dfBear}, []int{2, 2, 2, 2}, false, []int{2, 2, 2, 3}},
		{"12 trample among four", dfWurm, 5, []CardID{dfBear, dfThree, dfBear, dfBear}, []int{2, 3, 2, 2}, true, []int{2, 3, 2, 2}},
		{"9 deathtouch trample among four", dfTouch, 4, []CardID{dfBear, dfThree, dfWall, dfWall}, []int{1, 1, 1, 1}, true, []int{1, 1, 1, 1}},
		{"127 trample, one blocker", dfWurm, 120, []CardID{dfBear}, []int{2}, true, []int{2}},
		{"132 trample, one blocker", dfWurm, 125, []CardID{dfBear}, []int{2}, true, []int{2}},
		{"300 trample, one blocker", dfWurm, 293, []CardID{dfWall}, []int{9}, true, []int{9}},
		{"400 among two", dfTwins, 393, []CardID{dfBear, dfWall}, []int{2, 9}, false, []int{2, 398}},
		{"300 trample among two", dfWurm, 293, []CardID{dfBear, dfWall}, []int{2, 9}, true, []int{2, 9}},
	} {
		t.Run(c.name, func(t *testing.T) {
			sc := divisionBoard(t)
			a := sc.perm(c.atk, 0)
			sc.s.perms[sc.slot(a)].p1 = uint16(c.plus)
			var bs []Obj
			for _, b := range c.blk {
				bs = append(bs, sc.perm(b, 1))
			}
			blockAll(t, sc, a, bs...)
			pw := sc.s.combatAmount(sc.s.k(), sc.slot(a))
			want := legalRows(pw, c.needs, c.trample)
			d := toDamage(t, sc)
			if d.Kind != DkChoose || d.Sub != ChDivide || d.Player != 0 {
				t.Fatalf("%d legal divisions, not asked", len(want))
			}
			if len(want) <= maxSplits && pw <= maxListedDmg {
				if int(d.N) != len(want) {
					t.Fatalf("listed %d divisions, want %d", d.N, len(want))
				}
				return
			}
			rows := shareRows(t, sc.s, d)
			if !slices.Equal(rows[0], c.first) {
				t.Fatalf("the first answers give %v, want %v", rows[0], c.first)
			}
			sameRows(t, rows, want)
		})
	}
}

// CR 510.1d: the same for a blocker of several attackers, asked of its controller.
func TestSharesOfABlockersDamage(t *testing.T) {
	sc := divisionBoard(t)
	a1, a2 := sc.perm(dfWall, 0), sc.perm(dfWall, 0)
	tw := sc.perm(dfTwins, 1)
	sc.s.perms[sc.slot(tw)].p1 = 125 // 132 power: 133 splits
	xbAttack(t, sc, a1, a2)
	sc.do(t, AkBlock, TCode(tw), TCode(a2)) // the first attacker it blocks is the second listed
	sc.do(t, AkBlock, TCode(tw), TCode(a1))
	sc.do(t, AkDone, scAny, scAny)
	d := toDamage(t, sc)
	if d.Player != 1 || d.N != 2 { // 0 to 127, 128 to 132
		t.Fatalf("player %d, %d options", d.Player, d.N)
	}
	rows := shareRows(t, sc.s, d)
	if !slices.Equal(rows[0], []int{9, 123}) {
		t.Fatalf("the first answers give %v", rows[0])
	}
	sameRows(t, rows, legalRows(132, []int{9, 9}, false))
	sc.s.Apply(d.Options[1])
	d = toDamage(t, sc)
	if d.N != 5 {
		t.Fatalf("%d amounts of 128 to 132", d.N)
	}
	sc.s.Apply(d.Options[1]) // 129, and 3 to the other
	toDamage(t, sc)
	if got := damageOn(sc, []Obj{a1, a2}); !slices.Equal(got, []int{-1, 3}) {
		t.Fatalf("damage %v", got)
	}
}

// The damage dealt is the damage chosen, past a byte too, and what is left
// tramples over.
func TestSharesAreDealt(t *testing.T) {
	sc := divisionBoard(t)
	w := sc.perm(dfWurm, 0)
	sc.s.perms[sc.slot(w)].p1 = 593 // 600 power
	bs := []Obj{sc.perm(dfWall, 1), sc.perm(dfWall, 1)}
	sc.s.pl[1].life = 1000
	blockAll(t, sc, w, bs...)
	d := toDamage(t, sc)
	for _, want := range []int{300, 300, 20, 20} { // each a block, then the amount
		q, ok := sc.s.FeatDivisionShare()
		if !ok {
			t.Fatal("not asked")
		}
		i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool {
			lo, hi := q.Amounts(int(a.Mode()))
			return lo <= want && want <= hi
		})
		sc.s.Apply(d.Options[i])
		d = toDamage(t, sc)
	}
	if got := damageOn(sc, bs); !slices.Equal(got, []int{-1, -1}) || sc.s.Life(1) != 720 {
		t.Fatalf("damage %v, life %d from 1000", got, sc.s.Life(1))
	}
}

// A bot and an old game are not asked, whatever the creature.
func TestSharesAreNotAskedOfBots(t *testing.T) {
	for _, divO := range []uint8{divAuto, divAuto | 2, divOldSole, divOldSole | divAuto} {
		for _, atk := range []CardID{dfTwins, dfWurm} {
			t.Run(fmt.Sprintf("%b/%d", divO, atk), func(t *testing.T) {
				sc, _, bs := openBoard(t, divO, atk)
				if d := toDamage(t, sc); d.Sub == ChDivide && d.Kind == DkChoose {
					t.Fatal("asked")
				}
				if got := damageOn(sc, bs); !slices.Equal(got, []int{-1, -1, 2, 0, 0}) {
					t.Fatalf("damage %v", got)
				}
			})
		}
	}
}

// A person's open division holds byte shares; past them the person is asked
// share by share.
func TestSharesPastAnOpenDivision(t *testing.T) {
	for _, plus := range []uint16{248, 249} { // 255, 256 power
		sc := divisionBoard(t)
		sc.s.divO = divAuto | 1
		a := sc.perm(dfTwins, 0)
		sc.s.perms[sc.slot(a)].p1 = plus
		blockAll(t, sc, a, sc.perm(dfBear, 1), sc.perm(dfBear, 1))
		d := toDamage(t, sc)
		_, shares := sc.s.FeatDivisionShare()
		if d.Sub != ChDivide || sc.s.FeatDivisionOpen() != (plus == 248) || shares != (plus == 249) {
			t.Fatalf("+%d: open %v, shares %v", plus, sc.s.FeatDivisionOpen(), shares)
		}
	}
}

// Two answers about a blocker's further attacker are two positions.
func TestSharesAreHashed(t *testing.T) {
	sc := divisionBoard(t)
	a1, a2 := sc.perm(dfWall, 0), sc.perm(dfWall, 0)
	tw := sc.perm(dfTwins, 1)
	sc.s.perms[sc.slot(tw)].p1 = 393 // 400 power
	xbAttack(t, sc, a1, a2)
	sc.do(t, AkBlock, TCode(tw), TCode(a2)) // a1, asked about first, is a further attacker
	sc.do(t, AkBlock, TCode(tw), TCode(a1))
	sc.do(t, AkDone, scAny, scAny)
	d := toDamage(t, sc)
	var hash [2]uint64
	for i := range hash {
		var c State
		c.CopyFrom(sc.s)
		var base [MaxObj]uint64
		c.SetEpoch(1)
		for o := range Obj(c.nobj) {
			base[o] = c.ObjHash(o)
		}
		c.Apply(d.Options[i+1])
		c.Step()
		if o, ok := CheckMarks(&c, &base); !ok {
			t.Fatalf("object %d changed without a mark", o)
		}
		hash[i] = c.ViewHash(1, &base)
	}
	if hash[0] == hash[1] {
		t.Fatal("the same hash")
	}
}
