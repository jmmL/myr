package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// divisionBoard is a table of plain creatures for the damage division facts.
const (
	dfBear   CardID = iota // 2/2
	dfThree                // 3/3
	dfWurm                 // 7/7 trample
	dfTouch                // 5/5 trample, deathtouch
	dfDouble               // 4/4 double strike
	dfTwins                // 7/7, blocks two
	dfWall                 // 0/9
	dfWalker               // planeswalker, loyalty 3
)

func divisionBoard(t *testing.T) *scen {
	t.Helper()
	c := func(name string, p, tough int16, kw kop.KwMask, extra uint8) kop.CardDef {
		d := kop.CardDef{Name: name, Types: kop.TCreature, Keywords: kw}
		d.Power, d.Toughness = int8(p), int8(tough)
		d.ExtraBlocks = extra
		return d
	}
	return newScenTableLib(t, &kop.Table{
		Cards: []kop.CardDef{
			c("Bear", 2, 2, 0, 0), c("Three", 3, 3, 0, 0), c("Wurm", 7, 7, kop.KwTrample, 0),
			c("Touch", 5, 5, kop.KwTrample|kop.KwDeathtouch, 0), c("Double", 4, 4, kop.KwDoubleStrike, 0),
			c("Twins", 7, 7, 0, 1), c("Wall", 0, 9, 0, 0),
			{Name: "Walker", Types: kop.TPlaneswalker, Loyalty: 3},
		},
		Filters: []kop.Filter{{}},
		Conds:   []kop.Cond{},
	}, dfBear, Config{NoElide: true})
}

// divisionFacts reads the pending division as the adapter does.
func divisionFacts(s *State) (to []Obj, lethal []uint8, total int, trample bool) {
	var objs [MaxPerm]Obj
	var need [MaxPerm]uint8
	n, total := s.FeatDivision(&objs)
	m, trample := s.FeatDivisionLethal(&need)
	return objs[:n], need[:m], total, trample
}

func wantDivision(t *testing.T, s *State, to []Obj, lethal []uint8, total int, trample bool) {
	t.Helper()
	gt, gl, gn, gtr := divisionFacts(s)
	if !slices.Equal(gt, to) || !slices.Equal(gl, lethal) || gn != total || gtr != trample {
		t.Fatalf("division: to %v lethal %v total %d trample %v, want %v %v %d %v", gt, gl, gn, gtr, to, lethal, total, trample)
	}
}

func blockAll(t *testing.T, sc *scen, a Obj, bs ...Obj) {
	t.Helper()
	xbAttack(t, sc, a)
	for _, b := range bs {
		sc.do(t, AkBlock, TCode(b), TCode(a))
	}
	sc.do(t, AkDone, scAny, scAny)
}

func TestDivisionFactsTrampleOverThreeWithMarkedDamage(t *testing.T) {
	sc := divisionBoard(t)
	w := sc.perm(dfWurm, 0)
	b1, b2, b3 := sc.perm(dfBear, 1), sc.perm(dfThree, 1), sc.perm(dfThree, 1)
	sc.s.perms[sc.slot(b3)].damage = 2
	blockAll(t, sc, w, b1, b2, b3)
	xbToDivide(t, sc)
	wantDivision(t, sc.s, []Obj{b1, b2, b3}, []uint8{2, 3, 1}, 7, true)
	if sc.s.FeatDivisionFirst() {
		t.Fatal("ordinary damage reported as first strike")
	}
}

func TestDivisionFactsDeathtouch(t *testing.T) {
	sc := divisionBoard(t)
	a := sc.perm(dfTouch, 0)
	b1, b2, b3 := sc.perm(dfWall, 1), sc.perm(dfThree, 1), sc.perm(dfBear, 1)
	blockAll(t, sc, a, b1, b2, b3)
	xbToDivide(t, sc)
	wantDivision(t, sc.s, []Obj{b1, b2, b3}, []uint8{1, 1, 1}, 5, true)
}

