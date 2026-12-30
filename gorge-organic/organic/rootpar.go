package organic

// Root parallelism for a tree-searching model seat (Config.RootPar).
//
// The serial bridge asks the caller's model one position at a time: every simulation parks the game slot for a
// Python round trip (about 2.5 uncached asks per simulation, measured 2026-12-07), so a single game pays the full
// per-call cost of the model for each ask. dirac/search's own batching (Options.Batch) defers only the leaf value,
// while the model's priors and its picks at unsearched decisions are asked mid-walk on the search's shared scratch,
// so it can't group these.
//
// Here a decision runs RootPar independent dirac/search trees, Sims / RootPar simulations each, on their own
// goroutines. Each tree owns one of the game slot's extra rows (Batch = games x (1 + RootPar)) and its own copy of
// the root, encoder scratch, fork pool and answer cache. A tree that needs the model writes its row and waits; the
// slot's goroutine parks once every running tree is waiting or done, so one caller step answers up to RootPar asks.
// Trees never share mutable state: the belief is read-only, and each tree's counters are summed into the slot's
// after the decision.
//
// Choice: the root move with the most visits summed over all trees, among the trees' own choices (so the answer is
// always some tree's complete answer, declarations included). Each tree is weaker than one tree of Sims; whether the
// grouping pays at equal time is measured, not assumed.

import (
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/search"
)

// rpSub is one extra row of a game slot: its encoder scratch and root copy, and the fork pool its tree steps on.
// Both model seats of a slot share the slot's subs (they never search at the same time).
type rpSub struct {
	sl   *slot
	row  int
	pool *dirac.ForkPool
}

type rpTree struct {
	sub    *rpSub
	ev     *pyEval
	sr     *search.Searcher
	st     search.SeatState
	res    *search.Result
	resume chan struct{}
}

type rootPar struct {
	trees []*rpTree
	msg   chan int // from tree k: k (asked: its row is written) or -1-k (finished)
	asked []int
}

// rpSubs returns the first n of game slot gi's extra-row subs, made on first use (a model 1 seat with OppRootPar may
// use fewer rows than the slot owns).
func (e *Env) rpSubs(sl *slot, gi, n int) []*rpSub {
	if sl.rp == nil {
		R := e.rows
		for r := 0; r < R; r++ {
			sub := &slot{e: e, optMap: make([]int, e.cfg.Options)}
			pool := dirac.NewForkPool()
			sub.s.UseForkPool(pool)
			row := e.games + gi*R + r
			e.rowSlot[row] = sub
			sl.rp = append(sl.rp, &rpSub{sl: sub, row: row, pool: pool})
		}
	}
	return sl.rp[:n]
}

// newRootPar builds the seat's trees from opts (its Sims are the decision's total).
func (e *Env) newRootPar(sl *slot, gi int, model int32, opts search.Options) *rootPar {
	n := e.cfg.RootPar
	if model == 1 {
		n = e.cfg.OppRootPar
	}
	subs := e.rpSubs(sl, gi, n)
	R := len(subs)
	rp := &rootPar{msg: make(chan int, R), asked: make([]int, 0, R)}
	total := opts.Sims
	for k, sub := range subs {
		t := &rpTree{sub: sub, resume: make(chan struct{})}
		t.ev = &pyEval{e: e, sl: sub.sl, i: sub.row, model: model, cache: new([cacheN]evalEntry)}
		k := k
		t.ev.wait = func() {
			rp.msg <- k
			<-t.resume
		}
		o := opts
		o.Sims = total / R
		if k < total%R {
			o.Sims++
		}
		if o.Sims < 1 {
			o.Sims = 1
		}
		t.sr = search.NewSearcher(o, t.ev, t.ev)
		t.sr.UseForkPool(sub.pool)
		rp.trees = append(rp.trees, t)
	}
	return rp
}

func (rp *rootPar) newGame(bel *search.Belief) {
	for _, t := range rp.trees {
		t.sr.Belief = bel
		t.st = search.SeatState{}
	}
}

// search runs every tree on sl's pending decision and returns the chosen tree's result, with the decision's
// simulations summed over all trees.
func (rp *rootPar) search(sl *slot, seed uint64) *search.Result {
	var wp workerPanics // a tree that panics still sends its end message, so the others run to theirs
	for k, t := range rp.trees {
		sub := t.sub.sl
		sub.m, sub.game, sub.deal, sub.starter, sub.startPl = sl.m, sl.game, sl.deal, sl.starter, sl.startPl
		sub.s.CopyFrom(&sl.s)
		sub.s.StepInto(&sub.d)
		sd := seed
		if k > 0 {
			sd = splitmix(seed ^ uint64(k)*0xD1B54A32D192ED03)
		}
		go func(k int, t *rpTree, sd uint64) {
			defer func() { rp.msg <- -1 - k }()
			defer wp.catch(nil)
			t.res = t.sr.SeatSearch(&t.sub.sl.s, &t.sub.sl.d, sd, &t.st)
		}(k, t, sd)
	}
	for running := len(rp.trees); running > 0; {
		rp.asked = rp.asked[:0]
		for n := running; n > 0; n-- { // each running tree sends exactly one message per round
			if m := <-rp.msg; m < 0 {
				running--
			} else {
				rp.asked = append(rp.asked, m)
			}
		}
		if len(rp.asked) == 0 {
			continue
		}
		sl.park() // one caller step answers every asked row
		for _, k := range rp.asked {
			rp.trees[k].resume <- struct{}{}
		}
	}
	for _, t := range rp.trees { // the trees' counters (their goroutines are done)
		st := &t.sub.sl.sst
		sl.sst.Evals += st.Evals
		sl.sst.CacheHits += st.CacheHits
		sl.sst.GoEvals += st.GoEvals
		sl.sst.OptTrunc += st.OptTrunc
		sl.sst.TokTrunc += st.TokTrunc
		sl.sst.DeckTrunc += st.DeckTrunc
		*st = Stats{}
	}
	wp.raise()
	return rp.merge()
}

// merge picks the most-visited root move over all trees among the trees' own choices.
func (rp *rootPar) merge() *search.Result {
	best, bestV := 0, int64(-1)
	sims := rp.trees[0].res.Stats.Simulations
	for _, t := range rp.trees[1:] {
		sims += t.res.Stats.Simulations
	}
	for k, t := range rp.trees {
		r := t.res
		if r.Stats.Searched != 1 || r.N == 0 {
			continue
		}
		key := r.Keys[r.Choice]
		var v int64
		for _, u := range rp.trees {
			ur := u.res
			for j := 0; j < ur.N; j++ {
				if ur.Keys[j] == key {
					v += int64(ur.Visits[j])
				}
			}
		}
		if v > bestV {
			best, bestV = k, v
		}
	}
	res := rp.trees[best].res
	res.Stats.Simulations = sims
	return res
}
