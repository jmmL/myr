package organic

// Exp 268: a coupled-fork gate for searched players (experiments/2026-12-21_268_coupled-fork-gate.md).
//
// Config.ForkLog turns a search-mode match (Opp = OppSelf, both models in Go) into a fork screen. Model 1 (the
// baseline, e.g. the a8 crown) plays every decision of both seats: these are the source games, and they go on exactly
// as model 1 would play them alone. At a share ForkP of the eligible decisions (two or more options, kind in ForkKinds;
// the draw is keyed to the game and step, never the slot's random stream) three moves are chosen at the same position:
//
//   - a, the source move (model 1's own pick, the move the game goes on with);
//   - c, the candidate's move: model 0's pick on the same worlds (its play-out search runs with the world seed a's
//     search used, and a raw draw reads the same random numbers), so c differs from a only where the candidate's
//     settings change the choice, not where the dealt worlds do (ForkFreshCand: on fresh worlds instead);
//   - r, the noise control: model 1 again on fresh worlds (another world seed and random draws). E[F(r) - F(a)] = 0
//     exactly, so its estimate shows how wide the estimator's own noise is and whether it is biased.
//
// Where the three differ, every distinct move is played on a copy of the real game (the real hidden cards: these are
// referees after the move is fixed, never an input to it) and finished ForkReps times (default 2) for both seats by
// the finish player: model 1's network sampling raw (ForkFinishLookTau 0) or 209's look-ahead player
// (ForkFinishLookTau > 0, ForkFinishLookK worlds per option, default 1, looking only where ForkFinishLookRule lets it:
// 209's selective rule). Every draw of a finish is keyed to (replicate seed, turn, seat to act, decision kind, count of
// that kind for that seat this turn), so the branches share their luck wherever their games line up (exp 164 / 209).
//
// One JSON line per sampled decision (ForkRec) and one per source game (ForkGame, "end": true) go to ForkLog.
// organic/fork_268.py turns them into estimated match points of the candidate vs model 1 (the performance-difference
// identity: per seat-game, the sum over sampled decisions of F(c) - F(a), divided by ForkP), per decision kind, with the
// noise control alongside. Measurement only: with the log on, the source games, model 1's searches and its stats are
// exactly those of model 1 self-play (TestFork268LeavesSourceGamesUnchanged).

import (
	"encoding/json"
	"errors"
	"math"
	"os"
	"strconv"
	"sync"
	"time"

	"github.com/adams-shaun/gorge/dirac"
)

// ForkRec is one sampled decision of a source game. Moves are indices into the decision's options (dirac order).
type ForkRec struct {
	Deal   int     `json:"deal"`
	Game   int64   `json:"game"`
	Step   int     `json:"step"`
	Seat   int     `json:"seat"`
	Turn   int     `json:"turn"`
	DKind  int     `json:"dkind"`
	Sub    int     `json:"sub"`
	NOpt   int     `json:"nopt"`
	PoKind int     `json:"po_kind"` // play-out category of the source search (0 land, 1 combat, 2 cast, 3 other; -1 none)
	P      float64 `json:"p"`       // the share of eligible decisions sampled (ForkP)
	Src    int     `json:"src"`
	Cand   int     `json:"cand"`
	Ctrl   int     `json:"ctrl"` // -1: no control (ForkNoControl)
	SrcMs  float64 `json:"src_ms"`
	CandMs float64 `json:"cand_ms"`
	CtrlMs float64 `json:"ctrl_ms,omitempty"`
	// Searched: the source move came from model 1's play-out search (not an opening rule or a raw draw)
	Searched bool `json:"searched"`
	// finishes, only when the moves differ: option index -> per-replicate result for Seat (1 win, 0 loss, 0.5 draw,
	// cap or a finish the engine panicked in)
	Fin      map[string][]float64 `json:"fin,omitempty"`
	FinMs    float64              `json:"fin_ms,omitempty"`
	FinPanic int                  `json:"fin_panic,omitempty"`
}

// ForkGame is a source game's end: eligible and sampled decisions per seat, so games with no sampled decision count.
type ForkGame struct {
	End     bool   `json:"end"`
	Deal    int    `json:"deal"`
	Game    int64  `json:"game"`
	Elig    [2]int `json:"elig"`
	Sampled [2]int `json:"sampled"`
	Winner  int32  `json:"winner"`
	Code    int32  `json:"code"`
	Turns   int    `json:"turns"`
}

