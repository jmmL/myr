package organic

// Search mode (Config.Search): the caller's model plays through dirac/search,
// the lookahead g011 uses, with the model as the search's evaluator, prior and
// bot. Nothing hand-written picks or proposes a move for a model seat.
//
// Every slot plays its games on its own goroutine. Whenever a model seat
// needs the network (a search leaf, a node's priors, the bot's candidate, a
// raw pick), the slot encodes that position into its row (the same redacted
// view as Step: the deciding player's own view of a search world whose hidden
// cards are dealt from the closed list), marks the row Active and parks.
// SearchStep resumes every parked slot once the caller has written each
// active row's option logits and value (Bind's Logits and Value), and returns
// when every slot has parked again or finished. A slot also parks, with its
// row inactive, after each game end so every end is reported in its own step.
//
// Answers are cached per slot by a hash of the encoded input (the model is a
// pure function of it), so the bot pick, the priors and a leaf value at the
// same position cost one evaluation.

import (
	"errors"
	"math"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/search"
)

// SearchBuffers are the caller's arrays for search mode.
type SearchBuffers struct {
	Model  []int32   // B: the model that must evaluate row i (0 the learner's, 1 the opponent's)
	Logits []float32 // B*O: the caller's option logits for each active row
	Value  []float32 // B: the caller's value (tanh, for the row's deciding seat)
	// Record mode (BindRecord): a row parked with Record[i] > 0 is not an evaluation request but one of the game's
	// real decisions, encoded for training (Active 0). Record 1: Target[i*O:...] holds the search's root visit share
	// per encoded option (the policy target); Record 2: no policy target (an unsearched decision: value only).
	// RootQ is the search's root value for the deciding seat in [0, 1] (Record 1), a diagnostic.
	Record []int32
	Target []float32
	RootQ  []float32
	// BindRecordAct (a4, exp 074): a record row also carries the move taken (its encoded option index), that move's
	// log-probability under the model that chose it (0 for a searched move) and the model's value at the row (tanh,
	// for the deciding seat). With these bound, model 1's seat (a frozen opponent) records nothing, rows with a
	// single option are not recorded, and a play-out seat's searched rows are Record 1 with recordAct's target.
	Act  []int32
	LogP []float32
	Val  []float32
	// BindRecordQ (exp 085, search data for offline training; after BindRecordAct): per encoded option of a record
	// row, LogPi the model's log-probability (every record row), CandQ the mean play-out score in [0, 1] for the
	// deciding seat and CandN the play-out count of each candidate that got play-outs (Record 1); -1 / 0 elsewhere.
	// These let a trainer pick its own target temperature later, instead of Target's fixed PlayoutTargetTau.
	LogPi []float32
	CandQ []float32
	CandN []int32
}

const cacheN = 256

type evalEntry struct {
	key    uint64
	ok     bool
	value  float32
	n      int32
	logits [128]float32
}

// pyEval is a slot's bridge to the caller's model `model` (search.Evaluator, PriorSource and Bot).
type pyEval struct {
	e     *Env
	sl    *slot
	i     int
	model int32
	cache *[cacheN]evalEntry
	cur   *evalEntry
	row   *evalEntry // exp 302: askRow's answer
	wait  func()     // RootPar trees: hand the written row to the slot's coordinator instead of parking the slot
	gs    GoScratch
}

// goAnswer evaluates row i (already encoded) with model's Go network into the search buffers, as the caller would
// have (logits clamped at -30, value tanh for the row's deciding seat). False: model has no Go network.
// want (exp 153): WantLogits, WantValue or WantBoth, the heads the caller reads; the other is left as it was.
func (e *Env) goAnswer(i int, model int32, gs *GoScratch, want int) bool {
	if int(model) >= len(e.gonets) || e.gonets[model] == nil {
		return false
	}
	e.goAnswerNet(i, e.gonets[model], gs, want)
	return true
}

// goAnswerNet answers row i with network n (value into sb.Value, logits into sb.Logits; only the heads in want).
func (e *Env) goAnswerNet(i int, n *GoNet, gs *GoScratch, want int) {
	T, O := e.cfg.Tokens, e.cfg.Options
	b := e.b
	nopt := int(b.NOpt[i])
	v := n.ForwardWant(gs, want, b.TokF[i*T*TokNF:(i+1)*T*TokNF], b.TokI[i*T*TokNI:(i+1)*T*TokNI],
		int(b.NTok[i]), b.GloF[i*GloNF:(i+1)*GloNF], b.GloI[i*GloNI:(i+1)*GloNI], b.OptI[i*O*OptNI:(i+1)*O*OptNI],
		b.OptF[i*O*OptNF:(i+1)*O*OptNF], nopt, b.DeckI[i*DeckK:(i+1)*DeckK], b.DeckN[i*DeckK:(i+1)*DeckK],
		e.sb.Logits[i*O:i*O+nopt])
	if want&WantValue != 0 {
		e.sb.Value[i] = v
	}
}

func (p *pyEval) HasPrior() bool { return true }
func (p *pyEval) PurePick()      {}

// ask evaluates s at d and returns the entry (logits in encoded option order, sl.optMap mapping).
func (p *pyEval) ask(s *dirac.State, d *dirac.Decision) *evalEntry {
	e, sl, i := p.e, p.sl, p.i
	sl.canon = e.canonCombat(p.model) // exp 267: the menu of the model asking
	reader := sl.reader
	sl.reader = uint8(p.model) + 1 // this model answers for both seats
	e.encodeAt(sl, s, d, i, &sl.sst)
	sl.reader = reader
	if e.leafHook != nil {
		e.leafHook(i, s, d)
	}
	key := e.rowHash(i) ^ e.deckHash(i)*0xC2B2AE3D27D4EB4F ^ uint64(p.model+1)*0x9E3779B97F4A7C15 ^ e.gen*0xD6E8FEB86659FD93
	if p.cache == nil { // leanMem: only a seat that asks this way needs one
		p.cache = new([cacheN]evalEntry)
	}
	ent := &p.cache[key&(cacheN-1)]
	sl.sst.Evals++
	if ent.ok && ent.key == key {
		sl.sst.CacheHits++
		return ent
	}
	e.sb.Model[i] = p.model
	if e.goAnswer(i, p.model, &p.gs, WantBoth) { // the cache keeps both heads
		sl.sst.GoEvals++
	} else {
		e.b.Active[i] = 1
		if p.wait != nil {
			p.wait()
		} else {
			sl.park()
		}
	}
	O := e.cfg.Options
	n := int(e.b.NOpt[i])
	ent.key, ent.ok, ent.n, ent.value = key, true, int32(n), e.sb.Value[i]
	copy(ent.logits[:n], e.sb.Logits[i*O:i*O+n])
	return ent
}

