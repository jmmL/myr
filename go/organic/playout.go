package organic

// Play-out search (exp 060, Ataraxos-style; Config.Playout > 0): model 0's seat chooses each move by playing short
// games forward from every candidate instead of through dirac/search's tree.
//
// At a decision of the seat with two or more encoded options (mulligans and bottoming stay raw):
//   - candidates: every encoded option, land plays included (the model's top PlayoutCap by logit when there are more);
//   - play-out k of candidate c: copy the game, deal what the seat cannot see from the decision seed and k (the tree
//     search's own deal: closed list, or the real hand under PlayoutClairvoyant, a diagnostic), make move c, then let
//     the model play BOTH seats, each sampling from its policy over its own redacted view of that world (the same
//     encoder as real decisions), until the turn counter reaches the root's turn + PlayoutTurns, PlayoutDepth model
//     decisions, or the game's end. Forced decisions (one option) are played without asking the model;
//   - score: 1 / 0 / 0.5 at a game end, else the model's value at the stop point, for the seat;
//   - common deals: play-out k deals the same world and samples from the same random stream for every candidate;
//   - choice: argmax over candidates of log p(c) + Q(c) / PlayoutTau, the one-step KL-anchored improvement of the
//     model's own odds p (PlayoutTau <= 0: the best Q, ties to the higher prior).
//
// Batching: a game slot owns PlayoutRows extra rows (Batch = games x (1 + PlayoutRows); row G + g*R + r is slot g's
// r-th). Each row holds one play-out at a time; all of a slot's live play-outs encode their next position into their
// rows and the slot parks once, so one caller step answers them all. The rows are split among PlayoutWorkers
// goroutines (exp 071), which step their worlds in parallel and, with a Go network, answer their own rows as they ask. Nothing hand-written (hbot, Heuristic,
// HeuristicLeaf) is reachable from here: the model proposes, plays and scores everything.

import (
	"math"
	"sort"
	"sync"
	"sync/atomic"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/search"
)

// play-out decision categories (Stats.PoByKind / PoOverByKind)
const (
	poLand   = 0 // a priority decision with a land play among the candidates
	poCombat = 1 // attackers / blockers
	poCast   = 2 // any other priority decision
	poOther  = 3 // targets, modes, choices, ...
)

type poRow struct {
	sl    *slot // the row's world (sl.s, sl.d) and encoder scratch
	row   int
	job   int // -1 idle
	c     int
	steps int
	want  int8 // 1 policy, 2 value
	rng   uint64
}

// poWorker steps its share of a slot's play-out rows on one goroutine (exp 071, Config.PlayoutWorkers): its rows'
// worlds fork on its own pool, it deals them with its own dealer (a dealer's scratch is not goroutine-safe; the belief
// it reads is shared and read-only), and it counts into its own stats, added to the slot's after each decision.
type poWorker struct {
	rows   []*poRow
	dealer *search.Searcher
	live   int
	st     Stats
	gs     GoScratch
}

type playout struct {
	e       *Env
	ev      *pyEval
	workers []*poWorker
	dealer  *search.Searcher // worker 0's; dealers deal worlds only (DealWorld), never search
	ndec    int
	K       int  // play-outs per candidate (Config.Playout, or OppPlayout for model 1's seat)
	SH      bool // sequential halving (exp 066): same K x C play-outs, spent in rounds on the better half
	jobC    []int32
	jobK    []int32
	// per decision
	acts  []dirac.Action
	prior []float64
	qsum  []float64
	qn    []int
	val   []float64 // play-out job jb's score (candidate jb % C, play-out jb / C), summed in job order
	got   []bool
	// the decision being searched, read by the workers
	root     *slot
	seat     uint8
	C, jobs  int
	ds       uint64
	stopTurn int
	depth    int
	next     atomic.Int64 // next job to start
	// exp 086: the second opinion being searched (nil: the seat's own model and judge)
	pnet, jnet  *GoNet
	shL, shSave []float32
}

