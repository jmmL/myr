package organic

// The shortlist comparison uses exp 324's complete-chain search on the same
// playout engine and model settings as c1, with its shortlist supplied here.
import (
	"math"

	"github.com/adams-shaun/gorge/dirac"
)

func studyPlaySearchChain(root *dirac.State, r *poRow, rest []dirac.Action) bool {
	for _, a := range rest {
		r.sl.s.StepInto(&r.sl.d)
		a1, ok := matchMove(root, &r.sl.s, &r.sl.d, a)
		if !ok {
			return false
		}
		r.sl.s.Apply(a1)
	}
	return true
}

func studySearchPlans(sl *slot, plans []studyPlan, model int32, seed uint64, worlds int) (studyPlan, map[string]float64, bool) {
	z := sl.mseat[model]
	po := z.po
	cfg := &sl.e.cfg
	if po == nil || len(plans) == 0 || worlds < 1 {
		return studyPlan{}, nil, false
	}
	ds, stopz, stopeq, floor, temp, quiet := po.ds, po.curStopZ, po.curStopEq, po.floor, po.temp, po.quiet
	stats := sl.sst
	defer func() {
		po.studyChains = nil
		po.ds, po.curStopZ, po.curStopEq, po.floor, po.temp, po.quiet = ds, stopz, stopeq, floor, temp, quiet
		po.end142(&sl.sst)
		for _, w := range po.workers {
			w.st = Stats{}
		}
		sl.sst = stats
	}()
	po.ds = seed
	po.curStopZ, po.curStopEq = po.stopZ, po.stopEq
	tau := cfg.PlayoutTau
	depth, turns := cfg.PlayoutDepth, cfg.PlayoutTurns
	po.floor = cfg.PlayoutPriorFloor
	po.temp = cfg.PlayoutTemp
	if model == 1 {
		if cfg.OppPlayoutTau > 0 {
			tau = cfg.OppPlayoutTau
		}
		if cfg.OppPlayoutTurns > 0 {
			depth, turns = cfg.OppPlayoutDepth, cfg.OppPlayoutTurns
		}
		po.floor = cfg.OppPlayoutPriorFloor
		po.temp = cfg.OppPlayoutTemp
	}
	if depth == 0 {
		depth = 40
	}
	if depth < 0 {
		depth = 0
	}
	if turns <= 0 {
		turns = 2
	}
	po.quiet = sl.e.poQuiet(model)
	logits := make([]float32, len(plans))
	po.studyChains = make([][]dirac.Action, len(plans))
	for j, p := range plans {
		if len(p.Actions) == 0 {
			return studyPlan{}, nil, false
		}
		logits[j] = float32(math.Log(max(p.Prob, 1e-30)))
		po.studyChains[j] = p.Actions
	}
	result := po.search(sl, logits, worlds, turns, depth, tau, false)
	qs := map[string]float64{}
	for j, p := range plans {
		if po.qn[j] == 0 {
			return studyPlan{}, nil, false
		}
		qs[p.ID] = po.qsum[j] / float64(po.qn[j])
	}
	for _, w := range po.workers {
		if w.st.PoMiss > 0 {
			return studyPlan{}, nil, false
		}
	}
	if result.best < 0 {
		return studyPlan{}, nil, false
	}
	return plans[result.best], qs, true
}