// spread writes ent's logits onto d's options (options the encoding truncated get a very low logit).
func (p *pyEval) spread(ent *evalEntry, d *dirac.Decision, out []float32) {
	for k := 0; k < int(d.N) && k < len(out); k++ {
		out[k] = -30
	}
	for j, k := range p.sl.optMap {
		if j < int(ent.n) && k < len(out) {
			out[k] = ent.logits[j]
		}
	}
}

func (p *pyEval) Value(s *dirac.State, d *dirac.Decision, seat uint8) float32 {
	if p.e.cfg.SearchDebug&4 != 0 {
		return 0.5
	}
	v := p.ask(s, d).value
	if p.e.cfg.SearchDebug&1 != 0 {
		v = -v
	}
	if d.Player != seat {
		v = -v
	}
	return (v + 1) / 2
}

func (p *pyEval) Priors(s *dirac.State, d *dirac.Decision, _ []bool, out []float32) {
	p.spread(p.ask(s, d), d, out)
}

// Pick is the model's argmax: the search's candidate 0 and its answer at any unsearched decision.
func (p *pyEval) Pick(s *dirac.State, d *dirac.Decision) int {
	ent := p.ask(s, d)
	best, bv := 0, float32(math.Inf(-1))
	for j, k := range p.sl.optMap {
		if j < int(ent.n) && ent.logits[j] > bv {
			best, bv = k, ent.logits[j]
		}
	}
	return best
}

// modelSeat is a slot's seat played by caller model `model` with `sims` simulations (0: raw policy).
type modelSeat struct {
	ev      *pyEval
	sr      *search.Searcher
	st      search.SeatState
	queue   []dirac.Action
	seed    uint64
	sims    int
	nsrch   int                // searched decisions this game (SampleMoves)
	po      *playout           // play-out search (Config.Playout for model 0, OppPlayout for model 1)
	rp      *rootPar           // root-parallel trees (Config.RootPar)
	look    *lookScratch       // exp 202: the look-ahead player's scratch (Config.LookTau)
	lookFin *lookFinishScratch // exp 209: the logged forks' finish scratch (Config.LookLog)
}

func (e *Env) newModelSeat(sl *slot, i int, model int32, sims int) *modelSeat {
	ev := &pyEval{e: e, sl: sl, i: i, model: model}
	if !leanMem {
		ev.cache = new([cacheN]evalEntry)
	}
	z := &modelSeat{ev: ev, sims: sims}
	if model == 0 && e.cfg.Playout > 0 || model == 1 && e.cfg.OppPlayout > 0 {
		z.po = e.newPlayout(sl, i, ev)
		z.po.K, z.po.SH, z.po.stopZ, z.po.stopEq = e.cfg.Playout, e.cfg.PlayoutHalving, e.cfg.PlayoutStopZ, e.cfg.PlayoutStopEq
		if model == 1 {
			z.po.K, z.po.SH = e.cfg.OppPlayout, e.cfg.OppPlayoutHalving
			z.po.stopZ, z.po.stopEq = e.cfg.OppPlayoutStopZ, e.cfg.OppPlayoutStopEq
		}
		z.po.lookTau = e.playoutLookTau(model)
		z.po.dropZ, z.po.dropFrom, z.po.maxAsks = e.dropRule310(model)
		z.po.stopStep, z.po.earlyZ = e.stopStep319(model)
		ub := e.unbiasedDeal(model)
		keep := e.seenWorlds(model)
		for _, w := range z.po.workers {
			w.dealer.Opts.UnbiasedDeal = ub
			w.dealer.Opts.KeepSeen = keep
		}
		return z
	}
	if sims > 0 {
		opts := search.DefaultOptions()
		opts.Sims, opts.CPUCT, opts.RootLCB = sims, e.cfg.CPUCT, true
		if opts.CPUCT == 0 {
			opts.CPUCT = 0.5
		}
		opts.ClosedList = e.cfg.OppBelief > 0
		if e.cfg.SearchDebug&2 != 0 {
			opts.Kinds.Attackers, opts.Kinds.Blockers = false, false
		}
		// declarations one pick at a time, scored by the model's own option logits (054 round 3: the subset
		// scoring dirac/search uses for g011 assumes independent per-attacker logits and wrecked combat)
		opts.SeqDecl = e.cfg.SearchDebug&64 == 0
		if e.cfg.SearchDebug&16 != 0 {
			opts.PerCreature = search.PerCreatureAttack | search.PerCreatureBlock
		}
		opts.Noise = e.cfg.Noise
		opts.KeepSeen = e.seenWorlds(model) // exp 193
		if err := opts.Validate(); err != nil {
			panic("organic: search options: " + err.Error())
		}
		if e.cfg.RootPar > 1 && model == 0 || e.cfg.OppRootPar > 1 && model == 1 {
			z.rp = e.newRootPar(sl, i, model, opts)
			z.sr = z.rp.trees[0].sr
			return z
		}
		z.sr = search.NewSearcher(opts, ev, ev)
	}
	return z
}

func (z *modelSeat) newGame(bel *search.Belief, seed uint64) {
	z.st, z.queue, z.seed, z.nsrch = search.SeatState{}, z.queue[:0], seed, 0
	if z.sr != nil {
		z.sr.Belief = bel
	}
	if z.po != nil {
		z.po.newGame(bel)
	}
	if z.rp != nil {
		z.rp.newGame(bel)
	}
}

