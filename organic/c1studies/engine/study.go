package organic

// Experiment-only replay machinery. The hook is installed only in a disposable experiment engine.
import (
	"errors"
	"fmt"
	"math"
	"os"
	"slices"
	"sort"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/search"
)

type studyPlan struct {
	ID            string         `json:"id"`
	Actions       []dirac.Action `json:"actions"`
	Prob          float64        `json:"prob"`
	AttackPower   int            `json:"attack_power"`
	SurvivorPower int            `json:"survivor_power"`
	PublicOK      bool           `json:"public_ok"`
	Public        [4]int         `json:"public_rank"`
	menus         []uint64
}

type studySaved struct {
	State    *dirac.State
	Decision dirac.Decision
	Step     int
	RNG      uint64
}

type studyState struct {
	RivalTurn    int
	RivalKind    dirac.DecisionKind
	RivalChecked bool
	Combat       any

	Changed bool
	Seen    int
	Queue   []dirac.Action
	Root    *studySaved
	Teacher any
	menus   []uint64
}

func studyMode() string { return os.Getenv("C1_STUDY") }

func (e *Env) studyNewGame(sl *slot) {
	if sl.fork == nil {
		sl.fork = &forkSlot{}
	}
	sl.fork.elig, sl.fork.sampled = [2]int{}, [2]int{}
	sl.fork.study = &studyState{}
	// runSlot has already reset each seat's own model; keep these exact seeds.
}

func (e *Env) studyGameEnd(sl *slot, i int) {
	switch studyMode() {
	case "combat":
		e.studyCombatEnd(sl, i)
	case "teacher", "teacher-match", "siblings":
		e.studyTeacherEnd(sl, i)
	}
}

func (e *Env) studyPick(sl *slot, i int) dirac.Action {
	st := sl.fork.study
	if len(st.Queue) > 0 {
		if len(st.menus) > 0 && st.menus[0] == sl.s.DecisionHash(&sl.d) && optIndex(&sl.d, st.Queue[0]) >= 0 {
			a := st.Queue[0]
			st.Queue, st.menus = st.Queue[1:], st.menus[1:]
			return a
		}
		st.Queue, st.menus = nil, nil
		e.fork268.write(map[string]any{"study_interrupted": true, "deal": sl.deal, "step": sl.steps})
	}
	switch studyMode() {
	case "combat":
		return e.studyCombatPick(sl, i)
	case "teacher", "teacher-match", "siblings":
		return e.studyTeacherPick(sl, i)
	case "rival":
		return e.studyRivalPick(sl, i)
	default:
		panic("unrecognized C1_STUDY")
	}
}

func studyCopy(s *dirac.State) *dirac.State {
	c := new(dirac.State)
	c.UseForkPool(dirac.NewForkPool())
	c.CopyFrom(s)
	return c
}

func studySaveRoot(sl *slot) *studySaved {
	return &studySaved{studyCopy(&sl.s), sl.d, sl.steps, sl.rng}
}

func studyWithRoot(sl *slot, root *studySaved, fn func()) {
	back := studySaveRoot(sl)
	defer func() { sl.s.CopyFrom(back.State); sl.d, sl.steps, sl.rng = back.Decision, back.Step, back.RNG }()
	sl.s.CopyFrom(root.State)
	sl.d, sl.steps, sl.rng = root.Decision, root.Step, root.RNG
	fn()
}

func studyID(actions []dirac.Action, combat bool) string {
	ids := slices.Clone(actions)
	if combat {
		ids = slices.DeleteFunc(ids, func(a dirac.Action) bool { return a.Kind() == dirac.AkDone })
		slices.Sort(ids)
	}
	var b strings.Builder
	if combat {
		b.WriteString("combat/")
	}
	for _, a := range ids {
		fmt.Fprintf(&b, "%08x/", uint32(a))
	}
	return b.String()
}

func studyQueue(sl *slot, p studyPlan) dirac.Action {
	if len(p.Actions) == 0 || optIndex(&sl.d, p.Actions[0]) < 0 {
		panic("study invalid first action")
	}
	st := sl.fork.study
	st.Queue = slices.Clone(p.Actions[1:])
	if len(p.menus) == len(p.Actions) {
		st.menus = slices.Clone(p.menus[1:])
	} else {
		st.menus = nil
	}
	return p.Actions[0]
}

