package organic

import (
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"slices"
	"time"
)

func (e *Env) studyTeacherEnd(sl *slot, i int) {}
func studyFeatures(sl *slot, i int, p studyPlan) []float64 {
	e := sl.e
	e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{})
	v := e.forwardRow(i, e.gonets[1], &GoScratch{}, make([]float32, e.cfg.Options), WantValue)
	f := []float64{float64(v), p.Prob, float64(len(p.Actions)) / 10, float64(p.SurvivorPower) / 20}
	for _, x := range p.Public {
		f = append(f, float64(x)/10)
	}
	for _, s := range []uint8{sl.d.Player, 1 - sl.d.Player} {
		n, w := studyCreatureCount(&sl.s, s)
		f = append(f, float64(sl.s.Life(int(s)))/20, float64(n)/10, float64(w)/20)
	}
	return f
}
func siblingBoard(sl *slot, p studyPlan) *studySaved {
	s := studyCopy(&sl.s)
	if !studyPlayPlan(s, p) || !studyPass(s, true) || s.RNGDraws() != sl.s.RNGDraws() {
		return nil
	}
	var d dirac.Decision
	s.StepInto(&d)
	if d.Kind != dirac.DkBlockers || d.Player == sl.d.Player || !studyCombatRoot(&d, s) {
		return nil
	}
	for _, seat := range []uint8{0, 1} {
		if s.Life(int(seat)) != sl.s.Life(int(seat)) {
			return nil
		}
		for _, zone := range []kop.Zone{kop.ZoneBattlefield, kop.ZoneHand, kop.ZoneLibrary, kop.ZoneGraveyard} {
			if !slices.Equal(s.FeatZoneList(seat, zone, nil), sl.s.FeatZoneList(seat, zone, nil)) {
				return nil
			}
		}
	}
	return &studySaved{s, d, sl.steps, sl.rng}
}
func studyOutcomes(sl *slot, i int, plans []studyPlan, seed uint64, m int32) []float64 {
	out := []float64{}
	for k := 0; k < studyInt("C1_REPS", 32); k++ {
		v := 0.
		for j, p := range plans {
			r, ok := studyFinish(sl, i, p, splitmix(seed^uint64(k+1)), m)
			if !ok {
				return nil
			}
			if j == 0 {
				v += r
			} else {
				v -= r
			}
		}
		out = append(out, v)
	}
	return out
}
func (e *Env) emitSiblings(sl *slot, i int, att []studyPlan, seed uint64) bool {
	for a, x := range att {
		for _, y := range att[a+1:] {
			var diff []dirac.Action
			for _, ps := range [][2]studyPlan{{x, y}, {y, x}} {
				for _, z := range ps[0].Actions {
					if z.Kind() == dirac.AkAttack && !slices.Contains(ps[1].Actions, z) {
						diff = append(diff, z)
					}
				}
			}
			if len(diff) != 1 {
				continue
			}
			roots := [2]*studySaved{siblingBoard(sl, x), siblingBoard(sl, y)}
			if roots[0] == nil || roots[1] == nil {
				continue
			}
			var menus, keep [2][]studyPlan
			for j, r := range roots {
				studyWithRoot(sl, r, func() {
					plans, err := studyPlans(sl, i, 1, 16)
					if err != nil {
						return
					}
					if !studyVerifyPlans(sl, i, 1, 16, plans) {
						panic("sibling hidden check")
					}
					for _, p := range plans {
						if p.PublicOK {
							menus[j] = append(menus[j], p)
						}
					}
				})
			}
			for _, p := range menus[0] {
				for _, q := range menus[1] {
					if p.ID == q.ID {
						keep[0] = append(keep[0], p)
						keep[1] = append(keep[1], q)
					}
				}
			}
			if len(keep[0]) < 2 {
				continue
			}
			var f [2][][]float64
			var scores, confirm [2][]float64
			for j, r := range roots {
				studyWithRoot(sl, r, func() {
					for _, p := range keep[j][:2] {
						f[j] = append(f[j], studyFeatures(sl, i, p))
					}
					scores[j] = studyOutcomes(sl, i, keep[j][:2], seed, 1)
					confirm[j] = studyOutcomes(sl, i, keep[j][:2], seed^0x231000, 0)
				})
			}
			card := func(o dirac.TCode) string { return sl.m.tbl.CardName(kop.CardID(sl.s.ObjCard(dirac.Obj(o)))) }
			blocker := ""
			for _, p := range keep[0][:2] {
				for _, z := range p.Actions {
					if z.Kind() == dirac.AkBlock {
						blocker = card(z.Source())
						break
					}
				}
			}
			e.fork268.write(map[string]any{"siblings": true, "deal": sl.deal, "step": sl.steps, "seed": seed,
				"features": f, "scores": scores, "confirm": confirm, "plans": []string{keep[0][0].ID, keep[0][1].ID},
				"fork": []string{x.ID, y.ID}, "interaction": []string{card(diff[0].Source()), blocker}})
			return true
		}
	}
	return false
}
func (e *Env) studyTeacherPick(sl *slot, i int) dirac.Action {
	st := sl.fork.study
	m := sl.seatModel(sl.d.Player)
	mode := studyMode()
	if mode != "teacher-match" {
		m = 1
	}
	normal := func() dirac.Action { return sl.mseat[m].pick(sl) }
	if st.Changed || !studyCombatRoot(&sl.d, &sl.s) || mode == "teacher-match" && m != 0 {
		return normal()
	}
	if mode == "siblings" && sl.d.Kind != dirac.DkAttackers {
		return normal()
	}
	start := time.Now()
	plans, err := studyPlans(sl, i, m, 12)
	if err != nil || len(plans) < 2 {
		return normal()
	}
	if !studyVerifyPlans(sl, i, m, 12, plans) {
		panic("teacher hidden check")
	}
	seed := splitmix(sl.gameSeed ^ uint64(sl.steps) ^ 28601)
	if mode == "siblings" {
		st.Changed = e.emitSiblings(sl, i, plans, seed)
		return normal()
	}
	st.Changed = true
	_, values, ok := studySearchPlans(sl, plans[:2], m, seed, e.cfg.Playout)
	if !ok {
		panic("teacher chain evaluation failed")
	}
	q := [2]float64{values[plans[0].ID], values[plans[1].ID]}
	if mode == "teacher-match" {
		sl.sst.PoSeatNanos[m] += time.Since(start).Nanoseconds()
		pick := 0
		if q[1] > q[0] {
			pick = 1
		}
		e.fork268.write(map[string]any{"teacher_move": true, "deal": sl.deal, "step": sl.steps, "q": q})
		return studyQueue(sl, plans[pick])
	}
	scores := studyOutcomes(sl, i, plans[:2], seed^0xb00b1e, 1)
	e.fork268.write(map[string]any{"teacher": true, "deal": sl.deal, "step": sl.steps, "q": q, "scores": scores, "seed": seed})
	return normal()
}