func (z *modelSeat) pick(sl *slot) dirac.Action {
	s, d := &sl.s, &sl.d
	mull := d.Kind == dirac.DkMulligan || d.Kind == dirac.DkChoose && d.Sub == dirac.ChBottom
	if sl.orec != nil && sl.e.cfg.OpenTurns {
		z.turnValue(sl) // exp 200
	}
	if mull {
		if a, ok := z.opening(sl); ok {
			return a
		}
	}
	if act := sl.e.sb != nil && sl.e.sb.Act != nil; act && (z.po != nil || z.sr == nil) {
		// a4 training rows (exp 074): choose first, then record the row with the move taken
		if z.po != nil && !mull && z.searchThis(sl) {
			sl.sst.Searches++
			a := z.asyncPick(sl)
			z.recordAct(sl, a, 0, true)
			return a
		}
		if leanRow && z.po == nil && sl.e.lookTau(z.ev.model) == 0 {
			return z.pickLean(sl) // exp 302
		}
		j, lp := z.sample(sl)
		a := sl.d.Options[sl.optMap[j]]
		z.recordAct(sl, a, lp, false)
		return a
	}
	if z.po != nil && !mull {
		sl.sst.Searches++
		return z.po.pick(z, sl)
	}
	if z.sr == nil || mull {
		z.record(sl, nil)
		return z.raw(sl)
	}
	for len(z.queue) > 0 {
		a := z.queue[0]
		z.queue = z.queue[1:]
		for _, o := range d.Options[:d.N] {
			if o == a {
				return a
			}
		}
	}
	sm := sl.e.cfg.SampleMoves
	z.sr.Opts.Sample = sm < 0 || z.nsrch < sm
	var res *search.Result
	if z.rp != nil {
		res = z.rp.search(sl, z.seed)
	} else {
		res = z.sr.SeatSearch(s, d, z.seed, &z.st)
	}
	if res.Stats.Searched == 1 {
		z.nsrch++
		z.record(sl, res)
	} else {
		z.record(sl, nil)
	}
	sl.sst.Searches++
	sl.sst.Searched += int64(res.Stats.Searched)
	sl.sst.Sims += int64(res.Stats.Simulations)
	z.queue = append(z.queue[:0], res.Acts[:res.NActs]...)
	for len(z.queue) > 0 {
		a := z.queue[0]
		z.queue = z.queue[1:]
		for _, o := range d.Options[:d.N] {
			if o == a {
				return a
			}
		}
	}
	sl.sst.Fallbacks++
	return z.raw(sl)
}

// asyncPick runs the play-out search, out of the lockstep when Config.PlayoutAsync is set (exp 135; as OppAsync):
// the current step stops waiting for the slot, and the slot rejoins a later step once its move is chosen.
func (z *modelSeat) asyncPick(sl *slot) dirac.Action {
	e := sl.e
	if !e.cfg.PlayoutAsync || z.ev.model != 0 {
		return z.po.pick(z, sl)
	}
	sl.busy.Store(true)
	e.wg.Done()
	a := z.po.pick(z, sl)
	sl.busy.Store(false)
	e.ready <- z.ev.i
	<-sl.resume
	return a
}

// searchThis: whether a play-out seat searches this decision (Config.PlayoutFrac; with PlayoutMaxP, exp 135, the
// share depends on how sure the seat's policy is).
func (z *modelSeat) searchThis(sl *slot) bool {
	c := &sl.e.cfg
	f := c.PlayoutFrac
	if c.PlayoutMaxP > 0 {
		low := z.topProb(sl) < c.PlayoutMaxP
		if !low {
			f = c.PlayoutFracHi
		}
		if f <= 0 || f < 1 && float64(sl.next()>>11)/(1<<53) >= f {
			return false
		}
		if low {
			sl.sst.SearchLowP++
		} else {
			sl.sst.SearchHiP++
		}
		return true
	}
	if f <= 0 || f >= 1 {
		return true
	}
	return float64(sl.next()>>11)/(1<<53) < f
}

// topProb: the probability the seat's policy gives its most likely option at the slot's decision (exp 135).
func (z *modelSeat) topProb(sl *slot) float64 {
	ent := z.ev.ask(&sl.s, &sl.d)
	n := int(ent.n)
	if n <= 1 {
		return 1
	}
	mx := ent.logits[0]
	for j := 1; j < n; j++ {
		mx = max(mx, ent.logits[j])
	}
	var sum float64
	for j := 0; j < n; j++ {
		sum += math.Exp(float64(ent.logits[j] - mx))
	}
	return 1 / sum
}

// sample draws the model's move at the slot's decision as raw does, and returns its encoded index and log-probability.
func (z *modelSeat) sample(sl *slot) (int, float32) {
	return z.sampleEnt(sl, z.ev.ask(&sl.s, &sl.d))
}

// sampleEnt is sample from the model's answer ent.
func (z *modelSeat) sampleEnt(sl *slot, ent *evalEntry) (int, float32) {
	n := int(ent.n)
	mx := ent.logits[0]
	for j := 1; j < n; j++ {
		mx = max(mx, ent.logits[j])
	}
	var sum float64
	for j := 0; j < n; j++ {
		sum += math.Exp(float64(ent.logits[j] - mx))
	}
	best := 0
	if x := sl.e.cfg.ExploreMull; x > 0 && z.ev.model == 0 && sl.d.Kind == dirac.DkMulligan && n > 1 &&
		float64(sl.next()>>11)/(1<<53) < x {
		// exp 080: an exploration draw, uniform over the options; the row keeps the policy's own log-probability
		best = int(sl.next() % uint64(n))
		return best, float32(float64(ent.logits[best]-mx) - math.Log(sum))
	}
	if sl.e.cfg.Greedy {
		for j := 1; j < n; j++ {
			if ent.logits[j] > ent.logits[best] {
				best = j
			}
		}
	} else {
		u := float64(sl.next()>>11) / (1 << 53) * sum
		best = n - 1
		for j := 0; j < n; j++ {
			if u -= math.Exp(float64(ent.logits[j] - mx)); u < 0 {
				best = j
				break
			}
		}
	}
	return best, float32(float64(ent.logits[best]-mx) - math.Log(sum))
}