func studyPlayPlan(s *dirac.State, p studyPlan) bool {
	var d dirac.Decision
	for _, a := range p.Actions {
		s.StepInto(&d)
		if optIndex(&d, a) < 0 {
			return false
		}
		s.Apply(a)
	}
	return len(p.Actions) > 0
}

func studyCombatRoot(d *dirac.Decision, s *dirac.State) bool {
	if !canonCombatKind(d) {
		return false
	}
	if _, _, begun := s.LastDeclaredPick(); begun {
		return false
	}
	seen := map[dirac.TCode]bool{}
	for _, a := range d.Options[:d.N] {
		switch a.Kind() {
		case dirac.AkAttack:
			if a.Target() != dirac.PlayerCode(1-d.Player) {
				return false
			}
			seen[a.Source()] = true
		case dirac.AkBlock:
			seen[a.Source()] = true
		case dirac.AkDone:
		default:
			return false
		}
	}
	return len(seen) >= 3 && len(seen) <= 10
}

// Encode in the same legal observation and menu as the frozen model. A separate
// scratch slot avoids mutation of the real slot's model state and keeps hidden
// cards out of candidate priors. We re-use the row only during synchronous calls.
func studyPolicy(sl *slot, i int, model int32, s *dirac.State, d *dirac.Decision) ([]dirac.Action, []float64) {
	e := sl.e
	sub := &slot{e: e, m: sl.m, key: sl.key, game: sl.game, deal: sl.deal, learner: sl.learner, seatRep: sl.seatRep, starter: sl.starter, startPl: sl.startPl,
		optMap: make([]int, e.cfg.Options), canon: e.canonCombat(model), world: true, worldRoot: int8(d.Player)}
	var st Stats
	e.encodeAt(sub, s, d, i, &st)
	n := int(e.b.NOpt[i])
	if n == 0 {
		return nil, nil
	}
	lg := make([]float32, e.cfg.Options)
	var gs GoScratch
	e.forwardRow(i, e.gonets[model], &gs, lg, WantLogits)
	mx := slices.Max(lg[:n])
	var sum float64
	as := make([]dirac.Action, n)
	ps := make([]float64, n)
	for j := range n {
		as[j] = d.Options[sub.optMap[j]]
		ps[j] = math.Exp(float64(lg[j] - mx))
		sum += ps[j]
	}
	for j := range n {
		ps[j] /= sum
	}
	return as, ps
}

func studySort(plans []studyPlan) {
	sort.SliceStable(plans, func(a, b int) bool {
		if plans[a].Prob != plans[b].Prob {
			return plans[a].Prob > plans[b].Prob
		}
		return plans[a].ID < plans[b].ID
	})
}

// Search the beam of canonical paths. Equal completed pick sets are deduplicated;
// their highest-probability legal order supplies the replay path.
func studyPlans(sl *slot, i int, model int32, limit int) ([]studyPlan, error) {
	if limit < 1 {
		return nil, errors.New("no plan slots")
	}
	root := &sl.d
	if !canonCombatKind(root) {
		acts, ps := studyPolicy(sl, i, model, &sl.s, root)
		out := make([]studyPlan, len(acts))
		for j, a := range acts {
			out[j] = studyPlan{ID: studyID([]dirac.Action{a}, false), Actions: []dirac.Action{a}, Prob: ps[j], menus: []uint64{sl.s.DecisionHash(root)}}
		}
		studySort(out)
		return out[:min(limit, len(out))], nil
	}
	if !studyCombatRoot(root, &sl.s) {
		return nil, errors.New("unsupported declaration")
	}
	type node struct {
		s     *dirac.State
		path  []dirac.Action
		prob  float64
		menus []uint64
	}
	front := []node{{studyCopy(&sl.s), nil, 1, nil}}
	full := map[string]studyPlan{}
	for depth := 0; depth < 21 && len(front) > 0; depth++ {
		next := map[string]node{}
		for _, nd := range front {
			var d dirac.Decision
			nd.s.StepInto(&d)
			if d.Kind != root.Kind || d.Player != root.Player {
				if len(nd.path) == 0 {
					continue
				}
				id := studyID(nd.path, true)
				p := studyPlan{ID: id, Actions: nd.path, Prob: nd.prob, menus: nd.menus}
				if old, ok := full[id]; !ok || p.Prob > old.Prob {
					full[id] = p
				}
				continue
			}
			as, ps := studyPolicy(sl, i, model, nd.s, &d)
			for j, a := range as {
				if a.Kind() != dirac.AkDone && a.Kind() != dirac.AkAttack && a.Kind() != dirac.AkBlock {
					continue
				}
				path := append(slices.Clone(nd.path), a)
				pr := nd.prob * ps[j]
				id := studyID(path, true)
				menus := append(slices.Clone(nd.menus), nd.s.DecisionHash(&d))
				if a.Kind() == dirac.AkDone {
					p := studyPlan{ID: id, Actions: path, Prob: pr, menus: menus}
					if old, ok := full[id]; !ok || pr > old.Prob {
						full[id] = p
					}
					continue
				}
				if old, ok := next[id]; ok && old.prob >= pr {
					continue
				}
				c := studyCopy(nd.s)
				c.Apply(a)
				next[id] = node{c, path, pr, menus}
			}
		}
		front = front[:0]
		for _, nd := range next {
			front = append(front, nd)
		}
		sort.Slice(front, func(a, b int) bool {
			if front[a].prob != front[b].prob {
				return front[a].prob > front[b].prob
			}
			return studyID(front[a].path, true) < studyID(front[b].path, true)
		})
		if len(front) > max(12, limit) {
			front = front[:max(12, limit)]
		}
	}
	out := make([]studyPlan, 0, len(full))
	for _, p := range full {
		out = append(out, p)
	}
	studySort(out)
	if len(out) == 0 {
		return nil, errors.New("no completed declaration")
	}
	out = out[:min(limit, len(out))]
	for j := range out {
		studyPublic(sl, &out[j])
	}
	return out, nil
}