type forkLog struct {
	mu   sync.Mutex
	f    *os.File
	err  error
	open sync.Once
	path string
}

func (l *forkLog) write(v any) {
	l.open.Do(func() { l.f, l.err = os.OpenFile(l.path, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644) })
	if l.err != nil {
		return
	}
	raw, _ := json.Marshal(v)
	l.mu.Lock()
	l.f.Write(append(raw, '\n'))
	l.mu.Unlock()
}

func (l *forkLog) close() {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.f != nil {
		l.f.Close()
		l.f = nil
	}
}

// forkSlot is a slot's fork state: this game's counters and the finish scratch.
type forkSlot struct {
	elig, sampled [2]int
	fin           *lookFinishScratch
	look          *lookScratch
	lgShift       []float32
	acts          []dirac.Action
}

// checkFork validates the fork screen's settings (New).
func checkFork(cfg *Config) error {
	if cfg.ForkLog == "" {
		return nil
	}
	if !cfg.Search || cfg.Opp != OppSelf || len(cfg.GoNet) < 2 || cfg.GoNet[0] == "" || cfg.GoNet[1] == "" {
		return errors.New("organic: fork_log needs search mode under OppSelf with both models in Go (go_net)")
	}
	if cfg.ForkP < 0 || cfg.ForkP > 1 || cfg.ForkReps < 0 || cfg.ForkFinishLookTau < 0 || cfg.ForkFinishLookK < 0 {
		return errors.New("organic: fork_p in [0, 1]; fork_reps, fork_finish_look_tau, fork_finish_look_k >= 0")
	}
	if cfg.ForkFinishLookTau > 0 && cfg.OppBelief <= 0 {
		return errors.New("organic: fork_finish_look_tau needs the closed list (opp_belief)")
	}
	for _, k := range cfg.ForkKinds {
		ok := false
		for _, n := range LookKinds[1:] {
			ok = ok || k == n
		}
		if !ok {
			return errors.New("organic: fork_kinds names an unknown decision kind: " + k)
		}
	}
	return checkLookRule(cfg.ForkFinishLookRule)
}

func (e *Env) forkP() float64 {
	if e.cfg.ForkP == 0 {
		return 0.25
	}
	return e.cfg.ForkP
}

func (e *Env) forkKindOK(d *dirac.Decision) bool {
	if len(e.cfg.ForkKinds) == 0 {
		return true
	}
	n := lookKindName(d.Kind)
	for _, k := range e.cfg.ForkKinds {
		if k == n {
			return true
		}
	}
	return false
}

// forkNewGame starts both models' seats on the slot's new game (model 1 plays both seats; model 0 answers at forks).
func (e *Env) forkNewGame(sl *slot) {
	for m := 1; m >= 0; m-- {
		sl.mseat[m].newGame(sl.m.belief, splitmix(sl.gameSeed^uint64(m+1)*0x9e3779b97f4a7c15^0x666f726b))
	}
	if sl.fork == nil {
		sl.fork = &forkSlot{}
	}
	sl.fork.elig, sl.fork.sampled = [2]int{}, [2]int{}
}

// forkGameEnd logs the slot's finished source game.
func (e *Env) forkGameEnd(sl *slot, i int) {
	b := e.b
	g := ForkGame{End: true, Deal: sl.deal, Game: sl.game, Elig: sl.fork.elig, Sampled: sl.fork.sampled,
		Winner: b.EndWinner[i], Code: b.EndCode[i], Turns: sl.s.Turn()}
	e.fork268.write(&g)
}

func optIndex(d *dirac.Decision, a dirac.Action) int {
	for j, o := range d.Options[:d.N] {
		if o == a {
			return j
		}
	}
	return -1
}