// recordAct parks the slot's real decision, after the move a was chosen, as a record row (Config.Record with
// BindRecordAct; model 0's seats only, two or more options): Act the move's encoded index, Val the model's value,
// LogP the move's log-probability (raw rows, Record 2). A searched row (Record 1) also holds the play-out search's
// improved policy as the target, p'(c) ∝ p(c) exp(Q(c) / PlayoutTargetTau) over the candidates that got play-outs,
// with -1 on every other encoded option (the trainer keeps the model's own probability there), and RootQ = Q of the
// move played, in [0, 1]. Training-only peek targets are written too when bound.
func (z *modelSeat) recordAct(sl *slot, a dirac.Action, lp float32, searched bool) {
	e := sl.e
	if !e.cfg.Record || e.sb.Record == nil || z.ev.model != 0 {
		return
	}
	ent := z.ev.ask(&sl.s, &sl.d) // cached: the root's value
	if ent.n <= 1 {
		return
	}
	e.encodeAt(sl, &sl.s, &sl.d, z.ev.i, &sl.sst)
	z.recordRow(sl, ent, a, lp, searched)
}

// recordRow is recordAct once ent is the model's answer and row i holds the slot's encoded decision.
func (z *modelSeat) recordRow(sl *slot, ent *evalEntry, a dirac.Action, lp float32, searched bool) {
	e, i := sl.e, z.ev.i
	if e.pk != nil {
		e.peek(sl, i)
	}
	O := e.cfg.Options
	inv := make(map[dirac.Action]int, len(sl.optMap))
	for j := 0; j < int(e.b.NOpt[i]) && j < O; j++ {
		inv[sl.d.Options[sl.optMap[j]]] = j
	}
	e.sb.Act[i] = int32(inv[a])
	e.sb.LogP[i] = lp
	e.sb.Val[i] = ent.value
	e.sb.RootQ[i] = 0
	tg := e.sb.Target[i*O : (i+1)*O]
	clear(tg)
	e.sb.Record[i] = 2
	if e.sb.LogPi != nil {
		lpi, cq, cn := e.sb.LogPi[i*O:(i+1)*O], e.sb.CandQ[i*O:(i+1)*O], e.sb.CandN[i*O:(i+1)*O]
		clear(lpi)
		clear(cn)
		for j := range cq {
			cq[j] = -1
		}
		n := min(int(ent.n), int(e.b.NOpt[i]), O)
		mx := ent.logits[0]
		for j := 1; j < n; j++ {
			mx = max(mx, ent.logits[j])
		}
		var sum float64
		for j := 0; j < n; j++ {
			sum += math.Exp(float64(ent.logits[j] - mx))
		}
		ls := math.Log(sum)
		for j := 0; j < n; j++ {
			lpi[j] = float32(float64(ent.logits[j]-mx) - ls)
		}
		if po := z.po; searched && po != nil {
			for c := 0; c < po.C; c++ {
				if j, ok := inv[po.acts[c]]; ok && po.qn[c] > 0 {
					cq[j] = float32(po.qsum[c] / float64(po.qn[c]))
					cn[j] = int32(po.qn[c])
				}
			}
		}
	}
	if po := z.po; searched && po != nil && po.C > 0 && e.cfg.PlayoutGumbel && z.ev.model == 0 {
		// exp 173: Gumbel AlphaZero's completed-Q target over every option, softmax(logit + sigma(completed Q))
		if gumbelTarget(po, ent, i, inv, tg, int(e.b.NOpt[i]), O, a, e) {
			e.sb.Record[i] = 1
			sl.sst.Records++
		}
	} else if po := z.po; searched && po != nil && po.C > 0 {
		tau := e.cfg.PlayoutTargetTau
		if tau <= 0 {
			tau = e.cfg.PlayoutTau
		}
		if tau <= 0 {
			tau = 0.02
		}
		for j := 0; j < int(e.b.NOpt[i]) && j < O; j++ {
			tg[j] = -1
		}
		mx, any := math.Inf(-1), false
		sc := make([]float64, po.C)
		for c := 0; c < po.C; c++ {
			if po.qn[c] == 0 {
				continue
			}
			q := po.qsum[c] / float64(po.qn[c])
			sc[c] = po.prior[c] + q/tau
			mx, any = max(mx, sc[c]), true
			if po.acts[c] == a {
				e.sb.RootQ[i] = float32(q)
			}
		}
		if any {
			var tot float64
			for c := 0; c < po.C; c++ {
				if po.qn[c] > 0 {
					sc[c] = math.Exp(sc[c] - mx)
					tot += sc[c]
				}
			}
			for c := 0; c < po.C; c++ {
				if j, ok := inv[po.acts[c]]; ok && po.qn[c] > 0 {
					tg[j] = float32(sc[c] / tot)
				}
			}
			e.sb.Record[i] = 1
			sl.sst.Records++
		} else {
			clear(tg)
		}
	}
	e.b.Active[i] = 0
	sl.park()
	e.sb.Record[i] = 0
}

// raw samples the model's policy (argmax under Config.Greedy) at the slot's decision.
func (z *modelSeat) raw(sl *slot) dirac.Action {
	ent := z.ev.ask(&sl.s, &sl.d)
	if tau := sl.e.lookTau(z.ev.model); tau > 0 && !lookSkip(&sl.d) && ent.n >= 2 {
		return sl.d.Options[sl.optMap[z.lookMove(sl, ent, tau)]]
	}
	return sl.d.Options[sl.optMap[policyIndex(ent.logits[:ent.n], sl.e.cfg.Greedy || sl.e.cfg.SearchDebug&8 != 0 && z.ev.model == 0, sl)]]
}