func studyWorld(sl *slot, seed uint64) *dirac.State {
	s := studyCopy(&sl.s)
	opts := search.DefaultOptions()
	opts.Sims = 1
	opts.ClosedList = true
	opts.UnbiasedDeal = true
	opts.KeepSeen = true
	dealer := search.NewSearcher(opts, nil, nil)
	dealer.Belief = sl.m.belief
	a, b := search.RedealSeed(seed, 0)
	dealer.DealWorld(s, sl.d.Player, a, b)
	return s
}

func studyVerifyPlans(sl *slot, i int, model int32, limit int, plans []studyPlan) bool {
	if sl.m == nil || sl.m.belief == nil {
		return false
	}
	var got []studyPlan
	var err error
	root := studySaveRoot(sl)
	root.State = studyWorld(sl, splitmix(sl.gameSeed^uint64(sl.steps)^0x68696464656e))
	root.State.StepInto(&root.Decision)
	studyWithRoot(sl, root, func() { got, err = studyPlans(sl, i, model, limit) })
	if err != nil || len(got) != len(plans) {
		return false
	}
	for j, p := range plans {
		if p.ID != got[j].ID || math.Abs(p.Prob-got[j].Prob) > 1e-6 || p.PublicOK != got[j].PublicOK || p.Public != got[j].Public {
			return false
		}
	}
	return true
}

// Advance to a quiet combat boundary using only priority passes and mandatory
// legal choices. A nontrivial trigger or damage ordering is unsupported here.
func studyPass(s *dirac.State, stopAtBlocks bool) bool {
	var d dirac.Decision
	turn := s.Turn()
	for range 100 {
		s.StepInto(&d)
		if s.Over() || s.Turn() != turn || s.StepNow() > kop.StepEndCombat {
			return true
		}
		if stopAtBlocks && d.Kind == dirac.DkBlockers {
			return true
		}
		if d.Kind == dirac.DkBlockers {
			return false
		}
		if d.Kind == dirac.DkPriority {
			found := false
			for _, a := range d.Options[:d.N] {
				if a.Kind() == dirac.AkPass {
					s.Apply(a)
					found = true
					break
				}
			}
			if !found {
				return false
			}
			continue
		}
		// Non-priority choices during combat may depend on hidden card effects.
		return false
	}
	return false
}

func studyCreatureCount(s *dirac.State, seat uint8) (n, power int) {
	for _, o := range s.FeatZoneList(seat, kop.ZoneBattlefield, nil) {
		if s.IsCreature(o) {
			n++
			p, _ := s.PowerToughness(o)
			power += max(p, 0)
		}
	}
	return
}

func studyRank(s *dirac.State, seat uint8) (rank [4]int, power int) {
	n, power := studyCreatureCount(s, seat)
	opp, _ := studyCreatureCount(s, 1-seat)
	alive, lethal := 1, 0
	if s.Life(int(seat)) <= 0 {
		alive = 0
	}
	if s.Life(int(1-seat)) <= 0 {
		lethal = 1
	}
	if over, w := s.Terminal(); over && w >= 0 {
		if uint8(w) == seat {
			lethal = 1
		} else {
			alive = 0
		}
	}
	return [4]int{alive, lethal, n - opp, s.Life(int(seat)) - s.Life(int(1-seat))}, power
}