func (e *Env) newPlayout(sl *slot, gi int, ev *pyEval) *playout {
	opts := search.DefaultOptions()
	opts.Sims = 1
	opts.ClosedList = true
	opts.Clairvoyant = e.cfg.PlayoutClairvoyant
	if err := opts.Validate(); err != nil {
		panic("organic: play-out dealer options: " + err.Error())
	}
	R := e.cfg.PlayoutRows
	W := e.cfg.PlayoutWorkers
	if W <= 0 {
		W = e.cfg.GoThreads
	}
	W = max(1, min(W, R))
	po := &playout{e: e, ev: ev}
	pools := make([]*dirac.ForkPool, W)
	for w := range pools {
		pools[w] = dirac.NewForkPool() // every world of this worker steps on the worker's goroutine
		pw := &poWorker{dealer: search.NewSearcher(opts, ev, ev)}
		pw.dealer.UseForkPool(pools[w])
		po.workers = append(po.workers, pw)
	}
	po.dealer = po.workers[0].dealer
	for r := 0; r < R; r++ {
		sub := &slot{e: e, optMap: make([]int, e.cfg.Options)}
		sub.s.UseForkPool(pools[r%W])
		row := e.games + gi*R + r
		e.rowSlot[row] = sub
		pw := po.workers[r%W]
		pw.rows = append(pw.rows, &poRow{sl: sub, row: row, job: -1})
	}
	return po
}

func (po *playout) newGame(bel *search.Belief) {
	for _, w := range po.workers {
		w.dealer.Belief = bel
	}
	po.ndec = 0
}

// pick chooses the seat's move at sl's pending decision by play-outs.
func (po *playout) pick(z *modelSeat, sl *slot) dirac.Action {
	e, cfg := po.e, &po.e.cfg
	t0 := time.Now()
	ent := po.ev.ask(&sl.s, &sl.d)
	n := int(ent.n)
	if n <= 1 {
		return sl.d.Options[sl.optMap[0]]
	}
	st := &sl.sst
	po.ndec++
	po.ds = splitmix(z.seed ^ uint64(po.ndec)*0x9E3779B97F4A7C15 ^ 0x706c61796f7574)
	depth, turns := cfg.PlayoutDepth, cfg.PlayoutTurns
	if po.ev.model == 1 && cfg.OppPlayoutTurns > 0 { // exp 079: model 1's seat with its own horizon
		depth, turns = cfg.OppPlayoutDepth, cfg.OppPlayoutTurns
	}
	if depth <= 0 {
		depth = 40
	}
	if turns <= 0 {
		turns = 2
	}
	res := po.search(sl, ent.logits[:n], po.K, turns, depth, po.SH)
	if res.capped {
		st.PoCapped++
	}
	if res.halved {
		st.PoSHDecisions++
	}
	for _, w := range po.workers {
		st.addPlayout(&w.st)
		w.st = Stats{}
	}
	best := res.best
	if best < 0 {
		st.Fallbacks++
		best = res.top
	}
	st.PoDecisions++
	st.PoCands += int64(res.C)
	st.PoByKind[res.kind]++
	if best != res.top {
		st.PoOverByKind[res.kind]++
	}
	st.PoChosenN += int64(po.qn[best])
	st.PoQSpread += res.spread
	st.PoNanos += time.Since(t0).Nanoseconds()
	if e.pickHook != nil {
		e.pickHook(sl.deal, po.acts[best], po.qsum)
	}
	a := po.acts[best]
	if po.ev.model == 0 && len(e.shadows) > 0 {
		po.shadow(sl, a, res.kind, turns, depth)
	}
	return a
}

// poResult is one search's outcome: the chosen candidate (-1: no candidate got a play-out), the model's top
// candidate, the decision's category, the number of candidates, whether they were capped at PlayoutCap, whether
// halving ran, and the max-min Q over the chosen survivors (0 when none).
type poResult struct {
	best, top, kind, C int
	capped, halved     bool
	spread             float64
}

