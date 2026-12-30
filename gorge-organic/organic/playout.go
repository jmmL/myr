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
	"fmt"
	"math"
	"os"
	"sort"
	"strconv"
	"strings"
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
	sl        *slot // the row's world (sl.s, sl.d) and encoder scratch
	row       int
	job       int // -1 idle
	c         int
	steps     int
	want      int8 // 1 policy, 2 value
	rng       uint64
	nestedHit bool      // exp 103: already triggered once in this outer play-out
	quietExt  bool      // exp 269: this play-out went past its stop point to reach a quiet position
	sg        *slowGame // exp 297: this imagined game's log entry (Config.SlowGames)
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
	look   *lookScratch // exp 202
	c142   c142         // exp 142: probe counts and the answer cache, cleared each searched move
	b252   batch252     // exp 252: the pass's network asks in one call
	p254   *p254        // exp 254 counters (ORGANIC_PPROF=counters)
	lookNs int64        // exp 297: time inside imagined looks this move (Config.SlowLog)
}

type playout struct {
	clair             bool // exp 194: this seat's worlds deal the real hidden cards (Env.clairvoyant)
	inGo              bool // exp 135: this round's rows are answered in Go, so they never show as Active to the caller
	e                 *Env
	ev                *pyEval
	workers           []*poWorker
	dealer            *search.Searcher // worker 0's; dealers deal worlds only (DealWorld), never search
	ndec              int
	K                 int       // play-outs per candidate (Config.Playout, or OppPlayout for model 1's seat)
	gum               []float64 // exp 173: the candidates' Gumbel noise (PlayoutGumbel)
	SH                bool      // sequential halving (exp 066): same K x C play-outs, spent in rounds on the better half
	stopZ, curStopZ   float64   // exp 126: stop once the leader is clear by this many paired standard errors (0: off)
	floor             float64   // exp 158: the root choice's prior floor (probability; 0: off), set by pick
	stopEq, curStopEq float64   // exp 126: also stop when every rival is confidently within ±stopEq of the leader (0: off)
	wv                []float64 // exp 126: world k's score of candidate c at k*C+c (-1: did not run), for the stop rule
	jobC              []int32
	jobK              []int32
	// per decision
	acts  []dirac.Action
	prior []float64
	qsum  []float64
	qn    []int
	val   []float64 // play-out job jb's score (candidate jb % C, play-out jb / C), summed in job order
	got   []bool
	// exp 298: play-out job jb was stopped by the engine and has no score of its own (Config.StallSkip)
	stopped []bool
	// the decision being searched, read by the workers
	root     *slot
	seat     uint8
	C, jobs  int
	ds       uint64
	stopTurn int
	depth    int
	lookTau  float64 // exp 202: imagined moves by the look-ahead player at this temperature (0: off)
	temp     float64 // exp 123: imagined moves sample from softmax(logits / temp) (0 or 1: softmax(logits))
	nested   int     // exp 103: 1=nested 2x4 search at first <80% follow-up, 2=favourite-only control
	dsFix    uint64  // exp 268: with dsFixOn, the next pick's world seed (fork268.go)
	dsFixOn  bool
	quiet    bool         // exp 269: play-outs stop only at quiet positions (quiet269.go)
	capOver  int          // exp 269: the candidate cap for this search (0: Config.PlayoutCap)
	next     atomic.Int64 // next job to start
	// exp 310: the workers' shared caches of imagined-move and look answers (Config.CacheKey128)
	c310, look310 *cache310
	// exp 310 (droprule310.go): the seat's rule for beaten candidates and its limit on network asks
	dropZ    float64
	dropFrom int
	stopStep int     // worlds per round of the stop rule (exp 319)
	earlyZ   float64 // and the standard errors to stop before 8 worlds
	maxAsks  int64
	dropped  []bool // per candidate: beaten, out of this search
	// exp 086: the second opinion being searched (nil: the seat's own model and judge)
	pnet, jnet  *GoNet
	oppMix      []*GoNet // exp 107: per-world simulated opponent networks (nil entry = model 0)
	shL, shSave []float32
	cmlDone     []bool   // exp 159: rows of this step answered by the Core ML server
	slow        *slowRec // exp 297: the searched move being recorded (Config.SlowLog; nil: off)
	stopEqual   bool     // exp 297: the last clear() that held had a rival within ±stopEq rather than beaten
	stopWhy     string   // exp 297: why the last search ended (slowMove.Stop)
	// the second engine (helper.go)
	helped    bool // it has the running search
	helpTold  bool // it was told of the running search, and must be told when that ends
	helpFresh bool // the search's first round has not been divided yet
	jobsAll   int  // imagined games of the running search so far, and those played here
	jobsHere  int
	order     []int32     // the round's jobs to play here (nil: all of them)
	poll      func() bool // a helper's look at its messages: true ends the running jobs
}