func studyLess(a, b [4]int) bool {
	for j := range a {
		if a[j] != b[j] {
			return a[j] < b[j]
		}
	}
	return false
}

// Enumerate a deterministic bounded set of legal opposing declarations; no new
// spell is cast. Scores are actual kernel damage, including first strike and
// other keywords. Unsupported resolutions are flagged instead of approximated.
func studyPublic(sl *slot, p *studyPlan) {
	if !canonCombatKind(&sl.d) {
		return
	}
	for _, a := range p.Actions {
		if a.Kind() == dirac.AkAttack {
			v, _ := sl.s.PowerToughness(dirac.Obj(a.Source()))
			p.AttackPower += max(v, 0)
		}
	}
	s := studyCopy(&sl.s)
	before := s.RNGDraws()
	if !studyPlayPlan(s, *p) {
		return
	}
	seat := sl.d.Player
	if sl.d.Kind == dirac.DkBlockers {
		if !studyPass(s, false) || s.RNGDraws() != before {
			return
		}
		p.Public, p.SurvivorPower = studyRank(s, seat)
		p.PublicOK = true
		return
	}
	if !studyPass(s, true) || s.RNGDraws() != before {
		return
	}
	var d dirac.Decision
	s.StepInto(&d)
	if d.Kind != dirac.DkBlockers {
		p.Public, p.SurvivorPower = studyRank(s, seat)
		p.PublicOK = true
		return
	}
	seen := map[string]bool{}
	count := 0
	var walk func(*dirac.State, []dirac.Action, int)
	walk = func(w *dirac.State, path []dirac.Action, depth int) {
		if count >= 16 || depth > 20 {
			return
		}
		var d dirac.Decision
		w.StepInto(&d)
		if d.Kind != dirac.DkBlockers {
			id := studyID(path, true)
			if seen[id] {
				return
			}
			seen[id] = true
			if !studyPass(w, false) || w.RNGDraws() != before {
				return
			}
			r, pow := studyRank(w, seat)
			if count == 0 || studyLess(r, p.Public) {
				p.Public, p.SurvivorPower = r, pow
			}
			count++
			return
		}
		as := slices.Clone(d.Options[:d.N])
		slices.SortFunc(as, func(a, b dirac.Action) int {
			if a.Kind() == dirac.AkDone && b.Kind() != dirac.AkDone {
				return -1
			}
			if a.Kind() != dirac.AkDone && b.Kind() == dirac.AkDone {
				return 1
			}
			if a < b {
				return -1
			}
			if a > b {
				return 1
			}
			return 0
		})
		for _, a := range as {
			if count >= 16 {
				return
			}
			child := studyCopy(w)
			child.Apply(a)
			walk(child, append(slices.Clone(path), a), depth+1)
		}
	}
	walk(s, nil, 0)
	p.PublicOK = count > 0
}

// Replay the model's ordinary declaration without changing its random stream or
// search counter. This uses the same model instance to retain its exact settings.
func studyNormalPlan(sl *slot, i int, model int32) (out studyPlan, ok bool) {
	root := studySaveRoot(sl)
	z := sl.mseat[model]
	seed, ndec, stats := z.seed, 0, sl.sst
	if z.po != nil {
		ndec = z.po.ndec
	}
	ns, queue := z.nsrch, slices.Clone(z.queue)
	defer func() {
		sl.s.CopyFrom(root.State)
		sl.d, sl.steps, sl.rng = root.Decision, root.Step, root.RNG
		sl.sst = stats
		z.seed, z.nsrch, z.queue = seed, ns, queue
		if z.po != nil {
			z.po.ndec = ndec
		}
		if recover() != nil {
			ok = false
		}
	}()
	combat := canonCombatKind(&sl.d)
	for range 32 {
		out.menus = append(out.menus, sl.s.DecisionHash(&sl.d))
		a := z.pick(sl)
		if optIndex(&sl.d, a) < 0 {
			return out, false
		}
		out.Actions = append(out.Actions, a)
		if !combat || a.Kind() == dirac.AkDone {
			out.ID = studyID(out.Actions, combat)
			return out, true
		}
		sl.s.Apply(a)
		sl.s.StepInto(&sl.d)
		if sl.d.Kind != root.Decision.Kind || sl.d.Player != root.Decision.Player {
			out.ID = studyID(out.Actions, true)
			return out, true
		}
	}
	return out, false
}