// search runs one play-out search at sl's pending decision with the given candidate logits (encoded option order,
// sl.optMap), K play-outs per candidate, horizon turns / depth and the world seed po.ds. It leaves the candidates in
// po.acts / po.prior and their scores in po.qsum / po.qn; the workers' counters stay in their w.st for the caller.
func (po *playout) search(sl *slot, logits []float32, K, turns, depth int, SH bool) poResult {
	cfg := &po.e.cfg
	n := len(logits)
	var res poResult
	// candidates: encoded options, the model's top PlayoutCap by logit
	idx := make([]int, n)
	for j := range idx {
		idx[j] = j
	}
	capN := cfg.PlayoutCap
	if capN <= 0 {
		capN = 16
	}
	if n > capN {
		sort.SliceStable(idx, func(a, b int) bool { return logits[idx[a]] > logits[idx[b]] })
		idx = idx[:capN]
		res.capped = true
	}
	C := len(idx)
	po.acts, po.prior = po.acts[:0], po.prior[:0]
	mx := logits[0]
	for j := 1; j < n; j++ {
		mx = max(mx, logits[j])
	}
	top, land := 0, false
	for c, j := range idx {
		a := sl.d.Options[sl.optMap[j]]
		po.acts = append(po.acts, a)
		po.prior = append(po.prior, float64(logits[j]-mx)) // log prior up to a constant
		if po.prior[c] > po.prior[top] {
			top = c
		}
		if a.Kind() == dirac.AkPlayLand {
			land = true
		}
	}
	kind := poOther
	switch {
	case sl.d.Kind == dirac.DkAttackers || sl.d.Kind == dirac.DkBlockers:
		kind = poCombat
	case sl.d.Kind == dirac.DkPriority && land:
		kind = poLand
	case sl.d.Kind == dirac.DkPriority:
		kind = poCast
	}
	res.top, res.kind, res.C = top, kind, C

	po.depth = depth
	po.root, po.seat, po.C = sl, sl.d.Player, C
	po.stopTurn = sl.s.Turn() + turns
	po.qsum = append(po.qsum[:0], make([]float64, C)...)
	po.qn = append(po.qn[:0], make([]int, C)...)
	score := func(c int) float64 { // the choice score of a candidate with play-outs
		q := po.qsum[c] / float64(po.qn[c])
		if cfg.PlayoutTau > 0 {
			return po.prior[c] + q/cfg.PlayoutTau
		}
		return q + 1e-9*po.prior[c]
	}
	alive := make([]int, C)
	for c := range alive {
		alive[c] = c
	}
	if !SH || C < 3 {
		// equal allocation: job jb is candidate jb % C, play-out jb / C (as before 066)
		po.jobC, po.jobK = po.jobC[:0], po.jobK[:0]
		for jb := 0; jb < C*K; jb++ {
			po.jobC = append(po.jobC, int32(jb%C))
			po.jobK = append(po.jobK, int32(jb/C))
		}
		po.round(sl)
	} else {
		// sequential halving (Gumbel-AlphaZero's allocation, no noise): ceil(log2 C) rounds share the same K x C
		// play-outs; each round gives every surviving candidate an equal number of new play-outs (its next worlds
		// k, so survivors keep common deals with each other), then keeps the better half by the choice score.
		total := C * K
		rounds := 0
		for n := 1; n < C; n *= 2 {
			rounds++
		}
		nextK := make([]int, C) // each candidate's next world: survivors keep walking the same world sequence
		for rd := 0; rd < rounds && len(alive) > 0; rd++ {
			n := max(1, total/(rounds*len(alive)))
			po.jobC, po.jobK = po.jobC[:0], po.jobK[:0]
			for k := 0; k < n; k++ {
				for _, c := range alive {
					po.jobC = append(po.jobC, int32(c))
					po.jobK = append(po.jobK, int32(nextK[c]+k))
				}
			}
			for _, c := range alive {
				nextK[c] += n
			}
			po.round(sl)
			if rd == rounds-1 {
				break
			}
			live := alive[:0]
			for _, c := range alive {
				if po.qn[c] > 0 {
					live = append(live, c)
				}
			}
			sort.SliceStable(live, func(a, b int) bool { return score(live[a]) > score(live[b]) })
			alive = live[:(len(live)+1)/2]
		}
		res.halved = true
	}

	// choice: log p(c) + Q(c)/tau
	best, bs := -1, math.Inf(-1)
	qmin, qmax := math.Inf(1), math.Inf(-1)
	for _, c := range alive {
		if po.qn[c] == 0 {
			continue
		}
		q := po.qsum[c] / float64(po.qn[c])
		qmin, qmax = min(qmin, q), max(qmax, q)
		var sc float64
		if cfg.PlayoutTau > 0 {
			sc = po.prior[c] + q/cfg.PlayoutTau
		} else {
			sc = q + 1e-9*po.prior[c]
		}
		if sc > bs {
			best, bs = c, sc
		}
	}
	res.best = best
	if qmax >= qmin {
		res.spread = qmax - qmin
	}
	return res
}

