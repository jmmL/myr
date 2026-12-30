package organic

import (
	"math"
	"slices"
	"sort"
	"time"

	"github.com/adams-shaun/gorge/dirac"
)

type studyCombatState struct {
	Base   studyPlan
	Active bool
}

func (e *Env) studyCombatPick(sl *slot, i int) dirac.Action {
	st := sl.fork.study
	if st.Combat == nil {
		st.Combat = &studyCombatState{}
	}
	c := st.Combat.(*studyCombatState)
	if c.Active && (sl.d.Kind != st.Root.Decision.Kind || sl.d.Player != st.Root.Decision.Player) {
		c.Active = false
	}
	if studyCombatRoot(&sl.d, &sl.s) {
		st.Seen++
		seed := splitmix(sl.gameSeed ^ uint64(sl.steps+1)*0x9e3779b97f4a7c15 ^ 28401)
		if seed%uint64(st.Seen) == 0 {
			st.Root = studySaveRoot(sl)
			c.Base = studyPlan{}
			c.Active = true
		}
	}
	a := sl.mseat[1].pick(sl)
	if c.Active {
		c.Base.Actions = append(c.Base.Actions, a)
		if a.Kind() == dirac.AkDone {
			c.Active = false
		}
	}
	return a
}

func studyPlanPicks(p studyPlan) []dirac.Action {
	a := slices.DeleteFunc(slices.Clone(p.Actions), func(a dirac.Action) bool { return a.Kind() == dirac.AkDone })
	slices.Sort(a)
	return a
}

// Construct and score the canonical legal path to a specified set of picks.
// Never select by direct changes to the engine's combat fields.
func studyForcedPlan(sl *slot, i int, model int32, picks []dirac.Action) (p studyPlan, ok bool) {
	s := studyCopy(&sl.s)
	left := slices.Clone(picks)
	slices.Sort(left)
	p.Prob = 1
	for range 24 {
		var d dirac.Decision
		s.StepInto(&d)
		if d.Kind != sl.d.Kind || d.Player != sl.d.Player {
			if len(left) != 0 {
				return p, false
			}
			p.ID = studyID(p.Actions, true)
			studyPublic(sl, &p)
			return p, true
		}
		as, ps := studyPolicy(sl, i, model, s, &d)
		j := -1
		if len(left) == 0 {
			j = slices.IndexFunc(as, func(a dirac.Action) bool { return a.Kind() == dirac.AkDone })
		} else {
			j = slices.Index(as, left[0])
		}
		if j < 0 {
			return p, false
		}
		a := as[j]
		p.Prob *= ps[j]
		p.Actions = append(p.Actions, a)
		p.menus = append(p.menus, s.DecisionHash(&d))
		s.Apply(a)
		if a.Kind() == dirac.AkDone {
			p.ID = studyID(p.Actions, true)
			studyPublic(sl, &p)
			return p, true
		}
		left = left[1:]
	}
	return p, false
}

func studyShortlist(sl *slot, i int) ([]studyPlan, error) {
	plans, err := studyPlans(sl, i, 1, 12)
	if err != nil {
		return nil, err
	}
	forced := map[string]bool{}
	add := func(picks []dirac.Action) {
		p, ok := studyForcedPlan(sl, i, 1, picks)
		if !ok {
			return
		}
		forced[p.ID] = true
		if !slices.ContainsFunc(plans, func(q studyPlan) bool { return q.ID == p.ID }) {
			plans = append(plans, p)
		}
	}
	add(nil)
	if sl.d.Kind == dirac.DkAttackers {
		picks := []dirac.Action{}
		for _, a := range sl.d.Options[:sl.d.N] {
			if a.Kind() == dirac.AkAttack {
				picks = append(picks, a)
			}
		}
		add(picks)
	}
	studySort(plans)
	for j := len(plans) - 1; len(plans) > 12 && j >= 1; j-- {
		if !forced[plans[j].ID] {
			plans = slices.Delete(plans, j, j+1)
		}
	}
	return plans, nil
}