// Re-deal once from the acting player's observation. Give the imagined opponent
// its sampled list, so nested search never sees the real opponent's list.
func studyContinuation(sl *slot, i int, p studyPlan, seed uint64, model int32, horizon int) (res float64, ok bool) {
	if sl.m == nil || sl.m.belief == nil {
		return 0.5, false
	}
	root := studySaveRoot(sl)
	z := sl.mseat[model]
	origM := sl.m
	origStats := sl.sst
	origSeed := z.seed
	origNS := z.nsrch
	origQueue := slices.Clone(z.queue)
	origND := 0
	if z.po != nil {
		origND = z.po.ndec
	}
	defer func() {
		sl.s.CopyFrom(root.State)
		sl.d, sl.steps, sl.rng = root.Decision, root.Step, root.RNG
		sl.m, sl.sst = origM, origStats
		z.seed, z.nsrch, z.queue = origSeed, origNS, origQueue
		if z.po != nil {
			z.po.ndec = origND
		}
		if recover() != nil {
			res, ok = 0.5, false
		}
	}()
	world := studyWorld(sl, seed)
	seat := sl.d.Player
	pm := *sl.m
	var cards [2 * dirac.MaxDeck]dirac.CardID
	n := world.OwnedCards(1-seat, cards[:])
	pm.deck[1-seat] = deckOf(cards[:n], pm.poolOf, nil)
	sl.m = &pm
	sl.s.CopyFrom(world)
	if !studyPlayPlan(&sl.s, p) {
		return 0.5, false
	}
	if z.po != nil {
		z.po.ndec = 0
	}
	z.queue = nil
	z.nsrch = 0
	counts := map[uint64]int{}
	for step := 0; step < 3000; step++ {
		sl.s.StepInto(&sl.d)
		if over, w := sl.s.Terminal(); over {
			if w < 0 {
				return 0.5, true
			}
			if uint8(w) == seat {
				return 1, true
			}
			return 0, true
		}
		if sl.d.Kind == dirac.DkNone || sl.d.N == 0 {
			return 0.5, false
		}
		if horizon > 0 && step >= horizon {
			var st Stats
			e := sl.e
			e.encodeAt(sl, &sl.s, &sl.d, i, &st)
			var gs GoScratch
			lg := make([]float32, e.cfg.Options)
			value := e.forwardRow(i, e.gonets[model], &gs, lg, WantValue)
			if sl.d.Player != seat {
				value = -value
			}
			return float64(value+1) / 2, true
		}
		if sl.d.N == 1 {
			sl.s.Apply(sl.d.Options[0])
			continue
		}
		key := uint64(sl.s.Turn())<<16 | uint64(sl.d.Player)<<8 | uint64(sl.d.Kind)
		count := counts[key]
		counts[key] = count + 1
		luck := splitmix(seed ^ splitmix(key<<24^uint64(count)))
		sl.rng = luck
		z.seed = luck
		if z.po != nil {
			z.po.ndec = 0
		}
		var a dirac.Action
		if horizon > 0 {
			as, ps := studyPolicy(sl, i, model, &sl.s, &sl.d)
			if len(as) == 0 {
				return 0.5, false
			}
			u := float64(luck>>11) / (1 << 53)
			a = as[len(as)-1]
			for k, v := range ps {
				u -= v
				if u < 0 {
					a = as[k]
					break
				}
			}
		} else {
			a = z.pick(sl)
		}
		if optIndex(&sl.d, a) < 0 {
			return 0.5, false
		}
		sl.s.Apply(a)
	}
	return 0.5, false
}

func studyFinish(sl *slot, i int, p studyPlan, seed uint64, model int32) (float64, bool) {
	return studyContinuation(sl, i, p, seed, model, 0)
}
func studyScore(sl *slot, i int, p studyPlan, seed uint64, model int32, worlds int) (float64, bool) {
	if worlds < 1 {
		return 0, false
	}
	sum := 0.0
	for k := 0; k < worlds; k++ {
		v, ok := studyContinuation(sl, i, p, splitmix(seed^uint64(k+1)), model, 40)
		if !ok {
			return 0, false
		}
		sum += v
	}
	return sum / float64(worlds), true
}

func studyInt(name string, fallback int) int {
	v, err := strconv.Atoi(os.Getenv(name))
	if err != nil {
		return fallback
	}
	return v
}
