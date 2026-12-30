package organic

// Exp 209: where does the look-ahead player's gain come from, and can it look less often?
//
// Three switches on top of exp 202's look-ahead player (look202.go):
//
//   - Config.LookRule (selective look): a map from decision kind ("priority", "attackers", "blockers", "target",
//     "modes", "choose", "trig-order"; "*" for any kind not named) to a threshold on the policy's top probability.
//     A seat looks at a decision only when that probability is below its kind's threshold (0: never look at this
//     kind; above 1: always). Kinds the map does not name, with no "*", always look. A skipped decision is sampled
//     from the plain policy exactly as a7 raw does, with the same draw from the slot's stream, so the rule changes
//     only which decisions look. Config.PlayoutLookRule applies the same rule inside a play-out search's imagined
//     games (exp 202's PlayoutLookTau). Stats.LookSkip counts skipped decisions.
//   - Config.LookGreedy: the look-ahead seat plays the best move of logits + V / tau instead of sampling it (looked
//     decisions only; skipped ones stay sampled).
//   - Config.LookLog with Config.LookForkP (the anatomy): at each looked raw decision of model 0, with probability
//     LookForkP (drawn from a seed of its own, never the slot's stream), one JSON line goes to LookLog. It holds the
//     decision's kind, size, turn, the policy's confidence, the look values, and a fork. The fork compares the move
//     actually played (a, drawn from the look-ahead distribution q) with a move b drawn from the plain policy p,
//     coupled to a so that b = a with probability min(1, p(a)/q(a)) (otherwise b comes from the part of p above q).
//     When b != a, both moves are played on copies of the real game and finished by the seat's own network raw for
//     both seats (sampled, with position-keyed random numbers so the two finishes share their luck where they line
//     up). win_a - win_b, averaged over the look-ahead player's own decisions, is the performance-difference
//     identity: summed over a game's decisions it equals, in expectation, the look-ahead player's whole gain over
//     the raw policy, so per-kind sums split the 3.7 points exactly. Measurement only: the real game goes on as
//     without the log.
//
// The finishes play with the real hidden cards: they are referees after the move is fixed, never an input to it.

import (
	"encoding/json"
	"errors"
	"math"
	"os"
	"sync"
	"time"

	"github.com/adams-shaun/gorge/dirac"
)

// LookKinds are the decision kinds LookRule may name (index = dirac.DecisionKind).
var LookKinds = [...]string{"none", "priority", "attackers", "blockers", "target", "modes", "choose", "trig-order",
	"mulligan"}

func lookKindName(k dirac.DecisionKind) string {
	if int(k) < len(LookKinds) {
		return LookKinds[k]
	}
	return "other"
}

// checkLookRule validates Config.LookRule's keys and thresholds.
func checkLookRule(r map[string]float64) error {
	for k, t := range r {
		ok := k == "*"
		for _, n := range LookKinds[1:8] {
			ok = ok || k == n
		}
		if !ok {
			return errors.New("organic: look_rule names an unknown decision kind: " + k)
		}
		if t < 0 || math.IsNaN(t) {
			return errors.New("organic: look_rule thresholds must be >= 0")
		}
	}
	return nil
}

// lookThreshold: the top-probability threshold LookRule gives kind k (above 1: always look).
func lookThreshold(r map[string]float64, k dirac.DecisionKind) float64 {
	if len(r) == 0 {
		return 2
	}
	if t, ok := r[lookKindName(k)]; ok {
		return t
	}
	if t, ok := r["*"]; ok {
		return t
	}
	return 2
}

// softmaxInto writes softmax(lg * inv) into p (resized) and returns it.
func softmaxInto(p []float64, lg []float32, inv float64) []float64 {
	p = append(p[:0], make([]float64, len(lg))...)
	m := lg[0]
	for _, x := range lg[1:] {
		m = max(m, x)
	}
	var z float64
	for j, x := range lg {
		p[j] = math.Exp(float64(x-m) * inv)
		z += p[j]
	}
	for j := range p {
		p[j] /= z
	}
	return p
}

