package organic

// Exp 247: the next crown candidate (myr experiments/2026-12-20_247_reply-look-search.md, section 1b as amended 21 Dec
// from Carbon's review). a8's look-ahead player (look202.go) scores an option by the value one decision after it. That
// reads the value head mid-combat (dirac declares attackers one creature at a time, so after "attack with A" the next
// decision is the same player's attacker menu) and before an opponent's answer. Config.LookExt (per model id) extends
// the look, for both the raw look (LookTau) and the imagined games of a play-out search (PlayoutLookTau):
//
//   - Combat completion. At an attacker or blocker decision, after the option is played on the dealt world, both
//     seats play on greedily (the network's top move, logits only, each from its own view of the dealt world) until
//     combat damage has resolved and the stack is empty (or the turn ends), at most LookExtCombatCap decisions
//     (default 12); then the value is read once at the next decision with two or more options.
//   - Stack completion. When the option leaves something on the stack (or starts casting a spell), both seats play on
//     greedily until that item resolves (the stack is shorter than it was with the item on it), at most
//     LookExtStackCap decisions (default 6).
//   - Reply (exp 212). Otherwise, when the next decision is the opponent's, the opponent's top LookExtReply replies by
//     the network's odds (default 2; negative: off) are each played and run to the next decision, whose values are
//     weighted by the replies' odds renormalised over those played.
//
// LookExtRule (kind -> policy top-probability threshold, as 209's look_rule) picks the decisions that get the extended
// look; the others keep a8's plain one-step look, so a8's look is the floor everywhere. Empty: every looked decision.
// The extended look runs per (world, option) copy, outside exp 252's batched look.
//
// Hidden cards never leak: every copy is re-dealt from the deciding seat's view before the option is played
// (look202.go), and each greedy or reply move is the network's answer from its own seat's view of that dealt world
// (TestLook247HiddenSwap). Off by default: games are unchanged without LookExt (TestLook247OffUnchanged).