func policyIndex(logits []float32, greedy bool, sl *slot) int {
	n := len(logits)
	best := 0
	if greedy {
		for j := 1; j < n; j++ {
			if logits[j] > logits[best] {
				best = j
			}
		}
	} else {
		mx := logits[0]
		for j := 1; j < n; j++ {
			mx = max(mx, logits[j])
		}
		var sum float64
		for j := 0; j < n; j++ {
			sum += math.Exp(float64(logits[j] - mx))
		}
		u := float64(sl.next()>>11) / (1 << 53) * sum
		best = n - 1
		for j := 0; j < n; j++ {
			if u -= math.Exp(float64(logits[j] - mx)); u < 0 {
				best = j
				break
			}
		}
	}
	return best
}

// record parks the slot's real decision as a record row (Config.Record): res's root visits spread onto the
// encoded options as the policy target (Record 1), or with no target (res nil or unsearched: Record 2).
func (z *modelSeat) record(sl *slot, res *search.Result) {
	e := sl.e
	if !e.cfg.Record || e.sb == nil || e.sb.Record == nil {
		return
	}
	i := z.ev.i
	e.encodeAt(sl, &sl.s, &sl.d, i, &sl.sst)
	O := e.cfg.Options
	tg := e.sb.Target[i*O : (i+1)*O]
	for j := range tg {
		tg[j] = 0
	}
	e.sb.Record[i] = 2
	if res != nil && res.Stats.Searched == 1 && res.N > 0 {
		// -1 marks an encoded option no candidate starts with (land plays, which the search never offers beside
		// casts, and options cut by its candidate limit): training keeps the model's own probability there and
		// spreads the candidates' share of it by visits, so an option the search could not weigh is never
		// trained down (054 step B1 lost its land drops that way).
		for j := 0; j < len(sl.optMap) && j < O; j++ {
			tg[j] = -1
		}
		// option index -> encoded index
		inv := make(map[int]int, len(sl.optMap))
		for j, k := range sl.optMap {
			inv[k] = j
		}
		for c := 0; c < res.N; c++ {
			if acts := z.sr.RootCand(c); len(acts) > 0 {
				a := dirac.Action(acts[0])
				for k := 0; k < int(sl.d.N); k++ {
					if sl.d.Options[k] == a {
						if j, ok := inv[k]; ok {
							tg[j] = 0
						}
						break
					}
				}
			}
		}
		var tot float32
		for c := 0; c < res.N; c++ {
			acts := z.sr.RootCand(c)
			if len(acts) == 0 || res.Visits[c] <= 0 {
				continue
			}
			a := dirac.Action(acts[0])
			for k := 0; k < int(sl.d.N); k++ {
				if sl.d.Options[k] == a {
					if j, ok := inv[k]; ok {
						tg[j] += float32(res.Visits[c])
						tot += float32(res.Visits[c])
					}
					break
				}
			}
		}
		if tot > 0 {
			for j := range tg {
				if tg[j] > 0 {
					tg[j] /= tot
				}
			}
			e.sb.Record[i] = 1
			sl.sst.Records++
			e.sb.RootQ[i] = float32(res.RootValue)
		} else {
			for j := range tg {
				tg[j] = 0
			}
		}
	}
	e.b.Active[i] = 0
	sl.park()
	e.sb.Record[i] = 0
}

// BindRecord sets record mode's arrays (Config.Record; after BindSearch).
func (e *Env) BindRecord(record []int32, target, rootQ []float32) error {
	B, O := e.cfg.Batch, e.cfg.Options
	if e.sb == nil {
		return errBind
	}
	if len(record) != B || len(target) != B*O || len(rootQ) != B {
		return errSizes
	}
	e.sb.Record, e.sb.Target, e.sb.RootQ = record, target, rootQ
	return nil
}

// BindRecordAct sets the record rows' move arrays (a4, exp 074; after BindRecord).
func (e *Env) BindRecordAct(act []int32, logp, val []float32) error {
	B := e.cfg.Batch
	if e.sb == nil || e.sb.Record == nil {
		return errBind
	}
	if len(act) != B || len(logp) != B || len(val) != B {
		return errSizes
	}
	e.sb.Act, e.sb.LogP, e.sb.Val = act, logp, val
	return nil
}

// BindRecordQ sets the record rows' per-option arrays (exp 085; after BindRecordAct): B*O each.
func (e *Env) BindRecordQ(logPi, candQ []float32, candN []int32) error {
	B, O := e.cfg.Batch, e.cfg.Options
	if e.sb == nil || e.sb.Act == nil {
		return errBind
	}
	if len(logPi) != B*O || len(candQ) != B*O || len(candN) != B*O {
		return errSizes
	}
	e.sb.LogPi, e.sb.CandQ, e.sb.CandN = logPi, candQ, candN
	return nil
}

// SearchFlush forgets every cached model answer (call between steps after the caller's model changed).
func (e *Env) SearchFlush() { e.gen++ }

// park hands the slot to the caller until SearchStep resumes it.
func (sl *slot) park() {
	if sl.left > 0 && sl.logPark() { // exp 331
		return
	}
	sl.e.wg.Done()
	<-sl.resume
}

// rowHash hashes row i's encoded input.
func (e *Env) rowHash(i int) uint64 {
	T, O := e.cfg.Tokens, e.cfg.Options
	b := e.b
	h := uint64(0xcbf29ce484222325)
	mix := func(x uint64) { h ^= x; h *= 0x100000001b3; h ^= h >> 29 }
	nt, no := int(b.NTok[i]), int(b.NOpt[i])
	mix(uint64(nt))
	mix(uint64(no))
	for _, v := range b.TokF[i*T*TokNF : (i*T+nt)*TokNF] {
		mix(uint64(math.Float32bits(v)))
	}
	for _, v := range b.TokI[i*T*TokNI : (i*T+nt)*TokNI] {
		mix(uint64(uint32(v)))
	}
	for _, v := range b.GloF[i*GloNF : (i+1)*GloNF] {
		mix(uint64(math.Float32bits(v)))
	}
	for _, v := range b.GloI[i*GloNI : (i+1)*GloNI] {
		mix(uint64(uint32(v)))
	}
	for _, v := range b.OptI[i*O*OptNI : (i*O+no)*OptNI] {
		mix(uint64(uint32(v)))
	}
	for _, v := range b.OptF[i*O*OptNF : (i*O+no)*OptNF] {
		mix(uint64(math.Float32bits(v)))
	}
	return h
}