// shadow (exp 086) runs Config.Shadow's second-opinion searches at sl's decision after the seat chose main, and counts
// by the decision's category (kind) how often each would have played another move, and how much worse main is by the
// second opinion's own Q. Nothing here touches the game: the searches use the play-out rows only, deal from the
// decision's own seed (or a salted one), and the root row's answer is restored. turns / depth: the main search's.
func (po *playout) shadow(sl *slot, main dirac.Action, kind, turns0, depth0 int) {
	e, cfg := po.e, &po.e.cfg
	st := &sl.sst
	i, O := po.ev.i, cfg.Options
	n := int(e.b.NOpt[i])
	saveL := append(po.shSave[:0], e.sb.Logits[i*O:i*O+n]...)
	po.shSave = saveL
	saveV := e.sb.Value[i]
	ds0 := po.ds
	for k, sh := range cfg.Shadow {
		t0 := time.Now()
		po.pnet, po.jnet = e.shadows[k].p, e.shadows[k].j
		if po.pnet == nil {
			po.pnet = e.gonets[0]
		}
		if po.jnet == nil {
			po.jnet = po.pnet
		}
		e.goAnswerNet(i, po.pnet, &po.ev.gs) // the second opinion's own odds at the root (the root row is still encoded)
		po.shL = append(po.shL[:0], e.sb.Logits[i*O:i*O+n]...)
		K, turns, depth := sh.Playout, sh.Turns, sh.Depth
		if K <= 0 {
			K = po.K
		}
		if turns <= 0 {
			turns = turns0
		}
		if depth <= 0 {
			depth = depth0
		}
		po.ds = ds0
		if sh.Salt != 0 {
			po.ds = splitmix(ds0 ^ sh.Salt*0xC2B2AE3D27D4EB4F)
		}
		res := po.search(sl, po.shL, K, turns, depth, false)
		for _, w := range po.workers {
			st.ShPlayouts[k] += w.st.PoPlayouts
			w.st = Stats{}
		}
		st.ShDec[k][kind]++
		if res.best < 0 {
			st.ShFail[k]++
		} else {
			if po.acts[res.best] != main {
				st.ShDiff[k][kind]++
			}
			for c, a := range po.acts {
				if a == main && po.qn[c] > 0 {
					st.ShRegret[k] += po.qsum[res.best]/float64(po.qn[res.best]) - po.qsum[c]/float64(po.qn[c])
					st.ShRegretN[k]++
					break
				}
			}
		}
		st.ShNanos[k] += time.Since(t0).Nanoseconds()
	}
	po.pnet, po.jnet, po.ds = nil, nil, ds0
	copy(e.sb.Logits[i*O:i*O+n], saveL)
	e.sb.Value[i] = saveV
}