import (
	"math"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// ext247 is a look scratch's extra state for exp 247.
type ext247 struct {
	on     bool // this decision gets the extended look
	kind   dirac.DecisionKind
	world2 dirac.State    // a reply branch
	d2     dirac.Decision // its decision
	lg     []float32
	ridx   []int
	racts  []dirac.Action
	rw     []float64
}

func (e *Env) lookExt(m int32) bool {
	return int(m) < len(e.cfg.LookExt) && e.cfg.LookExt[m]
}

// lookExtWanted: does model m's look at decision d (policy logits lg, temperature inverse inv) get the extended look?
func (e *Env) lookExtWanted(m int32, d *dirac.Decision, lg []float32, inv float64) bool {
	if !e.lookExt(m) {
		return false
	}
	t := lookThreshold(e.cfg.LookExtRule, d.Kind)
	if t > 1 {
		return true
	}
	if t <= 0 {
		return false
	}
	return topProb(lg, inv) < t
}

// setExt marks ls's next lookValues call as extended or not (k: the deciding decision's kind).
func (ls *lookScratch) setExt(on bool, k dirac.DecisionKind) {
	if ls.x247 == nil {
		if !on {
			return
		}
		ls.x247 = &ext247{}
		ls.x247.world2.UseForkPool(dirac.NewForkPool())
	}
	ls.x247.on, ls.x247.kind = on, k
}

func (ls *lookScratch) extOn() bool { return ls.x247 != nil && ls.x247.on }

// stackTop: the number of stack items once whatever is being cast is on the stack.
func stackTop(w *dirac.State) int {
	n := w.StackLen()
	if _, _, _, ok := w.Building(); ok {
		n++
	}
	return n
}

// lookNextExt is lookNext with exp 247's extension: ls.world holds the dealt world just after the option was played.
// none: with Config.StallSkip the engine stopped every reply tried, so this world says nothing about the option (a stop
// of ls.world itself is the caller's to skip, as after lookNext).
func (e *Env) lookNextExt(ls *lookScratch, row int, seat uint8, net *GoNet, st *Stats) (v float64, ended, none bool) {
	x := ls.x247
	w := &ls.world
	switch {
	case x.kind == dirac.DkAttackers || x.kind == dirac.DkBlockers:
		st.Ext247Combat++
		turn := w.Turn()
		done := func() bool {
			_, _, _, b := w.Building()
			return w.Turn() != turn || w.StepNow() >= kop.StepEndCombat && w.StackLen() == 0 && !b
		}
		v, ended = e.rollGreedy(ls, row, seat, net, st, done, capOr(e.cfg.LookExtCombatCap, 12))
		return v, ended, false
	case stackTop(w) > 0:
		st.Ext247Stack++
		top, turn := stackTop(w), w.Turn()
		done := func() bool {
			_, _, _, b := w.Building()
			return w.Turn() != turn || !b && w.StackLen() < top
		}
		v, ended = e.rollGreedy(ls, row, seat, net, st, done, capOr(e.cfg.LookExtStackCap, 6))
		return v, ended, false
	}
	v, ended, enc := e.lookStep(ls, row, seat, st)
	if !enc {
		return v, ended, false
	}
	R := e.cfg.LookExtReply
	if R == 0 {
		R = 2
	}
	if R < 0 || ls.d.Player == seat {
		value := e.lookForward251(ls, row, net, st)
		st.LookEvals++
		return lookScore(value, ls.d.Player != seat), false, false
	}
	v, none = e.lookReply247(ls, row, seat, net, st, R)
	return v, false, none
}

// extEncode encodes decision (w, d) of an extended look into row and returns the next phase's start; t is when the
// engine steps before it began (exp 254 counters; both 0 when off).
func (e *Env) extEncode(ls *lookScratch, w *dirac.State, d *dirac.Decision, row int, st *Stats, t int64) int64 {
	if !prof254On {
		e.encodeAt(ls.sub, w, d, row, st)
		return 0
	}
	p := shard254(&ls.p254)
	t = p.ph(siteLook, phForced, t)
	e.encodeAt(ls.sub, w, d, row, st)
	p.decisions[siteLook].Add(1)
	return p.ph(siteLook, phEncode, t)
}

// extLogits answers row's policy into ls.x247.lg. With Config.CacheKey128 and a look cache the answers are kept there
// (exp 297): looks at neighbouring choices often finish a combat through the same moves.
func (e *Env) extLogits(ls *lookScratch, row int, net *GoNet, st *Stats) {
	x := ls.x247
	if len(x.lg) < e.cfg.Options {
		x.lg = make([]float32, e.cfg.Options)
	}
	keep := e.cfg.CacheKey128 && e.cfg.LookCacheMB > 0
	var k key310
	n := int(e.b.NOpt[row])
	if keep {
		k = e.key310(row, net, kindLook310|WantLogits)
		if ent, ok := ls.c310.get(k); ok {
			st.Ext247Hits++
			copy(x.lg, ent.logits)
			return
		}
	}
	t := t254()
	e.forwardRow(row, net, &ls.gs, x.lg, WantLogits)
	if prof254On {
		shard254(&ls.p254).batch(siteLookOne, 1, 1, time.Now().UnixNano()-t)
	}
	if keep {
		if full, _ := ls.c310.put(k, 0, x.lg[:n], e.cfg.LookCacheMB); full {
			st.Lc251Full++
		}
	}
}

func capOr(c, def int) int {
	if c > 0 {
		return c
	}
	return def
}

// rollGreedy plays ls.world on with both seats' greedy moves until done() holds at a decision (then the value at the
// next decision with two or more options), the game ends, or cap greedy moves were played (the value there).
func (e *Env) rollGreedy(ls *lookScratch, row int, seat uint8, net *GoNet, st *Stats, done func() bool,
	maxMoves int) (float64, bool) {
	w, d := &ls.world, &ls.d
	x := ls.x247
	moves := 0
	t := t254()
	for step := 0; step < lookMaxForced; step++ {
		w.StepInto(d)
		if d.Kind == dirac.DkNone || w.Over() {
			return lookResult247(w, seat), true
		}
		if d.N == 1 {
			w.Apply(d.Options[0])
			continue
		}
		e.extEncode(ls, w, d, row, st, t)
		if moves >= maxMoves || done() {
			if moves >= maxMoves {
				st.Ext247Capped++
			}
			value := e.lookForward251(ls, row, net, st)
			st.LookEvals++
			return lookScore(value, d.Player != seat), false
		}
		nopt := max(int(e.b.NOpt[row]), 1)
		e.extLogits(ls, row, net, st)
		t = t254()
		st.Ext247Greedy++
		best := 0
		for j := 1; j < nopt; j++ {
			if x.lg[j] > x.lg[best] {
				best = j
			}
		}
		w.Apply(d.Options[ls.sub.optMap[best]])
		moves++
	}
	return 0.5, false
}

// lookResult247: a finished game's score for seat (1 win, 0 loss, 0.5 draw).
func lookResult247(w *dirac.State, seat uint8) float64 {
	switch w.Winner() {
	case int8(seat):
		return 1
	case -1:
		return 0.5
	}
	return 0
}

// lookReply247 (exp 212 inside the look): ls.world / ls.d hold the opponent's decision, row encoded. Its top R replies
// by the network's logits (from the opponent's view of the dealt world) are each played on a copy and run on through
// forced steps to the next decision of either seat, whose value (or the game's result) is weighted by the replies'
// odds renormalised over those played. With Config.StallSkip (exp 298) a reply the engine had to stop is left out; true:
// that left none.
func (e *Env) lookReply247(ls *lookScratch, row int, seat uint8, net *GoNet, st *Stats, R int) (float64, bool) {
	x := ls.x247
	nopt := max(int(e.b.NOpt[row]), 1)
	e.extLogits(ls, row, net, st)
	st.LookEvals++
	R = min(R, nopt)
	lg := x.lg[:nopt]
	x.ridx = x.ridx[:0]
	for r := 0; r < R; r++ { // the top R options by logit (ties to the lower index), in order
		best := -1
		for j := 0; j < nopt; j++ {
			taken := false
			for _, k := range x.ridx {
				taken = taken || k == j
			}
			if !taken && (best < 0 || lg[j] > lg[best]) {
				best = j
			}
		}
		x.ridx = append(x.ridx, best)
	}
	mx := lg[x.ridx[0]]
	x.racts, x.rw = x.racts[:0], x.rw[:0]
	for _, j := range x.ridx {
		x.racts = append(x.racts, ls.d.Options[ls.sub.optMap[j]])
		p := math.Exp(float64(lg[j] - mx))
		x.rw = append(x.rw, p)
	}
	st.Ext247Reply++
	var tot, wsum float64
	for r, a := range x.racts {
		t := t254()
		w2, d2 := &x.world2, &x.d2
		w2.CopyFrom(&ls.world)
		w2.Apply(a)
		v, stopped := 0.5, false
		for step := 0; step < lookMaxForced; step++ {
			w2.StepInto(d2)
			if d2.Kind == dirac.DkNone || w2.Over() {
				v = lookResult247(w2, seat)
				if gameStopped(w2) {
					st.LookStalls++
					stopped = true
				}
				break
			}
			if d2.N == 1 {
				w2.Apply(d2.Options[0])
				continue
			}
			e.extEncode(ls, w2, d2, row, st, t)
			v = lookScore(e.lookForward251(ls, row, net, st), d2.Player != seat)
			st.LookEvals++
			break
		}
		if stopped && e.cfg.StallSkip {
			continue
		}
		tot += x.rw[r] * v
		wsum += x.rw[r]
	}
	if wsum == 0 {
		return 0, true
	}
	return tot / wsum, false
}