// deckHash hashes row i's own-deck input (exp 099; 0 when empty). Part of the evaluation cache's key: worlds give the
// imagined opponent different lists for the same view. Kept out of rowHash, which tests use as a stand-in model.
func (e *Env) deckHash(i int) uint64 {
	b := e.b
	if b.DeckI == nil {
		return 0
	}
	h := uint64(0)
	for k := i * DeckK; k < (i+1)*DeckK && b.DeckI[k] != 0; k++ {
		h = splitmix(h ^ (uint64(uint32(b.DeckI[k])) | uint64(math.Float32bits(b.DeckN[k]))<<32))
	}
	return h
}

// BindSearch sets search mode's arrays.
func (e *Env) BindSearch(sb *SearchBuffers) error {
	B, O := e.cfg.Batch, e.cfg.Options
	if len(sb.Model) != B || len(sb.Logits) != B*O || len(sb.Value) != B {
		return errSizes
	}
	if O > 128 {
		return errOptions
	}
	e.sb = sb
	return nil
}

// seatModel: the caller model playing seat p of the slot's game (0 the learner's, 1 the opponent's).
func (sl *slot) seatModel(p uint8) int32 {
	if sl.seatRep < 0 || int(p) == sl.seatRep {
		return 0
	}
	return 1
}

// runSlot plays the slot's games until the deals run out.
func (e *Env) runSlot(sl *slot, i int) {
	b := e.b
	for e.newGame(sl) {
		for m := range sl.mseat {
			if sl.mseat[m] == nil {
				sims := e.cfg.Sims
				if m == 1 {
					sims = e.cfg.OppModelSims
				}
				sl.mseat[m] = e.newModelSeat(sl, i, int32(m), sims)
			}
		}
		for p := 0; p < 2; p++ {
			sl.mseat[sl.seatModel(uint8(p))].newGame(sl.m.belief, splitmix(sl.gameSeed^uint64(p+1)*0x9e3779b97f4a7c15))
		}
		if e.fork268 != nil {
			e.forkNewGame(sl) // exp 268: model 1 plays both seats of the source game
		}
		if e.hist277 != nil {
			e.histNewGame(sl) // exp 277 probe B
		}
		func() {
			defer e.recoverSlot(sl, i) // exp 234: an engine panic ends this game, not the process
			for {
				sl.s.StepInto(&sl.d)
				NoteSeen(&sl.s, &sl.d) // exp 193: what this decision shows its chooser (action_visibility.go)
				if sl.d.Kind == dirac.DkNone || sl.steps >= e.cfg.MaxDecisions {
					code := int32(EndNatural)
					if sl.d.Kind != dirac.DkNone {
						code = EndTruncated
					}
					e.finish(sl, i, code)
					if e.fork268 != nil {
						e.forkGameEnd(sl, i)
					}
					sl.sst.Games++
					switch b.EndCode[i] {
					case EndNatural:
						sl.sst.Natural++
					case EndDraw:
						sl.sst.noteDraw(&sl.s)
					case EndTruncated:
						sl.sst.Truncated++
					}
					b.Active[i] = 0
					sl.park() // report the end in a step of its own
					break
				}
				var a dirac.Action
				switch {
				case e.fork268 != nil: // exp 268: the source games are model 1's, forks at sampled decisions
					a = e.forkPick(sl, i)
					sl.sst.Decisions++
				case e.cfg.Opp == OppSelf || int(sl.d.Player) == sl.learner:
					a = sl.mseat[sl.seatModel(sl.d.Player)].pick(sl)
					sl.sst.Decisions++
				case e.cfg.Opp == OppHBot && sl.bot != nil:
					a = sl.d.Options[sl.bot.Pick(&sl.s, &sl.d)]
					sl.sst.OppDecisions++
				case sl.net != nil:
					f := sl.net.fallbacks
					if e.cfg.OppAsync {
						// out of the lockstep: this step stops waiting for the slot; it touches no shared buffer until
						// a later step resumes it
						sl.busy.Store(true)
						e.wg.Done()
						a = sl.net.pick(&sl.s, &sl.d)
						sl.busy.Store(false)
						e.ready <- i
						<-sl.resume
					} else {
						a = sl.net.pick(&sl.s, &sl.d)
					}
					sl.sst.OppFallbacks += int64(sl.net.fallbacks - f)
					sl.sst.OppDecisions++
				default:
					a = sl.d.Options[sl.intn(int(sl.d.N))]
					sl.sst.OppDecisions++
				}
				if e.applyHook != nil {
					e.applyHook(i)
				}
				if e.hist277 != nil {
					e.histNote(sl, a) // exp 277 probe B: reads the state only
				}
				sl.hist = append(sl.hist, a)
				sl.s.Apply(a)
				sl.steps++
			}
		}()
	}
	sl.done = true
	b.Active[i] = 0
	e.wg.Done()
}

// recoverSlot (exp 234): an engine panic inside a search-mode slot's game (train_a4's collectors run here) ends that
// game as truncated, as stepSafe does for Step (exp 227); the slot reports the end and goes on to its next deal. 220
// and 221 died on "kernel: autopay found no plan" here on 20 Dec. A slot that panicked outside the lockstep (busy: an
// OppAsync opponent pick or a PlayoutAsync search) first rejoins a step, as it does once its move is chosen.
func (e *Env) recoverSlot(sl *slot, i int) {
	r := recover()
	if r == nil {
		return
	}
	if sl.busy.Load() {
		sl.busy.Store(false)
		e.ready <- i
		<-sl.resume
	}
	sl.sst.Panics++
	notePanicGame()
	e.logPanic(sl, r)
	b := e.b
	b.EndGame[i], b.EndSeat[i], b.EndDeal[i], b.EndTurns[i] = sl.game, int32(sl.seatRep), int32(sl.deal), 0
	b.EndWinner[i], b.EndCode[i] = -1, EndTruncated
	sl.sst.Games++
	sl.sst.Truncated++
	// exp 298: a panic inside a search leaves its play-out rows mid-game, and the slot's next search would play them on
	// (their scores counted for its own candidates, or no end at all): the next game builds its seats afresh
	sl.mseat = [2]*modelSeat{}
	sl.rp = nil   // and a root-parallel tree's row its state and fork pool (rpSubs makes them again)
	sl.reader = 0 // a panic while a search row was being encoded left it set (ask)
	b.Active[i] = 0
	sl.park() // report the end in a step of its own
}