// A double striker is asked in both steps: the second ask leaves out the
// blocker the first one killed and takes off the damage it marked.
func TestDivisionFactsDoubleStrikeSecondAsk(t *testing.T) {
	sc := divisionBoard(t)
	a := sc.perm(dfDouble, 0)
	b1, b2, b3 := sc.perm(dfBear, 1), sc.perm(dfThree, 1), sc.perm(dfWall, 1)
	blockAll(t, sc, a, b1, b2, b3)
	d := xbToDivide(t, sc)
	wantDivision(t, sc.s, []Obj{b1, b2, b3}, []uint8{2, 3, 9}, 4, false)
	if !sc.s.FeatDivisionFirst() {
		t.Fatal("the first-strike step is not reported")
	}
	sc.s.Apply(d.Options[slices.Index(splitRows(sc.s, &d), [3]uint8{2, 2, 0})])
	xbToDivide(t, sc)
	wantDivision(t, sc.s, []Obj{b2, b3}, []uint8{1, 9}, 4, false)
	if sc.s.FeatDivisionFirst() {
		t.Fatal("the second step is reported as first strike")
	}
}

func splitRows(s *State, d *Decision) (out [][3]uint8) {
	for i := range int(d.N) {
		var row [MaxPerm]uint8
		s.FeatDivisionSplit(int(d.Options[i].Mode()), &row)
		out = append(out, [3]uint8(row[:3]))
	}
	return out
}

func TestDivisionFactsBlockerThatLeft(t *testing.T) {
	sc := divisionBoard(t)
	w := sc.perm(dfWurm, 0)
	b1, b2, b3 := sc.perm(dfBear, 1), sc.perm(dfThree, 1), sc.perm(dfThree, 1)
	blockAll(t, sc, w, b1, b2, b3)
	sc.s.destroy(sc.s.k(), sc.slot(b2))
	xbToDivide(t, sc)
	wantDivision(t, sc.s, []Obj{b1, b3}, []uint8{2, 3}, 7, true)
}

func TestDivisionFactsBlockerOfTwoAttackers(t *testing.T) {
	sc := divisionBoard(t)
	a1, a2 := sc.perm(dfBear, 0), sc.perm(dfThree, 0)
	tw := sc.perm(dfTwins, 1)
	xbAttack(t, sc, a1, a2)
	sc.do(t, AkBlock, TCode(tw), TCode(a2))
	sc.do(t, AkBlock, TCode(tw), TCode(a1))
	sc.do(t, AkDone, scAny, scAny)
	if d := xbToDivide(t, sc); d.Player != 1 {
		t.Fatalf("asked of player %d, want the blocker's controller", d.Player)
	}
	wantDivision(t, sc.s, []Obj{a1, a2}, []uint8{2, 3}, 7, false)
}

// What tramples over goes to the attacked planeswalker, or to nothing once it
// has left, also when it is back as a new object.
func TestDivisionFactsPlaneswalkerThatReturned(t *testing.T) {
	sc := divisionBoard(t)
	w, walker := sc.perm(dfWurm, 0), sc.perm(dfWalker, 1)
	b1, b2 := sc.perm(dfBear, 1), sc.perm(dfThree, 1)
	sc.passUntil(t, kop.StepAttackers)
	sc.do(t, AkAttack, TCode(w), TCode(walker))
	sc.do(t, AkDone, scAny, scAny)
	sc.passUntil(t, kop.StepBlockers)
	sc.do(t, AkBlock, TCode(b1), TCode(w))
	sc.do(t, AkBlock, TCode(b2), TCode(w))
	sc.do(t, AkDone, scAny, scAny)
	xbToDivide(t, sc)
	if got := sc.s.FeatDivisionDefender(); got != TCode(walker) {
		t.Fatalf("defender %d, want the planeswalker %d", got, walker)
	}
	sc.s.leave(sc.s.k(), sc.slot(walker), kop.ZoneExile, false)
	if got := sc.s.FeatDivisionDefender(); got != NoTarget {
		t.Fatalf("defender %d after the planeswalker left, want none", got)
	}
	sc.s.enter(sc.s.k(), walker, 1, false, kop.ZoneExile)
	if got := sc.s.FeatDivisionDefender(); got != NoTarget {
		t.Fatalf("defender %d after the planeswalker returned, want none", got)
	}
}