// forkPick is a source-game decision under the fork screen: model 1's move, and at sampled decisions the candidate's
// and the control's moves at the same position, with finishes where they differ.
func (e *Env) forkPick(sl *slot, i int) dirac.Action {
	src := sl.mseat[1]
	d := &sl.d
	if d.N < 2 || !e.forkKindOK(d) {
		return src.pick(sl)
	}
	fs := sl.fork
	seat := d.Player
	fs.elig[seat&1]++
	p := e.forkP()
	x := splitmix(sl.gameSeed ^ uint64(sl.steps+1)*0xA0761D6478BD642F ^ 0x666f726b323638)
	if float64(x>>11)/(1<<53) >= p {
		return src.pick(sl)
	}
	fs.sampled[seat&1]++
	rng0 := sl.rng
	var ndec0 int
	if src.po != nil {
		ndec0 = src.po.ndec
	}
	kind0 := sl.sst.PoByKind
	t0 := time.Now()
	a := src.pick(sl)
	srcMs := float64(time.Since(t0).Microseconds()) / 1000
	r := ForkRec{Deal: sl.deal, Game: sl.game, Step: sl.steps, Seat: int(seat), Turn: sl.s.Turn(), DKind: int(d.Kind),
		Sub: int(d.Sub), NOpt: int(d.N), PoKind: -1, P: p, Src: optIndex(d, a), Ctrl: -1, SrcMs: srcMs}
	// everything the source game reads later is put back after the extra picks
	rngA, sst := sl.rng, sl.sst
	var ndecA int
	var ds uint64
	if src.po != nil {
		ndecA, ds = src.po.ndec, src.po.ds
		r.Searched = ndecA != ndec0
		for k := range kind0 {
			if r.Searched && sl.sst.PoByKind[k] != kind0[k] {
				r.PoKind = k
			}
		}
	}
	tx := time.Now()
	// the candidate: same worlds and random draws as the source move (or fresh ones)
	cand := sl.mseat[0]
	sl.rng = rng0
	fixed := cand.po != nil && r.Searched && !e.cfg.ForkFreshCand
	if e.cfg.ForkFreshCand {
		sl.rng = splitmix(rng0 ^ 0x63616e64)
	}
	if fixed {
		cand.po.dsFix, cand.po.dsFixOn = ds, true
	}
	t1 := time.Now()
	c := cand.pick(sl)
	r.CandMs = float64(time.Since(t1).Microseconds()) / 1000
	if cand.po != nil {
		cand.po.dsFixOn = false
	}
	r.Cand = optIndex(d, c)
	moves := []dirac.Action{a}
	if c != a {
		moves = append(moves, c)
	}
	// the noise control: model 1 again on fresh worlds and draws
	if !e.cfg.ForkNoControl {
		sl.rng = splitmix(rng0 ^ 0x636f6e74726f6c)
		if src.po != nil && r.Searched {
			src.po.dsFix, src.po.dsFixOn = splitmix(ds^0x636f6e74726f6c), true
		}
		t2 := time.Now()
		rc := src.pick(sl)
		r.CtrlMs = float64(time.Since(t2).Microseconds()) / 1000
		if src.po != nil {
			src.po.dsFixOn = false
		}
		r.Ctrl = optIndex(d, rc)
		if rc != a && rc != c {
			moves = append(moves, rc)
		}
	}
	if src.po != nil {
		src.po.ndec = ndecA
	}
	sl.rng = rngA
	sl.sst = sst
	sl.sst.ForkDec++
	if c != a {
		sl.sst.ForkDiff++
	}
	if r.Ctrl >= 0 && r.Ctrl != r.Src {
		sl.sst.ForkCtrlDiff++
	}
	if len(moves) > 1 {
		tf := time.Now()
		reps := e.cfg.ForkReps
		if reps <= 0 {
			reps = 2
		}
		r.Fin = map[string][]float64{}
		if fs.fin == nil {
			fs.fin = &lookFinishScratch{sub: &slot{e: e, optMap: make([]int, e.cfg.Options)}, keys: map[uint64]uint32{},
				lg: make([]float32, e.cfg.Options)}
			fs.fin.world.UseForkPool(dirac.NewForkPool())
			fs.fin.sub.canon = e.canonCombat(1) // exp 267: the finishes play model 1's menu
			fs.fin.sub.reader = 1 + 1
		}
		sub := fs.fin.sub
		sub.m, sub.key, sub.deal, sub.learner, sub.seatRep = sl.m, sl.key, sl.deal, sl.learner, sl.seatRep
		sub.game, sub.starter, sub.startPl = sl.game, sl.starter, sl.startPl
		for rep := 0; rep < reps; rep++ {
			seed := splitmix(sl.gameSeed ^ uint64(sl.steps+1)*0xD1B54A32D192ED03 ^ uint64(rep+1)*0x666f726b66696e)
			for _, m := range moves {
				fs.fin.world.CopyFrom(&sl.s)
				fs.fin.world.Apply(m)
				w, ok := e.forkFinish(fs, &fs.fin.world, i, seat, seed)
				if !ok {
					r.FinPanic++
				}
				k := strconv.Itoa(optIndex(d, m))
				r.Fin[k] = append(r.Fin[k], w)
				sl.sst.ForkFins++
			}
		}
		r.FinMs = float64(time.Since(tf).Microseconds()) / 1000
		e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{}) // the slot's own row and scratch back as the source left them
	}
	sl.sst.ForkNanos += time.Since(tx).Nanoseconds()
	e.fork268.write(&r)
	return a
}