// Deterministic omitted neighbours in canonical action order, cut only after
// replay has accepted a distinct path. All variants share these proposals.
func studyOmitted(sl *slot, i int, usual []studyPlan) []studyPlan {
	seen := map[string]bool{}
	for _, p := range usual {
		seen[p.ID] = true
	}
	root := slices.Clone(sl.d.Options[:sl.d.N])
	slices.Sort(root)
	out := []studyPlan{}
	try := func(picks []dirac.Action) {
		if len(out) >= 16 {
			return
		}
		p, ok := studyForcedPlan(sl, i, 1, picks)
		if !ok || seen[p.ID] {
			return
		}
		seen[p.ID] = true
		out = append(out, p)
	}
	for _, p := range usual {
		picks := studyPlanPicks(p)
		for k := range picks {
			try(slices.Delete(slices.Clone(picks), k, k+1))
		}
		for _, a := range root {
			if a.Kind() == dirac.AkDone || slices.Contains(picks, a) {
				continue
			}
			if !slices.ContainsFunc(picks, func(x dirac.Action) bool { return x.Source() == a.Source() }) {
				try(append(slices.Clone(picks), a))
			}
			for k := range picks {
				rep := slices.Clone(picks)
				rep[k] = a
				try(rep)
			}
		}
		if sl.d.Kind == dirac.DkBlockers {
			for j, a := range picks {
				for k, b := range picks {
					if j >= k || a.Target() == b.Target() {
						continue
					}
					rep := slices.Clone(picks)
					ai := slices.IndexFunc(root, func(c dirac.Action) bool {
						return c.Source() == a.Source() && c.Target() == b.Target() && c.Kind() == dirac.AkBlock
					})
					bi := slices.IndexFunc(root, func(c dirac.Action) bool {
						return c.Source() == b.Source() && c.Target() == a.Target() && c.Kind() == dirac.AkBlock
					})
					if ai >= 0 && bi >= 0 {
						rep[j], rep[k] = root[ai], root[bi]
						try(rep)
					}
				}
			}
		}
		if len(out) >= 16 {
			break
		}
	}
	return out
}

func studyWinner(plans []studyPlan, qs map[string]float64, tau float64, prior bool) studyPlan {
	best := plans[0]
	bestV := math.Inf(-1)
	for _, p := range plans {
		v := qs[p.ID]
		if prior {
			v += tau * math.Log(max(p.Prob, 1e-30))
		}
		if v > bestV || v == bestV && p.ID < best.ID {
			best, bestV = p, v
		}
	}
	return best
}

func studyCombatChoose(sl *slot, i int, plans []studyPlan, seed uint64, worlds int, qs map[string]float64) (studyPlan, bool) {
	pick, values, ok := studySearchPlans(sl, plans, 1, seed, worlds)
	if ok {
		for id, v := range values {
			qs[id] = v
		}
	}
	return pick, ok
}