// topProb: the policy's top probability softmax(lg * inv).
func topProb(lg []float32, inv float64) float64 {
	m := lg[0]
	for _, x := range lg[1:] {
		m = max(m, x)
	}
	var z float64
	for _, x := range lg {
		z += math.Exp(float64(x-m) * inv)
	}
	return 1 / z
}

// lookWanted: does the rule let the seat look at decision d, given the policy's logits (temperature inverse inv)?
func (e *Env) lookWanted(d *dirac.Decision, lg []float32, inv float64) bool {
	return ruleWants(e.cfg.LookRule, d.Kind, lg, inv)
}

// ruleWants: does rule r let a decision of kind k be looked at, given the policy's logits (temperature inverse inv)?
func ruleWants(r map[string]float64, k dirac.DecisionKind, lg []float32, inv float64) bool {
	t := lookThreshold(r, k)
	if t > 1 {
		return true
	}
	if t <= 0 {
		return false
	}
	return topProb(lg, inv) < t
}

// coupledPolicyMove draws b ~ p coupled to the played move a ~ q: b = a with probability min(1, p(a)/q(a)), else b
// from (p - q)+ normalised (maximal coupling). u1, u2 uniform in [0, 1).
func coupledPolicyMove(p, q []float64, a int, u1, u2 float64) int {
	if q[a] <= 0 || u1*q[a] < p[a] {
		return a
	}
	var z float64
	for j := range p {
		z += max(p[j]-q[j], 0)
	}
	if z <= 0 {
		return a
	}
	u := u2 * z
	last := a
	for j := range p {
		if r := max(p[j]-q[j], 0); r > 0 {
			last = j
			if u -= r; u < 0 {
				return j
			}
		}
	}
	return last
}

// LookRec is one logged look-ahead decision with its fork (Config.LookLog, exp 209).
type LookRec struct {
	Deal    int      `json:"deal"`
	Game    int64    `json:"game"`
	Seat    int      `json:"seat"`
	Turn    int      `json:"turn"`
	Step    int      `json:"step"`
	DKind   int      `json:"dkind"`
	Sub     int      `json:"sub"`
	NOpt    int      `json:"nopt"`
	PTop    float64  `json:"p_top"`    // the policy's top probability
	Ent     float64  `json:"ent"`      // the policy's entropy (nats)
	Value   float64  `json:"value"`    // the network's value at the decision, the seat's win chance
	VSpread float64  `json:"v_spread"` // max - min look value over options
	VPol    float64  `json:"v_pol"`    // look value of the policy's favourite
	VMax    float64  `json:"v_max"`
	TV      float64  `json:"tv"`    // total variation between the policy and the look-ahead distribution played
	Over    bool     `json:"over"`  // the look-ahead favourite is not the policy's favourite
	PA      float64  `json:"p_a"`   // policy probability of the move played
	QA      float64  `json:"q_a"`   // look-ahead probability of the move played
	Evals   int      `json:"evals"` // network evaluations this look ran
	LookUs  int64    `json:"look_us"`
	Same    bool     `json:"same"` // the coupled policy move is the move played (no finish needed; gain 0)
	PB      float64  `json:"p_b,omitempty"`
	WinA    *float64 `json:"win_a,omitempty"` // 1 seat won, 0 lost, 0.5 draw or cap
	WinB    *float64 `json:"win_b,omitempty"`
	FinUs   int64    `json:"fin_us,omitempty"`
}

type lookLog struct {
	mu   sync.Mutex
	f    *os.File
	err  error
	n    int64
	open sync.Once
}