// SearchReset starts every slot's games and returns when each has parked or finished.
func (e *Env) SearchReset() error {
	if e.b == nil || e.sb == nil {
		return errBind
	}
	e.clearEnds()
	for i := range e.b.Active {
		e.b.Active[i] = 0
	}
	e.mu.Lock()
	e.nextDeal = 0 // fixed deals start over (a Reset before this one took some)
	e.mu.Unlock()
	e.ready = make(chan int, len(e.slots)+1)
	e.wg.Add(len(e.slots))
	for i, sl := range e.slots {
		sl.row = i
		sl.resume = make(chan struct{})
		sl.busy.Store(false)
		go e.runSlot(sl, i)
	}
	e.wg.Wait()
	if !e.anyRow() {
		e.settle(false) // every slot went into the opponent's search: wait until one has a row (or all are done)
	}
	return e.panicStop()
}

// SearchStep resumes every parked slot (the caller has answered each active row) and waits for them to park again.
// It returns once there is something for the caller (an active row or a finished game) or every slot is done, so a
// step with no rows means the deals are over. Before 2026-12-07 a step under OppAsync could end with every resumed
// slot inside the opponent's search and no row; callers read that as the end and scored unfinished games as draws.
func (e *Env) SearchStep() error {
	e.clearEnds()
	for i := range e.b.Active {
		e.b.Active[i] = 0
	}
	e.settle(true)
	return e.panicStop()
}

// rowFor reports whether row i holds something for the caller: a model ask, a game end or a record row.
func (e *Env) rowFor(i int) bool {
	return e.b.Active[i] == 1 || e.b.EndGame[i] >= 0 || e.sb != nil && e.sb.Record != nil && e.sb.Record[i] != 0
}

// anyRow reports whether some slot has parked with a row for the caller.
func (e *Env) anyRow() bool {
	for i := range e.b.Active {
		if e.rowFor(i) {
			return true
		}
	}
	return false
}

// slotHasRow reports whether game slot i parked with a row for the caller: its own, one of its play-out rows, or a
// game end.
func (e *Env) slotHasRow(i int) bool {
	if e.rowFor(i) {
		return true
	}
	if R := e.rows; R > 0 {
		for _, a := range e.b.Active[e.games+i*R : e.games+(i+1)*R] {
			if a == 1 {
				return true
			}
		}
	}
	return false
}

// settle resumes slots until one has a row for the caller or every slot is done. With all set, the first round resumes
// every parked slot; later rounds resume only slots without a row (those back from the opponent's search).
// Config.SettleShare (exp 135/173 follow-up): while slots are thinking outside the lockstep (PlayoutAsync, OppAsync),
// keep waiting for them until this share of the live slots have rows, or Config.SettleMs has passed since the call,
// so each return hands the caller a batch of rows instead of the few that were ready first. 0: return at the first.
func (e *Env) settle(all bool) {
	var go_ []*slot
	var deadline time.Time
	if e.cfg.SettleShare > 0 {
		ms := e.cfg.SettleMs
		if ms <= 0 {
			ms = 50
		}
		deadline = time.Now().Add(time.Duration(ms) * time.Millisecond)
	}
	for {
		go_ = go_[:0]
		busy := 0
		for i, sl := range e.slots {
			switch {
			case sl.done:
			case sl.busy.Load(): // OppAsync: thinking outside the lockstep
				busy++
			case !all && e.slotHasRow(i): // parked with a row: waits for the caller
			default:
				go_ = append(go_, sl)
			}
		}
		if len(go_) == 0 {
			if busy == 0 {
				return
			}
			if e.anyRow() {
				if e.enoughRows(deadline) {
					return
				}
				select { // wait for a thinking slot, but not past the deadline
				case <-e.ready:
				case <-time.After(time.Until(deadline)):
					return
				}
				continue
			}
			<-e.ready // every live slot without a row is thinking: wait for one to finish
			continue
		}
		all = false
		e.wg.Add(len(go_))
		for _, sl := range go_ {
			sl.resume <- struct{}{}
		}
		e.wg.Wait()
		for len(e.ready) > 0 { // drop stale signals (the loop re-reads every slot's state)
			<-e.ready
		}
		if e.anyRow() && e.enoughRows(deadline) {
			return
		}
	}
}

// enoughRows: SettleShare is off, the deadline has passed, or at least SettleShare of the live slots have a row.
func (e *Env) enoughRows(deadline time.Time) bool {
	if e.cfg.SettleShare <= 0 || !time.Now().Before(deadline) {
		return true
	}
	live, rows := 0, 0
	for i, sl := range e.slots {
		if sl.done {
			continue
		}
		live++
		if e.slotHasRow(i) {
			rows++
		}
	}
	return float64(rows) >= e.cfg.SettleShare*float64(live)
}

