package dirac

import (
	"slices"
	"testing"
)

// AutoTrample assigns a trampler's damage by rule when its divider has no open
// divisions, whether the splits fit a list or not, and never takes the choice
// from a seat that has them. The bots' matches were all played that way.
func TestAutoTrampleAsksOnlySeatsWithOpenDivisions(t *testing.T) {
	few := []CardID{dfBear, dfThree}                           // splits that fit a list
	many := []CardID{dfBear, dfThree, dfThree, dfWall, dfWall} // 330 splits
	var copied State
	copied.divO = 1
	copied.ClearOpenDivide()
	copied.SetAutoTrample()
	for _, bl := range [][]CardID{few, many} {
		for _, c := range []struct {
			name string
			divO uint8
			ask  bool
		}{
			{"no setting", 0, true},
			{"an old game", divOldSole, len(bl) == len(few)},
			{"rule", divAuto, false},
			{"rule, the other seat a person's", divAuto | 2, false},
			{"rule, the attacker's seat a person's", divAuto | 1, true},
			{"a search's copy", copied.divO, false},
		} {
			sc := divisionBoard(t)
			sc.s.divO = c.divO
			w := sc.perm(dfWurm, 0)
			var bs []Obj
			for _, id := range bl {
				bs = append(bs, sc.perm(id, 1))
			}
			life := sc.s.Life(1)
			blockAll(t, sc, w, bs...)
			d := toDamage(t, sc)
			if asked := d.Kind == DkChoose && d.Sub == ChDivide; asked != c.ask {
				t.Fatalf("%d blockers, %s: asked %v, want %v", len(bl), c.name, asked, c.ask)
			}
			if c.ask {
				if d.Player != 0 {
					t.Fatalf("%s: asked of player %d", c.name, d.Player)
				}
				for d.Kind == DkChoose && d.Sub == ChDivide {
					sc.s.Apply(d.Options[0]) // the first option is the rule's own assignment
					d = toDamage(t, sc)
				}
			}
			want, over := []int{-1, -1}, 7-2-3
			if len(bl) == len(many) {
				want, over = []int{-1, -1, 2, 0, 0}, 0
			}
			if got := damageOn(sc, bs); !slices.Equal(got, want) || sc.s.Life(1) != life-over {
				t.Fatalf("%d blockers, %s: damage %v, life %d from %d", len(bl), c.name, got, sc.s.Life(1), life)
			}
		}
	}
}

// A creature without trample is still asked for every seat: the matches ask too.
func TestAutoTrampleLeavesOtherDivisions(t *testing.T) {
	sc := divisionBoard(t)
	sc.s.divO = divAuto
	a := sc.perm(dfTwins, 0)
	blockAll(t, sc, a, sc.perm(dfBear, 1), sc.perm(dfThree, 1))
	if d := toDamage(t, sc); d.Kind != DkChoose || d.Sub != ChDivide {
		t.Fatal("not asked")
	}
}