func (e *Env) lookLogWrite(r *LookRec) {
	l := e.look209
	l.open.Do(func() {
		l.f, l.err = os.OpenFile(e.cfg.LookLog, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	})
	if l.err != nil {
		return
	}
	raw, _ := json.Marshal(r)
	l.mu.Lock()
	l.f.Write(append(raw, '\n'))
	l.n++
	l.mu.Unlock()
}

// lookFinishScratch is one seat's fork scratch: a real-game copy, a plain (non-world) encoder slot, keyed counters.
type lookFinishScratch struct {
	world dirac.State
	sub   *slot
	gs    GoScratch
	keys  map[uint64]uint32
	lg    []float32
}

// lookFinish plays s to the end with n choosing every move for both seats (sampled from its softmax), each draw keyed
// to (seed, turn, seat to act, decision kind, count of that kind for that seat this turn) so two finishes from one
// fork share their luck where their games line up (exp 164's keyed finish). Encodes into row i through fs.sub.
// Returns the result for seat: 1 win, 0 loss, 0.5 draw or cap.
func (e *Env) lookFinish(fs *lookFinishScratch, s *dirac.State, n *GoNet, i int, seat uint8, seed uint64) float64 {
	clear(fs.keys)
	var d dirac.Decision
	for step := 0; step < 3000; step++ {
		s.StepInto(&d)
		if d.Kind == dirac.DkNone || s.Over() {
			over, win := s.Terminal()
			switch {
			case over && win == int8(seat):
				return 1
			case over && win >= 0:
				return 0
			}
			return 0.5
		}
		if d.N == 1 {
			s.Apply(d.Options[0])
			continue
		}
		e.encodeAt(fs.sub, s, &d, i, &Stats{})
		nopt := int(e.b.NOpt[i])
		if nopt <= 0 {
			s.Apply(d.Options[0])
			continue
		}
		e.forwardRow(i, n, &fs.gs, fs.lg, WantLogits) // exp 154: this pick reads only the logits
		lg := fs.lg[:nopt]
		mx := lg[0]
		for _, x := range lg[1:] {
			mx = max(mx, x)
		}
		var sum float64
		for _, x := range lg {
			sum += math.Exp(float64(x - mx))
		}
		k := uint64(s.Turn())<<16 | uint64(d.Player)<<8 | uint64(d.Kind)
		c := fs.keys[k]
		fs.keys[k] = c + 1
		x := splitmix(seed ^ splitmix(k<<24^uint64(c)))
		u := float64(x>>11) / (1 << 53) * sum
		pick := nopt - 1
		for j, l := range lg {
			if u -= math.Exp(float64(l - mx)); u < 0 {
				pick = j
				break
			}
		}
		s.Apply(d.Options[fs.sub.optMap[pick]])
	}
	return 0.5
}

// lookMove is the look-ahead seat's raw move (exp 202's lookRaw plus 209's rule, greedy play, log and fork). ent is
// the network's answer at sl's decision (logits in encoded order). Returns the encoded index played.
func (z *modelSeat) lookMove(sl *slot, ent *evalEntry, tau float64) int {
	e := sl.e
	n := int(ent.n)
	lg := append([]float32(nil), ent.logits[:n]...)
	if !e.lookWanted(&sl.d, lg, 1) {
		sl.sst.LookSkip++
		return policyIndex(lg, e.cfg.Greedy, sl)
	}
	t0 := time.Now()
	if z.look == nil {
		z.look = e.newLookScratch(z.ev.model)
	}
	ls := z.look
	ls.resetCache() // exp 251: a raw look's cache lives for this decision
	ls.acts = ls.acts[:0]
	for j := 0; j < n; j++ {
		ls.acts = append(ls.acts, sl.d.Options[sl.optMap[j]])
	}
	K := e.cfg.LookK
	if K <= 0 {
		K = 4
	}
	ev0 := sl.sst.LookEvals
	seed := splitmix(sl.gameSeed ^ uint64(sl.steps+1)*0xD1B54A32D192ED03 ^ 0x6c6f6f6b323032)
	ls.setExt(e.lookExtWanted(z.ev.model, &sl.d, lg, 1), sl.d.Kind) // exp 247
	v := e.lookValues(ls, sl, z.ev.i, &sl.s, &sl.d, ls.acts, e.gonets[z.ev.model], K, seed, &sl.sst)
	shifted := lookShift(make([]float32, n), lg, 1, v, tau)
	sl.sst.LookDec++
	look := time.Since(t0).Nanoseconds()
	sl.sst.LookNanos += look
	a := policyIndex(shifted, e.cfg.Greedy || e.cfg.LookGreedy, sl)
	if e.cfg.LookLog == "" || z.ev.model != 0 {
		return a
	}
	x := splitmix(sl.gameSeed ^ uint64(sl.steps+1)*0x9E3779B97F4A7C15 ^ 0x323039)
	if p := e.cfg.LookForkP; p < 1 && float64(x>>11)/(1<<53) >= p {
		return a
	}
	z.lookFork(sl, ent, lg, v, shifted, a, sl.sst.LookEvals-ev0, look, x)
	return a
}

// lookFork logs decision sl (played move a, encoded order) and forks it against a coupled policy move.
func (z *modelSeat) lookFork(sl *slot, ent *evalEntry, lg []float32, v []float64, shifted []float32, a int, evals,
	look int64, x uint64) {
	e := sl.e
	n := len(lg)
	p := softmaxInto(nil, lg, 1)
	q := softmaxInto(nil, shifted, 1)
	if e.cfg.Greedy || e.cfg.LookGreedy {
		clear(q)
		q[a] = 1
	}
	pol, best := 0, 0
	var ent2, tv float64
	vmin, vmax := v[0], v[0]
	for j := 0; j < n; j++ {
		if p[j] > p[pol] {
			pol = j
		}
		if shifted[j] > shifted[best] {
			best = j
		}
		if p[j] > 0 {
			ent2 -= p[j] * math.Log(p[j])
		}
		tv += math.Abs(p[j] - q[j])
		vmin, vmax = min(vmin, v[j]), max(vmax, v[j])
	}
	seat := sl.d.Player
	r := LookRec{Deal: sl.deal, Game: sl.game, Seat: int(seat), Turn: sl.s.Turn(), Step: sl.steps,
		DKind: int(sl.d.Kind), Sub: int(sl.d.Sub), NOpt: n, PTop: p[pol], Ent: ent2, Value: (float64(ent.value) + 1) / 2,
		VSpread: vmax - vmin, VPol: v[pol], VMax: vmax, TV: tv / 2, Over: best != pol, PA: p[a], QA: q[a],
		Evals: int(evals), LookUs: look / 1000}
	x = splitmix(x)
	u1 := float64(x>>11) / (1 << 53)
	x = splitmix(x)
	u2 := float64(x>>11) / (1 << 53)
	b := coupledPolicyMove(p, q, a, u1, u2)
	r.Same = b == a
	if !r.Same {
		t0 := time.Now()
		if z.lookFin == nil {
			fs := &lookFinishScratch{sub: &slot{e: e, optMap: make([]int, e.cfg.Options)}, keys: map[uint64]uint32{},
				lg: make([]float32, e.cfg.Options)}
			fs.sub.canon = e.canonCombat(z.ev.model) // exp 267
			fs.sub.reader = uint8(z.ev.model) + 1
			fs.world.UseForkPool(dirac.NewForkPool())
			z.lookFin = fs
		}
		fs := z.lookFin
		sub := fs.sub
		sub.m, sub.key, sub.deal, sub.learner, sub.seatRep = sl.m, sl.key, sl.deal, sl.learner, sl.seatRep
		sub.game, sub.starter, sub.startPl = sl.game, sl.starter, sl.startPl
		net := e.gonets[z.ev.model]
		fseed := splitmix(x ^ 0x666f726b323039)
		acts := [2]dirac.Action{sl.d.Options[sl.optMap[a]], sl.d.Options[sl.optMap[b]]}
		var w [2]float64
		for k, act := range acts {
			fs.world.CopyFrom(&sl.s)
			fs.world.Apply(act)
			w[k] = e.lookFinish(fs, &fs.world, net, z.ev.i, seat, fseed)
		}
		r.PB, r.WinA, r.WinB = p[b], &w[0], &w[1]
		r.FinUs = time.Since(t0).Microseconds()
		sl.sst.LookForks++
	}
	e.lookLogWrite(&r)
}