// searchStats sums the slots' counters.
func (e *Env) searchStats() Stats {
	var t Stats
	for _, sl := range e.slots {
		s := &sl.sst
		t.Games += s.Games
		t.Decisions += s.Decisions
		t.OppDecisions += s.OppDecisions
		t.Natural += s.Natural
		t.Draws += s.Draws
		t.Truncated += s.Truncated
		t.RuleStops += s.RuleStops
		t.CapStops += s.CapStops
		t.PoStalls += s.PoStalls
		t.LookStalls += s.LookStalls
		t.Panics += s.Panics // exp 234
		t.OptTrunc += s.OptTrunc
		t.TokTrunc += s.TokTrunc
		t.DeckTrunc += s.DeckTrunc
		t.OppFallbacks += s.OppFallbacks
		t.Fallbacks += s.Fallbacks
		t.Evals += s.Evals
		t.CacheHits += s.CacheHits
		t.GoEvals += s.GoEvals
		t.CmlEvals += s.CmlEvals
		t.Searches += s.Searches
		t.SearchLowP += s.SearchLowP
		t.SearchHiP += s.SearchHiP
		t.Searched += s.Searched
		t.Sims += s.Sims
		t.Records += s.Records
		t.OpenDec += s.OpenDec
		t.OpenMull += s.OpenMull
		t.BottomDec += s.BottomDec
		t.PoDecisions += s.PoDecisions
		t.PoPlayouts += s.PoPlayouts
		t.PoEvals += s.PoEvals
		t.PoStopTurn += s.PoStopTurn
		t.PoStopDepth += s.PoStopDepth
		t.PoStopEnd += s.PoStopEnd
		t.PoCands += s.PoCands
		t.PoCapped += s.PoCapped
		t.PoMiss += s.PoMiss
		for k := range s.PoByKind {
			t.PoByKind[k] += s.PoByKind[k]
			t.PoOverByKind[k] += s.PoOverByKind[k]
		}
		t.PoQSpread += s.PoQSpread
		t.PoNanos += s.PoNanos
		for k := range s.PoSeatNanos {
			t.PoSeatNanos[k] += s.PoSeatNanos[k]
			t.PoSeatDecisions[k] += s.PoSeatDecisions[k]
			t.PoSeatMaxNanos[k] = max(t.PoSeatMaxNanos[k], s.PoSeatMaxNanos[k])
			for b, n := range s.PoSeatMsHist[k] {
				t.PoSeatMsHist[k][b] += n
			}
		}
		for k := range s.PoMsHist {
			t.PoMsHist[k] += s.PoMsHist[k]
		}
		t.PoSHDecisions += s.PoSHDecisions
		t.PoNestedTrig += s.PoNestedTrig
		t.PoChosenN += s.PoChosenN
		t.PoStopDecisions += s.PoStopDecisions
		t.PoStopWorlds += s.PoStopWorlds
		t.PoStopFull += s.PoStopFull
		t.PoDealOverflow += s.PoDealOverflow
		t.PoSeenKept += s.PoSeenKept
		t.PoSeenOverwrite += s.PoSeenOverwrite
		for k := range 2 { // exp 142
			t.Pc142Calls[k] += s.Pc142Calls[k]
			t.Pc142RepW[k] += s.Pc142RepW[k]
			t.Pc142Hits[k] += s.Pc142Hits[k]
		}
		t.Pc142RepM += s.Pc142RepM
		t.Pc142Moves += s.Pc142Moves
		t.Pc142Fwd += s.Pc142Fwd
		t.B252Calls += s.B252Calls
		t.Lb252Calls += s.Lb252Calls
		t.Lb252Rows += s.Lb252Rows
		t.Lc251Calls += s.Lc251Calls
		t.Lc251Hits += s.Lc251Hits
		t.Lc251Fwd += s.Lc251Fwd
		t.Lc251FwdNs += s.Lc251FwdNs
		t.Lc251Collide += s.Lc251Collide
		t.Lc251Full += s.Lc251Full
		t.Lc251Bytes = max(t.Lc251Bytes, s.Lc251Bytes)
		t.B252Rows += s.B252Rows
		t.Pc142HashNs += s.Pc142HashNs
		t.Pc142CmpNs += s.Pc142CmpNs
		t.Pc142FwdNs += s.Pc142FwdNs
		t.Pc142Collide += s.Pc142Collide
		t.Pc142Stored += s.Pc142Stored
		t.Pc142Full += s.Pc142Full
		t.Pc142Bytes = max(t.Pc142Bytes, s.Pc142Bytes)
		t.LookDec += s.LookDec
		t.LookEvals += s.LookEvals
		t.LookMiss += s.LookMiss
		t.LookEnds += s.LookEnds
		t.LookNanos += s.LookNanos
		t.LookSkip += s.LookSkip
		t.Ext247Combat += s.Ext247Combat
		t.Ext247Stack += s.Ext247Stack
		t.Ext247Reply += s.Ext247Reply
		t.Ext247Greedy += s.Ext247Greedy
		t.Ext247Hits += s.Ext247Hits
		t.Ext247Capped += s.Ext247Capped
		t.LookForks += s.LookForks
		t.ForkDec += s.ForkDec // exp 268
		t.ForkDiff += s.ForkDiff
		t.ForkCtrlDiff += s.ForkCtrlDiff
		t.ForkFins += s.ForkFins
		t.ForkNanos += s.ForkNanos
		t.HistRows += s.HistRows     // exp 277
		t.PoQuietExt += s.PoQuietExt // exp 269
		t.Po2Dec[0] += s.Po2Dec[0]
		t.Po2Dec[1] += s.Po2Dec[1]
		t.Po2Changed += s.Po2Changed
		t.Po2Nanos += s.Po2Nanos
		for k := range s.ShDec {
			for c := range s.ShDec[k] {
				t.ShDec[k][c] += s.ShDec[k][c]
				t.ShDiff[k][c] += s.ShDiff[k][c]
			}
			t.ShRegret[k] += s.ShRegret[k]
			t.ShRegretN[k] += s.ShRegretN[k]
			t.ShPlayouts[k] += s.ShPlayouts[k]
			t.ShFail[k] += s.ShFail[k]
			t.ShNanos[k] += s.ShNanos[k]
		}
	}
	return t
}

var (
	errSizes   = errors.New("organic: search buffer sizes do not match the config")
	errOptions = errors.New("organic: search mode caps Options at 128")
	errBind    = errors.New("organic: Bind and BindSearch first")
)
