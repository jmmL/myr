package dirac

import (
	"fmt"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Party Thrasher gives spells cast from exile convoke. Phyrexian Tower can
// sacrifice it while such a spell is being paid for, after a creature was
// announced for convoke. The spell then has no convoke when its cost is paid
// (CR 702.51a, 601.2g-h): the announced creatures stay untapped, and the whole
// cost is paid in mana or the cast is undone. Some of these payments used to
// stop the engine; the others must end as they did.
func TestConvokeSourceSacrificedWhilePaying(t *testing.T) {
	boards := []struct {
		card   string
		b      []string
		life   int16
		energy uint8
	}{
		{"Meltdown", []string{"Party Thrasher", "Phyrexian Tower", "Llanowar Elves", "Solar Transformer"}, 1, 4},
		{"Meltdown", []string{"Party Thrasher", "Phyrexian Tower", "Savannah Lions", "Barbarian Ring"}, 5, 0},
		// mana alone pays X = 4 here, the Tower's included
		{"Meltdown", []string{"Party Thrasher", "Phyrexian Tower", offerSpawn, "Nightshade Dryad", "Solar Transformer"}, 4, 3},
		{"Dismember", []string{"Party Thrasher", "Phyrexian Tower", "Swamp", "Savannah Lions", "Plains"}, 5, 1},
	}
	const stop = "stopped"
	// run answers the cast in every way and returns how each ended
	run := func(i int, plan bool) map[string]string {
		s, o, _ := exiledScen(t, boards[i].card, 0, 0, boards[i].b)
		readySources(s)
		s.pl[0].life, s.g.energy[0] = boards[i].life, boards[i].energy
		s.offerM = 0 // a person's menu, not the bots'
		s.SetPlanFees(plan)
		ends := map[string]string{}
		step := func(w *State, d *Decision) (ok bool) {
			defer func() { ok = recover() == nil }()
			w.StepInto(d)
			return
		}
		var walk func(s *State, a Action, path string)
		walk = func(s *State, a Action, path string) {
			w := new(State)
			w.CopyFrom(s)
			w.Apply(a)
			var d Decision
			if !step(w, &d) {
				ends[path] = stop
				return
			}
			if w.ctl != ctlBuild {
				tapped := 0
				for b := w.ctrlM[0].and(w.occ); b.any(); b = b.rest() {
					if w.perms[b.first()].flags&pfTapped != 0 {
						tapped++
					}
				}
				ends[path] = fmt.Sprintf("cast %v, life %d, pool %v, energy %d, %d tapped", w.objs[o].zone == kop.ZoneStack, w.pl[0].life, w.pl[0].pool, w.g.energy[0], tapped)
				return
			}
			for _, y := range d.Options[:d.N] {
				walk(w, y, path+fmt.Sprintf(" %d.%d:%d/%d", d.Kind, d.Sub, y.Source(), y.Mode()))
			}
		}
		var d Decision
		s.StepInto(&d)
		for _, y := range d.Options[:d.N] {
			if isCastKind(y.Kind()) && Obj(y.Source()) == o {
				walk(s, y, "")
			}
		}
		return ends
	}
	stops := 0
	for i := range boards {
		for _, plan := range []bool{true, false} {
			now := run(i, plan)
			DebugConvokeGrantLost = true
			old := run(i, plan)
			DebugConvokeGrantLost = false
			if len(now) < 5 {
				t.Errorf("board %d plan %v: only %d ways to answer the cast", i, plan, len(now))
			}
			for path, end := range now {
				if end == stop {
					t.Errorf("board %d plan %v: the engine stopped after%s", i, plan, path)
				}
			}
			for path, end := range old {
				if end == stop {
					stops++
				} else if now[path] != end {
					t.Errorf("board %d plan %v,%s: now %q, was %q", i, plan, path, now[path], end)
				}
			}
		}
	}
	if stops == 0 {
		t.Error("mutation did not bite: nothing stops the engine without the rule")
	}
	t.Logf("%d answers stop the engine without the rule", stops)
}