// round plays the jobs in po.jobC / po.jobK (candidate, world) on the workers and adds their scores to qsum / qn.
func (po *playout) round(sl *slot) {
	e := po.e
	po.jobs = len(po.jobC)
	po.next.Store(0)
	po.val = append(po.val[:0], make([]float64, po.jobs)...)
	po.got = append(po.got[:0], make([]bool, po.jobs)...)
	if m := po.ev.model; int(m) < len(e.gonets) && e.gonets[m] != nil {
		// Go network (069): every worker answers its own rows as they ask, with no round trip and no wait for the
		// other workers
		po.each(func(w *poWorker) {
			po.fill(w)
			for w.live > 0 {
				for _, r := range w.rows {
					if r.job >= 0 && r.want != 0 {
						switch {
						case r.want == 2 && po.jnet != nil:
							e.goAnswerNet(r.row, po.jnet, &w.gs) // exp 086: a second opinion's judge
						case r.want == 1 && po.pnet != nil:
							e.goAnswerNet(r.row, po.pnet, &w.gs) // exp 086: a second opinion's player
						case r.want == 2 && int(m) < len(e.judges) && e.judges[m] != nil:
							e.goAnswerNet(r.row, e.judges[m], &w.gs) // exp 078: another model's value head judges
						default:
							e.goAnswer(r.row, m, &w.gs)
						}
						w.st.GoEvals++
						po.answer(w, r)
					}
				}
				po.fill(w)
			}
		})
	} else {
		// the caller answers: each round, the workers encode their rows' next positions and the slot parks once
		po.each(po.fill)
		for po.live() > 0 {
			sl.park()
			po.each(func(w *poWorker) {
				for _, r := range w.rows {
					if r.job >= 0 && r.want != 0 {
						po.answer(w, r)
					}
				}
				po.fill(w)
			})
		}
	}
	// summed in job order, so the result does not depend on which worker ran which job
	for jb, ok := range po.got {
		if ok {
			c := po.jobC[jb]
			po.qsum[c] += po.val[jb]
			po.qn[c]++
		}
	}
}

// each runs f for every worker, on its own goroutine when there are several (on the caller's when one).
func (po *playout) each(f func(w *poWorker)) {
	if len(po.workers) == 1 {
		f(po.workers[0])
		return
	}
	var wg sync.WaitGroup
	for _, w := range po.workers {
		wg.Add(1)
		go func(w *poWorker) {
			defer wg.Done()
			f(w)
		}(w)
	}
	wg.Wait()
}

func (po *playout) live() int {
	n := 0
	for _, w := range po.workers {
		n += w.live
	}
	return n
}

// fill starts the next jobs on w's idle rows.
func (po *playout) fill(w *poWorker) {
	for _, r := range w.rows {
		for r.job < 0 {
			jb := int(po.next.Add(1) - 1)
			if jb >= po.jobs {
				return
			}
			po.start(w, r, jb)
		}
	}
}

func (po *playout) finish(w *poWorker, r *poRow, v float64) {
	po.val[r.job], po.got[r.job] = v, true
	r.job = -1
	w.live--
}

// start puts job jb (candidate po.jobC[jb], play-out po.jobK[jb]) on r: the decision's world k for every candidate,
// and the random stream of k, whichever worker or row runs it.
func (po *playout) start(w *poWorker, r *poRow, jb int) {
	sl := po.root
	c, k := int(po.jobC[jb]), int(po.jobK[jb])
	r.job, r.c, r.steps, r.want = jb, c, 0, 0
	w.live++
	w.st.PoPlayouts++
	s := &r.sl.s
	s.CopyFrom(&sl.s)
	a, b := search.RedealSeed(po.ds, k)
	w.dealer.DealWorld(s, po.seat, a, b)
	s.StepInto(&r.sl.d)
	a1, ok := matchMove(&sl.s, s, &r.sl.d, po.acts[c])
	if !ok { // the move is not legal in this world (should not happen: the seat sees everything the move names)
		w.st.PoMiss++
		r.job = -1
		w.live--
		return
	}
	s.Apply(a1)
	r.rng = splitmix(po.ds ^ uint64(k+1)*0xA24BAED4963EE407)
	po.advance(w, r)
}