func (e *Env) studyCombatEnd(sl *slot, i int) {
	st := sl.fork.study
	r := map[string]any{"study_combat": true, "deal": sl.deal, "game": sl.game, "eligible": st.Seen}
	// Log every source game, including no-opportunities and failed forks.
	defer func() {
		if rec := recover(); rec != nil {
			r["failed"] = "panic"
		}
		e.fork268.write(r)
	}()
	if st.Root == nil {
		return
	}
	c := st.Combat.(*studyCombatState)
	if len(c.Base.Actions) == 0 {
		r["failed"] = "empty baseline declaration"
		return
	}
	root := st.Root
	studyWithRoot(sl, root, func() {
		r["step"], r["seat"], r["kind"] = root.Step, sl.d.Player, lookKindName(sl.d.Kind)
		c.Base.ID = studyID(c.Base.Actions, true)
		seed := splitmix(sl.gameSeed ^ uint64(root.Step+1)*0x9e3779b97f4a7c15)
		t := time.Now()
		usual, err := studyShortlist(sl, i)
		r["usual_generation_ms"] = float64(time.Since(t).Microseconds()) / 1000
		t = time.Now()
		if err != nil {
			r["failed"] = err.Error()
			return
		}
		// Recompute proposal ordering after independently replacing hidden cards.
		redealt := studySaveRoot(sl)
		redealt.State = studyWorld(sl, splitmix(seed^0x73776170))
		redealt.State.StepInto(&redealt.Decision)
		var check []studyPlan
		var chkErr error
		var checkOmit []studyPlan
		studyWithRoot(sl, redealt, func() {
			check, chkErr = studyShortlist(sl, i)
			if chkErr == nil {
				checkOmit = studyOmitted(sl, i, check)
			}
		})
		t = time.Now()
		omitted := studyOmitted(sl, i, usual)
		equal := func(a, b []studyPlan) bool {
			if len(a) != len(b) {
				return false
			}
			for j, p := range a {
				if p.ID != b[j].ID || math.Abs(p.Prob-b[j].Prob) > 1e-6 || p.PublicOK != b[j].PublicOK || p.Public != b[j].Public {
					return false
				}
			}
			return true
		}
		if chkErr != nil || !equal(usual, check) || !equal(omitted, checkOmit) {
			r["failed"] = "hidden swap mismatch"
			return
		}
		r["usual_plans"], r["omitted_plans"] = usual, omitted
		if len(usual) < 2 || len(omitted) == 0 {
			return
		}
		best := slices.Clone(omitted)
		sort.SliceStable(best, func(a, b int) bool {
			p, q := best[a], best[b]
			if p.PublicOK != q.PublicOK {
				return p.PublicOK
			}
			if p.Public != q.Public {
				return studyLess(q.Public, p.Public)
			}
			return p.ID < q.ID
		})
		if !best[0].PublicOK {
			r["unsupported"] = "public combat"
			return
		}
		// Exclude unsupported interactions from both alternative pools.
		allowed := slices.DeleteFunc(slices.Clone(omitted), func(p studyPlan) bool { return !p.PublicOK })
		r["unsupported_plans"] = len(omitted) - len(allowed)
		random := allowed[splitmix(seed^0x72616e646f6d)%uint64(len(allowed))]
		randomList, tacticalList := slices.Clone(usual), slices.Clone(usual)
		randomList[len(usual)-1] = random
		tacticalList[len(usual)-1] = best[0]
		r["generation_ms"] = float64(time.Since(t).Microseconds()) / 1000
		// Same plan slots and independent common proposal worlds. Recompute work
		// separately for each variant so timings measure full candidate budgets.
		worlds := studyInt("C1_COMBAT_WORLDS", sl.e.cfg.OppPlayout)
		if worlds < 1 {
			r["failed"] = "zero scoring worlds"
			return
		}
		lists := [][]studyPlan{usual, randomList, tacticalList}
		choices := map[string]studyPlan{"c1": c.Base}
		scores := map[string]map[string]float64{}
		times := map[string]float64{}
		names := []string{"usual", "random", "tactical"}
		for k, name := range names {
			q := map[string]float64{}
			t = time.Now()
			pick, ok := studyCombatChoose(sl, i, lists[k], splitmix(seed^0x73636f7265), worlds, q)
			times[name] = float64(time.Since(t).Microseconds()) / 1000
			if !ok {
				r["failed"] = "scoring incomplete"
				return
			}
			choices[name], scores[name] = pick, q
		}
		r["score_ms"], r["choices"], r["scores"] = times, choices, scores
		// Identical choices are scored once per referee world, so paired
		// equality is exact. Finishing streams never enter candidate selection.
		outcomes := map[string]map[string][]float64{}
		for model, name := range []string{"second", "primary"} {
			ids := map[string][]float64{}
			out := map[string][]float64{}
			for _, key := range []string{"c1", "usual", "random", "tactical"} {
				p := choices[key]
				if v, ok := ids[p.ID]; ok {
					out[key] = v
					continue
				}
				vals := []float64{}
				for rep := 0; rep < 4; rep++ {
					v, ok := studyFinish(sl, i, p, splitmix(seed^0x66696e697368^uint64(model+1)<<48^uint64(rep+1)), int32(model))
					if !ok {
						r["failed"] = "finish incomplete"
						return
					}
					vals = append(vals, v)
				}
				ids[p.ID], out[key] = vals, vals
			}
			outcomes[name] = out
		}
		r["outcomes"] = outcomes
		// The no-prior diagnostic is pre-score and does not affect choices.
		r["unanchored"] = studyWinner(tacticalList, scores["tactical"], 0, false)
		// Independently finish the union of the shortlist plans in a separate
		// stream. The reader selects the first twenty disagreements in source
		// order; no audit value enters proposal or choice.
		if choices["tactical"].ID != choices["usual"].ID || choices["random"].ID != choices["usual"].ID {
			union := map[string]studyPlan{}
			for _, list := range lists {
				for _, p := range list {
					union[p.ID] = p
				}
			}
			ids := make([]string, 0, len(union))
			for id := range union {
				ids = append(ids, id)
			}
			slices.Sort(ids)
			audit := map[string][]float64{}
			for _, id := range ids {
				p := union[id]
				for rep := 0; rep < 4; rep++ {
					v, ok := studyFinish(sl, i, p, splitmix(seed^0x6175646974^uint64(rep+1)), 1)
					if !ok {
						r["failed"] = "audit finish incomplete"
						return
					}
					audit[id] = append(audit[id], v)
				}
			}
			// Compare the chosen plan's first click against committing to the
			// remaining legal declaration on the same independent deals.
			pick := choices["tactical"]
			first := pick
			first.Actions = first.Actions[:1]
			firstFin := []float64{}
			for rep := 0; rep < 4; rep++ {
				v, ok := studyFinish(sl, i, first, splitmix(seed^0x6175646974^uint64(rep+1)), 1)
				if !ok {
					r["failed"] = "first click audit incomplete"
					return
				}
				firstFin = append(firstFin, v)
			}
			r["audit"], r["audit_first_click"] = audit, firstFin
		}
		if studyInt("C1_COMBAT_VERIFY_SCORE", 1) > 0 {
			p := usual[0]
			var v float64
			var ok bool
			studyWithRoot(sl, redealt, func() {
				_, values, success := studySearchPlans(sl, usual, 1, splitmix(seed^0x73636f7265), worlds)
				v, ok = values[p.ID], success
			})
			if !ok || math.Abs(v-scores["usual"][p.ID]) > 1e-6 {
				r["failed"] = "hidden swap score mismatch"
			}
		}

	})
}