func (e *Env) newPlayout(sl *slot, gi int, ev *pyEval) *playout {
	opts := search.DefaultOptions()
	opts.Sims = 1
	opts.ClosedList = true
	clair := e.cfg.PlayoutClairvoyant
	if ev != nil {
		clair = e.clairvoyant(ev.model)
	}
	opts.Clairvoyant = clair
	if err := opts.Validate(); err != nil {
		panic("organic: play-out dealer options: " + err.Error())
	}
	R := e.cfg.PlayoutRows
	W := e.cfg.PlayoutWorkers
	if W <= 0 {
		W = e.cfg.GoThreads
	}
	W = max(1, min(W, R))
	// 2026-12-15: a seat whose model answers in Go (and not through Core ML) steps its rows one at a time per worker
	// and scores jobs in job order, so rows past two per worker only cost memory: each row is a full game slot
	// (~330 KB), and a 25-pair chunk of a two-seat match at 128 rows held 4.2 GB per process (134). Its other rows stay
	// unused; the games are the same (TestPlayoutGoRows). PlayoutAllRows keeps every row (a caller that swaps a Go
	// network out for Python answers mid-run). Exp 245: not with PlayoutBatch (exp 252), whose batch is the worker's
	// waiting rows: capped at two it would batch two positions.
	if m := int(ev.model); !e.cfg.PlayoutAllRows && !e.cfg.PlayoutBatch && m < len(e.cfg.GoNet) && e.cfg.GoNet[m] != "" && e.cmlName(ev.model) == "" {
		R = min(R, 2*W)
	}
	po := &playout{e: e, ev: ev, clair: clair}
	if e.cfg.CacheKey128 {
		po.c310, po.look310 = new(cache310), new(cache310)
	}
	pools := make([]*dirac.ForkPool, W)
	for w := range pools {
		pools[w] = dirac.NewForkPool() // every world of this worker steps on the worker's goroutine
		pw := &poWorker{dealer: search.NewSearcher(opts, ev, ev)}
		pw.dealer.UseForkPool(pools[w])
		po.workers = append(po.workers, pw)
	}
	po.dealer = po.workers[0].dealer
	for r := 0; r < R; r++ {
		sub := &slot{e: e, optMap: make([]int, e.cfg.Options), world: true} // its states are worlds (deck.go)
		sub.canon = ev != nil && e.canonCombat(ev.model)                    // exp 267: the searching model's menu
		if ev != nil {
			sub.reader = uint8(ev.model) + 1
		}
		sub.s.UseForkPool(pools[r%W])
		row := e.games + gi*e.cfg.PlayoutRows + r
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
	if po.dsFixOn { // exp 268: the fork screen's candidate on the source's worlds, or its control on fresh ones
		po.ds = po.dsFix
	}
	depth, turns := cfg.PlayoutDepth, cfg.PlayoutTurns
	if po.ev.model == 1 && cfg.OppPlayoutTurns > 0 { // exp 079: model 1's seat with its own horizon
		depth, turns = cfg.OppPlayoutDepth, cfg.OppPlayoutTurns
	}
	switch {
	case depth == 0:
		depth = 40
	case depth < 0: // exp 125 arm V: no imagined play, the value head scores the first position after the move
		depth = 0
	}
	if turns <= 0 {
		turns = 2
	}
	po.temp = cfg.PlayoutTemp
	if po.ev.model == 1 {
		po.temp = cfg.OppPlayoutTemp
	}
	po.curStopZ, po.curStopEq = po.stopZ, po.stopEq
	tau := cfg.PlayoutTau
	po.floor = cfg.PlayoutPriorFloor
	if po.ev.model == 1 { // exp 158: model 1's own setting
		if cfg.OppPlayoutTau > 0 {
			tau = cfg.OppPlayoutTau
		}
		po.floor = cfg.OppPlayoutPriorFloor
	}
	po.quiet = e.poQuiet(po.ev.model) // exp 269
	po.slowBegin()                    // exp 297
	res := po.search(sl, ent.logits[:n], po.K, turns, depth, tau, po.SH)
	po.slowCollect()
	po.curStopZ, po.curStopEq, po.floor = 0, 0, 0
	if res.capped {
		st.PoCapped++
	}
	if res.halved {
		st.PoSHDecisions++
	}
	if res.worlds > 0 {
		st.PoStopDecisions++
		st.PoStopWorlds += int64(res.worlds)
		st.PoStopFull += int64(po.K)
	}
	po.end142(st) // exp 142: cross-worker repeats; clear the per-move maps
	for _, w := range po.workers {
		st.addPlayout(&w.st)
		w.st = Stats{}
		st.PoDealOverflow += int64(w.dealer.St.DealOverflow)
		st.PoSeenKept += int64(w.dealer.St.SeenKept)
		st.PoSeenOverwrite += int64(w.dealer.St.SeenOverwrite)
		w.dealer.St.DealOverflow, w.dealer.St.SeenKept, w.dealer.St.SeenOverwrite = 0, 0, 0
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
	dt := time.Since(t0).Nanoseconds()
	st.PoNanos += dt
	st.PoMsHist[min(int(dt/50_000_000), len(st.PoMsHist)-1)]++
	if m := int(po.ev.model); m < len(st.PoSeatNanos) {
		st.PoSeatNanos[m] += dt
		st.PoSeatDecisions[m]++
		st.PoSeatMsHist[m][min(int(dt/50_000_000), len(st.PoSeatMsHist[m])-1)]++
		st.PoSeatMaxNanos[m] = max(st.PoSeatMaxNanos[m], dt)
	}
	po.slowWrite(sl, n, res, best, tau, dt)
	if e.pickHook != nil {
		e.pickHook(sl.deal, po.acts[best], po.qsum)
	}
	if cfg.PlayoutDump != "" && !res.halved && res.worlds == 0 {
		po.dump(sl, res, best)
	}
	a := po.acts[best]
	if e.poStage2(po.ev.model) { // exp 269: close finalists get a second, longer look
		if a2, ok := po.stage2(sl, ent.logits[:n], tau, res); ok {
			a = a2
		}
	}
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
	worlds             int // exp 126: worlds played per candidate when the stop rule ran (0: it did not)
}

// search runs one play-out search at sl's pending decision with the given candidate logits (encoded option order,
// sl.optMap), K play-outs per candidate, horizon turns / depth and the world seed po.ds. It leaves the candidates in
// po.acts / po.prior and their scores in po.qsum / po.qn; the workers' counters stay in their w.st for the caller.
func (po *playout) search(sl *slot, logits []float32, K, turns, depth int, tau float64, SH bool) poResult {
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
	if po.capOver > 0 { // exp 269: a second stage's finalists
		capN = po.capOver
	}
	gumbel := cfg.PlayoutGumbel && po.ev.model == 0
	var g []float64 // exp 173: Gumbel noise per encoded option
	if gumbel {
		g = make([]float64, n)
		x := po.ds ^ 0x67756d62656c
		for j := range g {
			x = splitmix(x)
			u := (float64(x>>11) + 0.5) / (1 << 53)
			g[j] = -math.Log(-math.Log(u))
		}
		if n > capN {
			sort.SliceStable(idx, func(a, b int) bool {
				return float64(logits[idx[a]])+g[idx[a]] > float64(logits[idx[b]])+g[idx[b]]
			})
			idx = idx[:capN]
			res.capped = true
		}
	} else if n > capN {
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
	po.gum = po.gum[:0]
	for c, j := range idx {
		a := sl.d.Options[sl.optMap[j]]
		po.acts = append(po.acts, a)
		po.prior = append(po.prior, float64(logits[j]-mx)) // log prior up to a constant
		if gumbel {
			po.gum = append(po.gum, g[j])
		}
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
	if po.floor > 0 { // exp 158: normalise over all n options, then floor each candidate's log prior
		var z float64
		for j := 0; j < n; j++ {
			z += math.Exp(float64(logits[j] - mx))
		}
		lz, lf := math.Log(z), math.Log(po.floor)
		for c := range po.prior {
			po.prior[c] = max(po.prior[c]-lz, lf)
		}
	}

	po.depth = depth
	po.root, po.seat, po.C = sl, sl.d.Player, C
	po.stopTurn = sl.s.Turn() + turns
	po.qsum = append(po.qsum[:0], make([]float64, C)...)
	po.qn = append(po.qn[:0], make([]int, C)...)
	score := func(c int) float64 { // the choice score of a candidate with play-outs
		q := po.qsum[c] / float64(po.qn[c])
		if gumbel {
			return po.gumbelScore(c, q)
		}
		if tau > 0 {
			return po.prior[c] + q/tau
		}
		return q + 1e-9*po.prior[c]
	}
	if gumbel {
		SH = true // Gumbel's allocation is sequential halving
	}
	alive := make([]int, C)
	for c := range alive {
		alive[c] = c
	}
	if z := po.curStopZ; z > 0 && !(SH && C >= 3) {
		// exp 126 stage 2: equal allocation in rounds of step worlds, stopping once the leader is clear
		step := po.stopStep
		po.wv = append(po.wv[:0], make([]float64, K*C)...)
		for i := range po.wv {
			po.wv[i] = -1
		}
		m := 0
		po.stopWhy = "all"
		webStart := time.Now()
		po.dropped = append(po.dropped[:0], make([]bool, C)...)
		po.helpBegin(sl)
		for m < K {
			n := min(step, K-m)
			po.jobC, po.jobK = po.jobC[:0], po.jobK[:0]
			for k := 0; k < n; k++ {
				for _, c := range alive { // every candidate, but for those dropped (exp 310)
					po.jobC = append(po.jobC, int32(c))
					po.jobK = append(po.jobK, int32(m+k))
				}
			}
			po.helpSplit(alive, m, n, K, step)
			po.round(sl)
			for jb, ok := range po.got {
				if ok {
					po.wv[int(po.jobK[jb])*C+int(po.jobC[jb])] = po.val[jb]
				}
			}
			m += n
			if z := po.dropZ; z > 0 && m >= po.dropFrom {
				alive = po.drop310(alive, m, C, tau, po.atLeast319(m, z), score)
			}
			if po.clear(m, C, tau, po.atLeast319(m, z), score) {
				po.stopWhy = "clear"
				if po.stopEqual {
					po.stopWhy = "equal"
				}
				break
			}
			if WebTimeLimit > 0 && m < K && time.Since(webStart) >= WebTimeLimit {
				po.stopWhy = "time"
				break
			}
			if po.maxAsks > 0 && m < K && po.asksBoth() >= po.maxAsks {
				po.stopWhy = "asks"
				break
			}
		}
		po.helpEnd()
		res.worlds = m
	} else if !SH || C < 3 {
		// equal allocation: job jb is candidate jb % C, play-out jb / C (as before 066)
		po.stopWhy = "fixed"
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
		po.stopWhy = "halving"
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
		if gumbel {
			sc = po.gumbelScore(c, q)
		} else if tau > 0 {
			sc = po.prior[c] + q/tau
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

// gumbelScore (exp 173) is g + log prior + sigma(q) for candidate c with mean play-out score q in [0, 1]:
// sigma(q) = (c_visit + max play-outs of any candidate) x c_scale x q, as in Gumbel AlphaZero.
func (po *playout) gumbelScore(c int, q float64) float64 {
	cv, cs := po.e.cfg.GumbelCVisit, po.e.cfg.GumbelCScale
	if cv <= 0 {
		cv = 50
	}
	if cs <= 0 {
		cs = 1
	}
	mn := 0
	for _, k := range po.qn {
		mn = max(mn, k)
	}
	return po.gum[c] + po.prior[c] + (cv+float64(mn))*cs*q
}

// clear (exp 126) reports whether, after m worlds, the leader by choice score beats every other candidate with
// play-outs by more than z standard errors of their paired difference over the worlds both ran, in choice-score
// units (Q/tau), or (po.curStopEq > 0) that candidate's paired Q gap is confidently within ±curStopEq. A rival with
// fewer than 2 shared worlds keeps the search going. tau <= 0 compares raw Q. Matches organic/earlystop_126.py.
func (po *playout) clear(m, C int, tau, z float64, score func(int) float64) bool {
	L := po.leader310(C, score)
	po.stopEqual = false
	if L < 0 {
		return false
	}
	scale := 1.0
	if tau > 0 {
		scale = 1 / tau
	}
	for r := 0; r < C; r++ {
		if r == L || po.qn[r] == 0 || po.dropped[r] {
			continue
		}
		n, s1, se := po.paired(m, C, L, r, scale)
		if n < 2 {
			return false
		}
		if score(L)-score(r) > z*se {
			continue
		}
		if eq := po.curStopEq; eq > 0 && (math.Abs(s1/n)+z*se)/scale < eq { // about equal (in win chance)
			po.stopEqual = true
			continue
		}
		return false
	}
	return true
}

// paired compares candidates L and r over the first m worlds, where both ran: the worlds, the sum of their score
// differences times scale, and the standard error of that difference's mean (n < 2: 0).
func (po *playout) paired(m, C, L, r int, scale float64) (n, s1, se float64) {
	var s2 float64
	for k := 0; k < m; k++ {
		a, b := po.wv[k*C+L], po.wv[k*C+r]
		if a < 0 || b < 0 {
			continue
		}
		d := (a - b) * scale
		n++
		s1 += d
		s2 += d * d
	}
	if n < 2 {
		return n, s1, 0
	}
	vr := (s2 - s1*s1/n) / (n - 1)
	return n, s1, math.Sqrt(max(vr, 0) / n)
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
	ds0, temp0, nested0 := po.ds, po.temp, po.nested
	for k, sh := range cfg.Shadow {
		t0 := time.Now()
		po.pnet, po.jnet, po.oppMix = e.shadows[k].p, e.shadows[k].j, e.shadows[k].opp
		po.nested = sh.Nested
		if po.pnet == nil {
			po.pnet = e.gonets[0]
		}
		if po.jnet == nil {
			po.jnet = po.pnet
		}
		e.goAnswerNet(i, po.pnet, &po.ev.gs, WantBoth) // the second opinion's own odds at the root (the root row is still encoded)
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
		tau := sh.Tau
		if tau <= 0 {
			tau = cfg.PlayoutTau
		}
		po.temp = temp0
		if sh.Temp > 0 {
			po.temp = sh.Temp
		}
		keep := po.workers[0].dealer.Opts.KeepSeen
		for _, w := range po.workers {
			w.dealer.Opts.KeepSeen = keep && !sh.OldWorlds
		}
		res := po.search(sl, po.shL, K, turns, depth, tau, false)
		for _, w := range po.workers {
			w.dealer.Opts.KeepSeen = keep
		}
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
	po.pnet, po.jnet, po.oppMix, po.ds, po.temp, po.nested = nil, nil, nil, ds0, temp0, nested0
	copy(e.sb.Logits[i*O:i*O+n], saveL)
	e.sb.Value[i] = saveV
}

// round plays the jobs in po.jobC / po.jobK (candidate, world) on the workers and adds their scores to qsum / qn.
func (po *playout) round(sl *slot) {
	po.roundReset()
	po.slowRound0() // exp 297
	t0 := time.Now()
	po.play(sl)
	po.helpCollect(sl, time.Since(t0))
	po.sum()
}

// roundReset forgets the last round's scores.
func (po *playout) roundReset() {
	po.jobs = len(po.jobC)
	po.next.Store(0)
	po.val = append(po.val[:0], make([]float64, po.jobs)...)
	po.got = append(po.got[:0], make([]bool, po.jobs)...)
	po.stopped = append(po.stopped[:0], make([]bool, po.jobs)...)
}

// play plays the round's jobs (those in po.order when it is set) on the workers.
func (po *playout) play(sl *slot) {
	e := po.e
	if m := po.ev.model; e.cmlName(m) != "" && int(m) < len(e.gonets) && e.gonets[m] != nil && po.jnet == nil &&
		po.pnet == nil && len(po.oppMix) == 0 && (int(m) >= len(e.judges) || e.judges[m] == nil) &&
		(int(m) >= len(e.rollouts) || e.rollouts[m] == nil) {
		po.cmlRound(sl, m, e.cmlName(m)) // exp 159: Core ML server beside the Go network
	} else if m := po.ev.model; int(m) < len(e.gonets) && e.gonets[m] != nil {
		po.inGo = true
		defer func() { po.inGo = false }()
		// Go network (069): every worker answers its own rows as they ask, with no round trip and no wait for the
		// other workers
		// other answers r with a network other than the seat's own (false: r is the default path)
		other := func(w *poWorker, r *poRow) bool {
			switch {
			case r.want == 2 && po.jnet != nil:
				e.goAnswerNet(r.row, po.jnet, &w.gs, int(r.want)) // exp 086: a second opinion's judge
			case r.want == 1 && len(po.oppMix) > 0 && r.sl.d.Player != po.seat:
				opp := po.oppMix[int(po.jobK[r.job])%len(po.oppMix)]
				if opp == nil {
					opp = e.gonets[0]
				}
				e.goAnswerNet(r.row, opp, &w.gs, int(r.want)) // exp 107: simulated opponent mixture by world
			case r.want == 1 && po.pnet != nil:
				e.goAnswerNet(r.row, po.pnet, &w.gs, int(r.want)) // exp 086: a second opinion's player
			case r.want == 2 && int(m) < len(e.judges) && e.judges[m] != nil:
				e.goAnswerNet(r.row, e.judges[m], &w.gs, int(r.want)) // exp 078: another model's value head judges
			case r.want == 1 && int(m) < len(e.rollouts) && e.rollouts[m] != nil:
				e.goAnswerNet(r.row, e.rollouts[m], &w.gs, int(r.want)) // exp 128: a cheaper network plays the imagined games
			default:
				return false
			}
			return true
		}
		batch := e.cfg.PlayoutBatch // exp 252: the pass's default-path asks in one network call
		po.each(func(w *poWorker) {
			po.fill(w)
			for w.live > 0 {
				if po.poll != nil && po.poll() {
					for _, r := range w.rows {
						r.job, r.want = -1, 0
					}
					w.live = 0
					return
				}
				if batch {
					po.answerBatch252(w, m, func(r *poRow) bool { return other(w, r) })
					po.fill(w)
					continue
				}
				for _, r := range w.rows {
					if r.job >= 0 && r.want != 0 {
						var tn time.Time
						if r.sg != nil {
							tn = time.Now()
						}
						if !other(w, r) {
							po.goAnswer142(w, r, m) // exp 142: e.goAnswer unless the probe or cache is on
						}
						if r.sg != nil { // exp 297
							dn := time.Since(tn).Nanoseconds()
							r.sg.NetNs += dn
							r.sg.Ns += dn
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
}

// sum adds the round's scores to qsum / qn.
func (po *playout) sum() {
	e := po.e
	if e.cfg.StallSkip {
		fillStopped(po.jobK, po.val, po.got, po.stopped)
	}
	// summed in job order, so the result does not depend on which worker ran which job
	for jb, ok := range po.got {
		if ok {
			c := po.jobC[jb]
			po.qsum[c] += po.val[jb]
			po.qn[c]++
			if po.slow != nil && e.cfg.SlowGames {
				po.slow.games[po.slow.base+jb].V = po.val[jb]
			}
		}
	}
}

// each runs f for every worker, on its own goroutine when there are several (on the caller's when one). A panic in any
// worker is raised on the caller's goroutine once all are done (workerpanic.go).
func (po *playout) each(f func(w *poWorker)) {
	if po.slow != nil { // exp 297
		po.slowEach(f)
		return
	}
	if len(po.workers) == 1 {
		f(po.workers[0])
		return
	}
	var wg sync.WaitGroup
	var wp workerPanics
	if prof254On { // exp 254: each worker's busy time against the round's slowest
		ns := make([]int64, len(po.workers))
		t0 := time.Now()
		for i, w := range po.workers {
			wg.Add(1)
			go func(i int, w *poWorker) {
				defer wg.Done()
				defer wp.catch(po.noMoreJobs)
				ti := time.Now()
				f(w)
				ns[i] = time.Since(ti).Nanoseconds()
			}(i, w)
		}
		wg.Wait()
		wp.raise()
		barrier254(ns, time.Since(t0).Nanoseconds())
		return
	}
	for _, w := range po.workers {
		wg.Add(1)
		go func(w *poWorker) {
			defer wg.Done()
			defer wp.catch(po.noMoreJobs)
			f(w)
		}(w)
	}
	wg.Wait()
	wp.raise()
}

// noMoreJobs keeps the workers from starting further jobs of this round: one of them panicked, so the search is lost.
func (po *playout) noMoreJobs() { po.next.Store(int64(po.jobs)) }

func (po *playout) live() int {
	n := 0
	for _, w := range po.workers {
		n += w.live
	}
	return n
}

// fill starts the next jobs on w's idle rows. Exp 279 (Config.PlayoutFairShare = d > 0): a worker runs at most
// ceil(jobs / (d x workers)) play-outs at once, so with many rows per worker (playout_batch keeps them all) the first
// workers to start no longer take the whole round while the others idle; a worker that frees a row takes the next job.
// Which worker or row runs a job never changes its world, its random stream or where its score is summed.
func (po *playout) fill(w *poWorker) {
	quota := len(w.rows)
	jobs := po.jobs
	if po.order != nil {
		jobs = len(po.order)
	}
	if d := po.e.cfg.PlayoutFairShare; d > 0 {
		W := len(po.workers)
		quota = max(1, (jobs+d*W-1)/(d*W))
	}
	for _, r := range w.rows {
		for r.job < 0 && w.live < quota {
			jb := int(po.next.Add(1) - 1)
			if jb >= jobs {
				return
			}
			if po.order != nil {
				jb = int(po.order[jb])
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
	if po.slow != nil { // exp 297
		po.slowStart(r, jb)
		defer slowSpent(r.sg, time.Now())
	}
	c, k := int(po.jobC[jb]), int(po.jobK[jb])
	r.job, r.c, r.steps, r.want, r.nestedHit, r.quietExt = jb, c, 0, 0, false, false
	w.live++
	w.st.PoPlayouts++
	s := &r.sl.s
	t := t254()
	s.CopyFrom(&sl.s)
	var p *p254
	if prof254On {
		p = shard254(&w.p254)
		p.copied(0, sl.s.CopySize())
		t = p.ph(0, phCopy, t)
	}
	a, b := search.RedealSeed(po.ds, k)
	w.dealer.DealWorld(s, po.seat, a, b)
	if p != nil {
		t = p.ph(0, phDeal, t)
	}
	s.StepInto(&r.sl.d)
	if p != nil {
		t = p.ph(0, phRebuild, t)
	}
	a1, ok := matchMove(&sl.s, s, &r.sl.d, po.acts[c])
	if p != nil {
		p.ph(0, phMatch, t)
	}
	if !ok { // the move is not legal in this world (should not happen: the seat sees everything the move names)
		w.st.PoMiss++
		po.slowEnd(r, "illegal")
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
	var p *p254
	t := t254()
	if prof254On {
		p = shard254(&w.p254)
		defer func() { p.ph(0, phForced, t) }() // forced steps: the loop's time, encode excluded (t moves past it)
	}
	for forced := 0; ; forced++ {
		s.StepInto(d)
		if d.Kind == dirac.DkNone || s.Over() {
			st.PoStopEnd++
			if r.sg != nil {
				po.slowEnd(r, slowOver(s, po.seat))
			}
			switch s.Winner() {
			case int8(po.seat):
				po.finish(w, r, 1)
			case -1:
				if gameStopped(s) {
					st.PoStalls++
					if e.cfg.StallSkip { // exp 298: no score of its own (fillStopped)
						po.stopped[r.job] = true
						r.job = -1
						w.live--
						return
					}
				}
				po.finish(w, r, 0.5)
			default:
				po.finish(w, r, 0)
			}
			return
		}
		if forced > 4000 {
			st.PoStopDepth++
			po.slowEnd(r, "forced")
			po.finish(w, r, 0.5)
			return
		}
		stop := s.Turn() >= po.stopTurn || r.steps >= po.depth
		if stop && po.quiet && r.steps < po.depth+defI(e.cfg.PoQuietExtra, 12) && !quietPos(s, d) {
			stop = false // exp 269: play on to a quiet position
			if !r.quietExt {
				r.quietExt = true
				st.PoQuietExt++
			}
		}
		if !stop && d.N == 1 {
			if r.sg != nil {
				r.sg.Forced++
			}
			s.Apply(d.Options[0])
			continue
		}
		if r.sg != nil {
			r.sg.slowMenu(d)
		}
		if stop {
			r.want = 2
			if s.Turn() >= po.stopTurn {
				st.PoStopTurn++
				po.slowEnd(r, "turn")
			} else {
				st.PoStopDepth++
				po.slowEnd(r, "depth")
			}
		} else {
			r.want = 1
		}
		r.sl.m, r.sl.game, r.sl.deal, r.sl.starter, r.sl.startPl = sl.m, sl.game, sl.deal, sl.starter, sl.startPl
		r.sl.worldRoot, r.sl.clair = int8(po.seat), po.clair
		var te int64
		if p != nil {
			te = time.Now().UnixNano()
		}
		e.encodeAt(r.sl, s, d, r.row, st)
		if p != nil {
			now := p.ph(0, phEncode, te)
			p.decisions[0].Add(1)
			t += now - te // the deferred forced-steps timer skips the encode
		}
		if e.leafHook != nil {
			e.leafHook(r.row, s, d)
		}
		e.sb.Model[r.row] = po.ev.model
		if !po.inGo {
			e.b.Active[r.row] = 1 // the caller answers this row (exp 135: rows answered in Go stay hidden from it)
		}
		return
	}
}

// answer takes the model's answer at r's row: the value ends the play-out, the policy samples r's next move from r's
// own random stream.
func (po *playout) answer(w *poWorker, r *poRow) {
	e := po.e
	if r.sg != nil { // exp 297
		defer slowSpent(r.sg, time.Now())
	}
	i := r.row
	if !po.inGo {
		e.b.Active[i] = 0
	}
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
	inv := 1.0 // exp 123: 1 / play-out temperature
	if t := po.temp; t > 0 && t != 1 {
		inv = 1 / t
	}
	var sum float64
	for _, x := range lg {
		sum += math.Exp(float64(x-m) * inv)
	}
	r.rng = splitmix(r.rng)
	j := nopt - 1
	if r.sl.d.Player == po.seat && !r.nestedHit && nopt > 1 && 1.0/sum < 0.80 {
		r.nestedHit = true
		if po.nested == 0 && po.pnet == nil {
			w.st.PoNestedTrig++
		}
		if po.nested == 1 {
			j = po.nestedPick(w, r, lg)
			r.want = 0
			r.steps++
			at := applyStart()
			r.sl.s.Apply(r.sl.d.Options[r.sl.optMap[j]])
			applied(at)
			po.advance(w, r)
			return
		} else if po.nested == 2 {
			best := 0
			for k := 1; k < nopt; k++ {
				if lg[k] > lg[best] {
					best = k
				}
			}
			r.want = 0
			r.steps++
			at := applyStart()
			r.sl.s.Apply(r.sl.d.Options[r.sl.optMap[best]])
			applied(at)
			po.advance(w, r)
			return
		}
	}
	lookOn := po.lookTau > 0 && nopt > 1
	if lookOn && !e.playoutLookWanted(po.ev.model, &r.sl.d, lg, inv) {
		lookOn = false
		w.st.LookSkip++
	}
	if lookOn {
		if po.slow != nil { // exp 297
			tl := time.Now()
			j = po.lookImagined(w, r, lg, inv)
			dl := time.Since(tl).Nanoseconds()
			w.lookNs += dl
			if r.sg != nil {
				r.sg.LookNs += dl
			}
		} else {
			j = po.lookImagined(w, r, lg, inv)
		}
		r.want = 0
		r.steps++
		at := applyStart()
		r.sl.s.Apply(r.sl.d.Options[r.sl.optMap[j]])
		applied(at)
		po.advance(w, r)
		return
	}
	u := float64(r.rng>>11) / (1 << 53) * sum
	for k, x := range lg {
		if u -= math.Exp(float64(x-m) * inv); u < 0 {
			j = k
			break
		}
	}
	r.want = 0
	r.steps++
	at := applyStart()
	r.sl.s.Apply(r.sl.d.Options[r.sl.optMap[j]])
	applied(at)
	po.advance(w, r)
}

// addPlayout adds the counters a play-out worker keeps (w) to st.
func (st *Stats) addPlayout(w *Stats) {
	for k := range 2 { // exp 142
		st.Pc142Calls[k] += w.Pc142Calls[k]
		st.Pc142RepW[k] += w.Pc142RepW[k]
		st.Pc142Hits[k] += w.Pc142Hits[k]
	}
	st.Pc142Fwd += w.Pc142Fwd
	st.PoQuietExt += w.PoQuietExt // exp 269
	st.B252Calls += w.B252Calls
	st.Lb252Calls += w.Lb252Calls
	st.Lb252Rows += w.Lb252Rows
	st.Lc251Calls += w.Lc251Calls
	st.Lc251Hits += w.Lc251Hits
	st.Lc251Fwd += w.Lc251Fwd
	st.Lc251FwdNs += w.Lc251FwdNs
	st.Lc251Collide += w.Lc251Collide
	st.Lc251Full += w.Lc251Full
	st.Lc251Bytes = max(st.Lc251Bytes, w.Lc251Bytes)
	st.B252Rows += w.B252Rows
	st.Pc142HashNs += w.Pc142HashNs
	st.Pc142CmpNs += w.Pc142CmpNs
	st.Pc142FwdNs += w.Pc142FwdNs
	st.Pc142Collide += w.Pc142Collide
	st.Pc142Stored += w.Pc142Stored
	st.Pc142Full += w.Pc142Full
	st.Pc142Bytes = max(st.Pc142Bytes, w.Pc142Bytes)
	st.PoPlayouts += w.PoPlayouts
	st.PoEvals += w.PoEvals
	st.PoStopTurn += w.PoStopTurn
	st.PoStopDepth += w.PoStopDepth
	st.PoStopEnd += w.PoStopEnd
	st.PoStalls += w.PoStalls
	st.LookStalls += w.LookStalls
	st.PoMiss += w.PoMiss
	st.OptTrunc += w.OptTrunc
	st.TokTrunc += w.TokTrunc
	st.DeckTrunc += w.DeckTrunc
	st.GoEvals += w.GoEvals
	st.CmlEvals += w.CmlEvals
	st.PoNestedTrig += w.PoNestedTrig
	st.LookDec += w.LookDec
	st.LookEvals += w.LookEvals
	st.LookSkip += w.LookSkip
	st.LookMiss += w.LookMiss
	st.LookEnds += w.LookEnds
	st.Ext247Combat += w.Ext247Combat // exp 247
	st.Ext247Stack += w.Ext247Stack
	st.Ext247Reply += w.Ext247Reply
	st.Ext247Greedy += w.Ext247Greedy
	st.Ext247Hits += w.Ext247Hits
	st.Ext247Capped += w.Ext247Capped
}

// nestedPick (exp 103) compares the top-2 options by logit at a <80% follow-up using 4 fresh paired worlds each
// (stopping at po.stopTurn or 8 model decisions), scored with log p + Q / 0.02.
func (po *playout) nestedPick(w *poWorker, r *poRow, lg []float32) int {
	j0, j1 := 0, 1
	if lg[j1] > lg[j0] {
		j0, j1 = j1, j0
	}
	for k := 2; k < len(lg); k++ {
		if lg[k] > lg[j0] {
			j1, j0 = j0, k
		} else if lg[k] > lg[j1] {
			j1 = k
		}
	}
	e := po.e
	net := po.pnet
	if net == nil {
		net = e.gonets[0]
	}
	jnet := po.jnet
	if jnet == nil {
		jnet = net
	}
	O := e.cfg.Options
	cands := [2]int{j0, j1}
	var qsum [2]float64
	var qn [2]int
	var inSl slot
	inSl.m, inSl.game, inSl.deal, inSl.starter, inSl.startPl = r.sl.m, r.sl.game, r.sl.deal, r.sl.starter, r.sl.startPl
	inSl.world, inSl.worldRoot, inSl.clair, inSl.reader = true, int8(po.seat), po.clair, r.sl.reader
	seedBase := splitmix(r.rng ^ 0x9E3779B97F4A7C15)
	for wk := 0; wk < 4; wk++ {
		wa, wb := search.RedealSeed(seedBase, wk)
		for ci, j := range cands {
			inSl.s.CopyFrom(&r.sl.s)
			w.dealer.DealWorld(&inSl.s, po.seat, wa, wb)
			inSl.s.StepInto(&inSl.d)
			a1, ok := matchMove(&r.sl.s, &inSl.s, &inSl.d, r.sl.d.Options[r.sl.optMap[j]])
			if !ok {
				continue
			}
			inSl.s.Apply(a1)
			irng := splitmix(seedBase ^ uint64(wk+1)*0xA24BAED4963EE407)
			steps := 0
			var score float64
			done, skip := false, false
			for forced := 0; !done; forced++ {
				inSl.s.StepInto(&inSl.d)
				if inSl.d.Kind == dirac.DkNone || inSl.s.Over() {
					switch inSl.s.Winner() {
					case int8(po.seat):
						score = 1
					case -1:
						score = 0.5
						skip = e.skipStop(&inSl.s) // exp 298
					default:
						score = 0
					}
					done = true
					break
				}
				if forced > 4000 {
					score = 0.5
					done = true
					break
				}
				if inSl.s.Turn() < po.stopTurn && steps < 8 && inSl.d.N == 1 {
					inSl.s.Apply(inSl.d.Options[0])
					continue
				}
				e.encodeAt(&inSl, &inSl.s, &inSl.d, r.row, &w.st)
				if inSl.s.Turn() >= po.stopTurn || steps >= 8 {
					e.goAnswerNet(r.row, jnet, &w.gs, WantValue)
					w.st.GoEvals++
					v := float64(e.sb.Value[r.row])
					if inSl.d.Player != po.seat {
						v = -v
					}
					score = (v + 1) / 2
					done = true
					break
				}
				e.goAnswerNet(r.row, net, &w.gs, WantLogits)
				w.st.GoEvals++
				nopt := int(e.b.NOpt[r.row])
				ilg := e.sb.Logits[r.row*O : r.row*O+nopt]
				mx := ilg[0]
				for _, x := range ilg[1:] {
					mx = max(mx, x)
				}
				var isum float64
				for _, x := range ilg {
					isum += math.Exp(float64(x - mx))
				}
				irng = splitmix(irng)
				u := float64(irng>>11) / (1 << 53) * isum
				pick := nopt - 1
				for k, x := range ilg {
					if u -= math.Exp(float64(x - mx)); u < 0 {
						pick = k
						break
					}
				}
				steps++
				inSl.s.Apply(inSl.d.Options[inSl.optMap[pick]])
			}
			if skip {
				continue
			}
			qsum[ci] += score
			qn[ci]++
		}
	}
	if qn[0] == 0 || qn[1] == 0 {
		return j0
	}
	tau := e.cfg.PlayoutTau
	if tau <= 0 {
		tau = 0.02
	}
	s0 := float64(lg[j0]) + (qsum[0]/float64(qn[0]))/tau
	s1 := float64(lg[j1]) + (qsum[1]/float64(qn[1]))/tau
	if s1 > s0 {
		return j1
	}
	return j0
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

// dump (exp 126) appends this decision's play-out scores to Config.PlayoutDump as one JSON line (equal allocation
// only: job jb is candidate jb % C, world jb / C).
func (po *playout) dump(sl *slot, res poResult, best int) {
	e := po.e
	var b strings.Builder
	fmt.Fprintf(&b, `{"model":%d,"deal":%d,"turn":%d,"kind":%d,"C":%d,"K":%d,"top":%d,"best":%d,"prior":[`,
		po.ev.model, sl.deal, sl.s.Turn(), res.kind, res.C, po.K, res.top, best)
	for c, p := range po.prior {
		if c > 0 {
			b.WriteByte(',')
		}
		b.WriteString(strconv.FormatFloat(p, 'f', 4, 64))
	}
	b.WriteString(`],"v":[`)
	for jb := range po.val {
		if jb > 0 {
			b.WriteByte(',')
		}
		if jb < len(po.got) && po.got[jb] {
			b.WriteString(strconv.FormatFloat(po.val[jb], 'f', 4, 64))
		} else {
			b.WriteString("-1")
		}
	}
	b.WriteString("]}\n")
	e.dumpMu.Lock()
	defer e.dumpMu.Unlock()
	if e.dumpF == nil {
		f, err := os.OpenFile(e.cfg.PlayoutDump, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
		if err != nil {
			return
		}
		e.dumpF = f
	}
	e.dumpF.WriteString(b.String())
}

// gumbelTarget (exp 173) writes Gumbel AlphaZero's policy target for a searched record row into tg (encoded option
// order): softmax over every option of logit + sigma(completed Q), where an option with play-outs has its mean score
// and one without has v_mix, the paper's blend of the model's value and the prior-weighted mean of the scores the
// search did get. sigma is gumbelScore's. Returns false (tg untouched) when no candidate got a play-out.
func gumbelTarget(po *playout, ent *evalEntry, i int, inv map[dirac.Action]int, tg []float32, nopt, O int,
	a dirac.Action, e *Env) bool {
	n := min(int(ent.n), nopt, O)
	q := make([]float64, n)
	seen := make([]bool, n)
	mn, sumN := 0, 0
	for c := 0; c < po.C; c++ {
		if po.qn[c] == 0 {
			continue
		}
		j, ok := inv[po.acts[c]]
		if !ok || j >= n {
			continue
		}
		q[j], seen[j] = po.qsum[c]/float64(po.qn[c]), true
		mn = max(mn, po.qn[c])
		sumN += po.qn[c]
	}
	if sumN == 0 {
		return false
	}
	mx := ent.logits[0]
	for j := 1; j < n; j++ {
		mx = max(mx, ent.logits[j])
	}
	pr := make([]float64, n)
	var z float64
	for j := 0; j < n; j++ {
		pr[j] = math.Exp(float64(ent.logits[j] - mx))
		z += pr[j]
	}
	var pq, ps float64
	for j := 0; j < n; j++ {
		pr[j] /= z
		if seen[j] {
			pq += pr[j] * q[j]
			ps += pr[j]
		}
	}
	v := (float64(ent.value) + 1) / 2 // tanh value for the deciding seat -> [0, 1], as play-out scores
	vmix := (v + float64(sumN)*pq/ps) / (1 + float64(sumN))
	cv, cs := e.cfg.GumbelCVisit, e.cfg.GumbelCScale
	if cv <= 0 {
		cv = 50
	}
	if cs <= 0 {
		cs = 1
	}
	sc := make([]float64, n)
	best := math.Inf(-1)
	for j := 0; j < n; j++ {
		qj := vmix
		if seen[j] {
			qj = q[j]
		}
		sc[j] = float64(ent.logits[j]) + (cv+float64(mn))*cs*qj
		best = max(best, sc[j])
	}
	var tot float64
	for j := 0; j < n; j++ {
		sc[j] = math.Exp(sc[j] - best)
		tot += sc[j]
	}
	for j := 0; j < n; j++ {
		tg[j] = float32(sc[j] / tot)
	}
	for c := 0; c < po.C; c++ {
		if po.acts[c] == a && po.qn[c] > 0 {
			e.sb.RootQ[i] = float32(po.qsum[c] / float64(po.qn[c]))
		}
	}
	return true
}