// advance runs r's world to its next model decision (encoding it into r's row) or finishes the play-out.
func (po *playout) advance(w *poWorker, r *poRow) {
	e, sl, st := po.e, po.root, &w.st
	s, d := &r.sl.s, &r.sl.d
	for forced := 0; ; forced++ {
		s.StepInto(d)
		if d.Kind == dirac.DkNone || s.Over() {
			st.PoStopEnd++
			switch s.Winner() {
			case int8(po.seat):
				po.finish(w, r, 1)
			case -1:
				po.finish(w, r, 0.5)
			default:
				po.finish(w, r, 0)
			}
			return
		}
		if forced > 4000 {
			st.PoStopDepth++
			po.finish(w, r, 0.5)
			return
		}
		stop := s.Turn() >= po.stopTurn || r.steps >= po.depth
		if !stop && d.N == 1 {
			s.Apply(d.Options[0])
			continue
		}
		if stop {
			r.want = 2
			if s.Turn() >= po.stopTurn {
				st.PoStopTurn++
			} else {
				st.PoStopDepth++
			}
		} else {
			r.want = 1
		}
		r.sl.m, r.sl.game, r.sl.deal, r.sl.starter = sl.m, sl.game, sl.deal, sl.starter
		e.encodeAt(r.sl, s, d, r.row, st)
		if e.leafHook != nil {
			e.leafHook(r.row, s, d)
		}
		e.sb.Model[r.row] = po.ev.model
		e.b.Active[r.row] = 1
		return
	}
}

// answer takes the model's answer at r's row: the value ends the play-out, the policy samples r's next move from r's
// own random stream.
func (po *playout) answer(w *poWorker, r *poRow) {
	e := po.e
	i := r.row
	e.b.Active[i] = 0
	if r.want == 2 {
		v := float64(e.sb.Value[i])
		if r.sl.d.Player != po.seat {
			v = -v
		}
		r.want = 0
		po.finish(w, r, (v+1)/2)
		return
	}
	w.st.PoEvals++
	O := e.cfg.Options
	nopt := int(e.b.NOpt[i])
	lg := e.sb.Logits[i*O : i*O+nopt]
	m := lg[0]
	for _, x := range lg[1:] {
		m = max(m, x)
	}
	var sum float64
	for _, x := range lg {
		sum += math.Exp(float64(x - m))
	}
	r.rng = splitmix(r.rng)
	u := float64(r.rng>>11) / (1 << 53) * sum
	j := nopt - 1
	for k, x := range lg {
		if u -= math.Exp(float64(x - m)); u < 0 {
			j = k
			break
		}
	}
	r.want = 0
	r.steps++
	r.sl.s.Apply(r.sl.d.Options[r.sl.optMap[j]])
	po.advance(w, r)
}

// addPlayout adds the counters a play-out worker keeps (w) to st.
func (st *Stats) addPlayout(w *Stats) {
	st.PoPlayouts += w.PoPlayouts
	st.PoEvals += w.PoEvals
	st.PoStopTurn += w.PoStopTurn
	st.PoStopDepth += w.PoStopDepth
	st.PoStopEnd += w.PoStopEnd
	st.PoMiss += w.PoMiss
	st.OptTrunc += w.OptTrunc
	st.TokTrunc += w.TokTrunc
	st.GoEvals += w.GoEvals
}

// matchMove finds root move a among world's options: the same action, or, for a pick of a card from a zone the deal
// re-orders (a library search: our own library is re-shuffled in every world), the same kind of pick of a card of
// the same name.
func matchMove(root, world *dirac.State, d *dirac.Decision, a dirac.Action) (dirac.Action, bool) {
	for _, o := range d.Options[:d.N] {
		if o == a {
			return o, true
		}
	}
	if a.Kind() != dirac.AkChoose {
		return a, false
	}
	card := root.ObjCard(dirac.Obj(a.Source()))
	for _, o := range d.Options[:d.N] {
		if o.Kind() == a.Kind() && o.Mode() == a.Mode() && o.Target() == a.Target() &&
			world.ObjCard(dirac.Obj(o.Source())) == card {
			return o, true
		}
	}
	return a, false
}