// forkFinish plays s to the end for both seats with model 1's network: raw sampling, or 209's look-ahead player where
// ForkFinishLookTau > 0 and the rule lets it look. Every draw is keyed to the position (lookFinish's keys). Returns
// the result for seat (1 win, 0 loss, 0.5 draw or cap) and false when the engine panicked (scored 0.5).
func (e *Env) forkFinish(fs *forkSlot, s *dirac.State, i int, seat uint8, seed uint64) (res float64, ok bool) {
	defer func() {
		if rec := recover(); rec != nil {
			res, ok = 0.5, false
		}
	}()
	f := fs.fin
	clear(f.keys)
	net := e.gonets[1]
	tau := e.cfg.ForkFinishLookTau
	K := e.cfg.ForkFinishLookK
	if K <= 0 {
		K = 1
	}
	var st Stats
	var d dirac.Decision
	for step := 0; step < 3000; step++ {
		s.StepInto(&d)
		if d.Kind == dirac.DkNone || s.Over() {
			over, win := s.Terminal()
			switch {
			case over && win == int8(seat):
				return 1, true
			case over && win >= 0:
				return 0, true
			}
			return 0.5, true
		}
		NoteSeen(s, &d)
		if d.N == 1 {
			s.Apply(d.Options[0])
			continue
		}
		e.encodeAt(f.sub, s, &d, i, &st)
		nopt := int(e.b.NOpt[i])
		if nopt <= 0 {
			s.Apply(d.Options[0])
			continue
		}
		e.forwardRow(i, net, &f.gs, f.lg, WantLogits)
		lg := f.lg[:nopt]
		k := uint64(s.Turn())<<16 | uint64(d.Player)<<8 | uint64(d.Kind)
		c := f.keys[k]
		f.keys[k] = c + 1
		x := splitmix(seed ^ splitmix(k<<24^uint64(c)))
		if tau > 0 && nopt >= 2 && !lookSkip(&d) {
			if t := lookThreshold(e.cfg.ForkFinishLookRule, d.Kind); t > 1 || t > 0 && topProb(lg, 1) < t {
				if fs.look == nil {
					fs.look = e.newLookScratch(1)
				}
				fs.look.resetCache()
				fs.acts = fs.acts[:0]
				for j := 0; j < nopt; j++ {
					fs.acts = append(fs.acts, d.Options[f.sub.optMap[j]])
				}
				fs.lgShift = append(fs.lgShift[:0], lg...)
				v := e.lookValues(fs.look, f.sub, i, s, &d, fs.acts, net, K, splitmix(x^0x6c6f6f6b323638), &st)
				lg = lookShift(fs.lgShift, fs.lgShift, 1, v, tau)
			}
		}
		mx := lg[0]
		for _, l := range lg[1:] {
			mx = max(mx, l)
		}
		var sum float64
		for _, l := range lg {
			sum += math.Exp(float64(l - mx))
		}
		u := float64(x>>11) / (1 << 53) * sum
		pick := nopt - 1
		for j, l := range lg {
			if u -= math.Exp(float64(l - mx)); u < 0 {
				pick = j
				break
			}
		}
		s.Apply(d.Options[f.sub.optMap[pick]])
	}
	return 0.5, true
}
