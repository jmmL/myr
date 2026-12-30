package organic

// Slow-move record (exp 297; used by the MH3 slow-move work). Config.SlowLog names a file; every play-out searched move
// that took at least Config.SlowMs milliseconds inside pick (0: every one) appends one JSON line (slowMove): where the
// move was, how big the position and its menus were, how the search went, and where its time went. Config.SlowGames adds
// one entry per imagined game (slowGame). Nothing here is read back: games, searches and random streams are unchanged
// (TestSlowLog297). Off, each hook is a nil check.
//
// Times. ms is wall time, which a shared machine inflates. Each round (one join of the search's workers) also has the
// workers' summed wall time busy and their threads' summed processor time cpu, which waiting for a core doesn't inflate;
// a worker is locked to its thread for a round to read it. The split by phase is exp 254's (prof254.go), which SlowLog
// switches on for the process. All splits are wall time summed over the workers, so they add up to at most the summed
// busy time; the rest is sampling, applying the chosen moves, and cache lookups.
//
// Not covered: a second stage (exp 269) runs after the line is written, so its time and any move it changes aren't in it.
// Rows the caller answers, and Core ML rounds, count no network time or asks. slow_log refuses fork_log (exp 268), whose
// extra searches would look like moves of the game. Envs with and without the log in one process: create one with it
// before any plays, because the switch for the split isn't synchronised with running searches.
//
// Only counts and public sizes of the real position are written (hand sizes, never cards).

import (
	"encoding/json"
	"fmt"
	"os"
	"runtime"
	"sync"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// slowRound is one join of the workers: jobs started, wall ms, the workers' summed and slowest wall ms, and their
// threads' summed processor ms (0 in a build without cgo).
type slowRound struct {
	Jobs int     `json:"jobs"`
	Wall float64 `json:"wall"`
	Busy float64 `json:"busy"`
	Slow float64 `json:"slowest"`
	CPU  float64 `json:"cpu"`
}

// slowGame is one imagined game. Ns is its own worker time (network included; a batched call, exp 252, is shared equally
// among its rows); LookNs and NetNs are parts of it (NetNs: the game's own asks, not the looks'). Decs are model
// decisions, Forced single-option steps, Opts the options summed over the positions encoded for the network (the stop
// position included), Max the largest such menu and MaxKind its decision kind. End: win, loss, draw, stopped (exp 298),
// turn or depth (scored by the network at the turn or decision limit), forced (forced-step limit), illegal (the move was
// not legal in the dealt world).
type slowGame struct {
	C       int     `json:"c"`
	K       int     `json:"k"`
	Ns      int64   `json:"ns"`
	LookNs  int64   `json:"look_ns"`
	NetNs   int64   `json:"net_ns"`
	Decs    int     `json:"decs"`
	Forced  int     `json:"forced"`
	Opts    int     `json:"opts"`
	Max     int     `json:"max"`
	MaxKind string  `json:"max_kind"`
	Turns   int     `json:"turns"`
	End     string  `json:"end"`
	V       float64 `json:"v"` // its score (-1: none)
}

// slowPhases is a time split in ms: dealing the world (copy, deal, first decision, finding the move), forced engine
// steps, encoding, and network calls, with the number of calls and rows.
type slowPhases struct {
	Deal   float64 `json:"deal"`
	Engine float64 `json:"engine"`
	Encode float64 `json:"encode"`
	Net    float64 `json:"net"`
	Calls  int64   `json:"net_calls"`
	Rows   int64   `json:"net_rows"`
}

// slowMove is one line of the log. Pairs are [the searching seat, its opponent].
type slowMove struct {
	Deal     int     `json:"deal"`
	Game     int64   `json:"game"`
	Seat     int     `json:"seat"`
	Model    int32   `json:"model"`
	Turn     int     `json:"turn"`
	Step     int     `json:"step"` // decisions made in the game before this one
	Kind     string  `json:"kind"`
	Sub      int     `json:"sub"` // the engine's sub-kind (choices)
	Ms       float64 `json:"ms"`
	Options  int     `json:"options"` // legal options
	Encoded  int     `json:"encoded"` // options the network saw
	Cands    int     `json:"cands"`   // candidates searched (playout_cap at most)
	Life     [2]int  `json:"life"`
	Perms    [2]int  `json:"perms"`
	Creature [2]int  `json:"creatures"`
	Hand     [2]int  `json:"hand"`
	Stack    int     `json:"stack"`

	Workers int         `json:"workers"`
	Games   int         `json:"slots"` // game slots of the Env: games that may be searching at once
	Procs   int         `json:"procs"` // GOMAXPROCS
	Rounds  []slowRound `json:"rounds"`
	Worlds  int         `json:"worlds"` // worlds per candidate when the stop rule ran, else the most any candidate got
	MaxW    int         `json:"max_worlds"`
	Stop    string      `json:"stop"` // clear (a clear leader), equal (some rival about equal, the rest clear), all (worlds used up), asks (exp 310: playout_max_asks), fixed (no stop rule), halving

	Act    uint64    `json:"act"`    // the chosen move (as in move_trace, unless a second stage changed it)
	Best   int       `json:"best"`   // its index among the candidates
	Second int       `json:"second"` // the runner-up by choice score (-1: none)
	Q      []float64 `json:"q"`      // per candidate: mean score (-1: no imagined game), imagined games scored, log prior
	N      []int     `json:"n"`
	LP     []float64 `json:"lp"`

	Playouts  int64      `json:"playouts"` // imagined games
	Decisions int64      `json:"decisions"`
	EndTurn   int64      `json:"end_turn"` // imagined games by how they ended: turn limit, decision limit, game over
	EndDepth  int64      `json:"end_depth"`
	EndOver   int64      `json:"end_over"`
	Stalls    int64      `json:"stalls"`
	NetEvals  int64      `json:"net_evals"` // the imagined games' network asks (cache hits included)
	CacheAsk  int64      `json:"cache_asks"`
	CacheHit  int64      `json:"cache_hits"`
	Looks     int64      `json:"looks"` // look decisions, their network asks (cache hits included), and the look cache's asks and hits
	LookEvals int64      `json:"look_evals"`
	LookMoves int64      `json:"look_moves"` // exp 247's greedy moves inside looks: network asks not in look_evals
	LookAsk   int64      `json:"look_cache_asks"`
	LookHit   int64      `json:"look_cache_hits"`
	LookMs    float64    `json:"look_ms"` // time inside looks, everything included
	Playout   slowPhases `json:"playout_ms"`
	Look      slowPhases `json:"look_split_ms"`

	Imagined []slowGame `json:"games,omitempty"`
}

// slowRec collects one searched move; the workers write only their own w.lookNs, their row's *slowGame and their slots of
// busy / cpu.
type slowRec struct {
	rounds    []slowRound
	games     []slowGame
	base      int // the current round's first entry in games
	busy, cpu []int64
	p0        [2]slowPhases // the exp 254 counters when the move began
	st        Stats         // the workers' counters of this move
	lookNs    int64
}

var slowSwitch sync.Mutex

func checkSlow(cfg *Config) error {
	if cfg.SlowLog == "" {
		if cfg.SlowGames || cfg.SlowMs != 0 {
			return fmt.Errorf("organic: slow_ms and slow_games need slow_log")
		}
		return nil
	}
	if cfg.Playout <= 0 || cfg.SlowMs < 0 {
		return fmt.Errorf("organic: slow_log needs play-out search (playout > 0) and slow_ms >= 0")
	}
	if cfg.ForkLog != "" {
		return fmt.Errorf("organic: slow_log doesn't cover fork_log's extra searches")
	}
	f, err := os.OpenFile(cfg.SlowLog, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	if err != nil {
		return fmt.Errorf("organic: slow_log: %w", err)
	}
	f.Close()
	slowSwitch.Lock() // Envs with the log may be created while another plays: only the first writes
	defer slowSwitch.Unlock()
	if !prof254On {
		SetProf254(true) // the split by phase; sticky for the process
	}
	return nil
}

// slowBegin starts the record of a searched move (nil: off).
func (po *playout) slowBegin() {
	po.slow = nil
	if po.e.cfg.SlowLog == "" {
		return
	}
	po.slow = &slowRec{busy: make([]int64, len(po.workers)), cpu: make([]int64, len(po.workers)), p0: po.slowPhases()}
	for _, w := range po.workers {
		w.lookNs = 0
	}
}

// slowPhases sums the workers' exp 254 counters: play-outs, looks.
func (po *playout) slowPhases() (out [2]slowPhases) {
	const ms = 1e-6
	for _, w := range po.workers {
		shards := [2]*p254{w.p254, nil}
		if w.look != nil {
			shards[1] = w.look.p254
		}
		for s, p := range shards {
			if p == nil {
				continue
			}
			o := &out[s]
			for _, k := range []int{phCopy, phDeal, phRebuild, phMatch} {
				o.Deal += ms * float64(p.phNs[s][k].Load())
			}
			o.Engine += ms * float64(p.phNs[s][phForced].Load())
			o.Encode += ms * float64(p.phNs[s][phEncode].Load())
			for site := 2 * s; site < 2*s+2; site++ { // sitePoBatch, sitePoOne; siteLookBatch, siteLookOne
				h := &p.hist[site]
				for b := range h.ns {
					o.Net += ms * float64(h.ns[b].Load())
					o.Calls += h.calls[b].Load()
					o.Rows += h.rows[b].Load()
				}
			}
		}
	}
	return out
}

// slowRound0 opens a round's entry (its jobs are in po.jobC / po.jobK).
func (po *playout) slowRound0() {
	r := po.slow
	if r == nil {
		return
	}
	r.rounds = append(r.rounds, slowRound{Jobs: po.jobs})
	if po.e.cfg.SlowGames {
		r.base = len(r.games)
		r.games = append(r.games, make([]slowGame, po.jobs)...)
	}
}

// slowEach is playout.each with the workers timed, into the current round.
func (po *playout) slowEach(f func(w *poWorker)) {
	r := po.slow
	run := func(i int) {
		runtime.LockOSThread() // the processor clock is the thread's
		defer runtime.UnlockOSThread()
		c, t := threadCPUNs(), time.Now()
		f(po.workers[i])
		r.busy[i], r.cpu[i] = time.Since(t).Nanoseconds(), threadCPUNs()-c
	}
	t0 := time.Now()
	if len(po.workers) == 1 {
		run(0)
	} else {
		var wg sync.WaitGroup
		var wp workerPanics
		for i := range po.workers {
			wg.Add(1)
			go func() {
				defer wg.Done()
				defer wp.catch(po.noMoreJobs)
				run(i)
			}()
		}
		wg.Wait()
		wp.raise()
	}
	wall := time.Since(t0).Nanoseconds()
	if prof254On {
		barrier254(r.busy, wall)
	}
	rd := &r.rounds[len(r.rounds)-1]
	var busy, slow, cpu int64
	for i, x := range r.busy {
		busy += x
		slow = max(slow, x)
		cpu += r.cpu[i]
	}
	rd.Wall += float64(wall) / 1e6
	rd.Busy += float64(busy) / 1e6
	rd.Slow += float64(slow) / 1e6
	rd.CPU += float64(cpu) / 1e6
}

// slowStart gives row r the entry of the job it starts.
func (po *playout) slowStart(r *poRow, jb int) {
	r.sg = nil
	if po.e.cfg.SlowGames {
		r.sg = &po.slow.games[po.slow.base+jb]
		*r.sg = slowGame{C: int(po.jobC[jb]), K: int(po.jobK[jb]), V: -1}
	}
}

// slowSpent adds the time since t0 to a game's entry (deferred by start and answer, so a game's entry is held here even
// if its row has moved on).
func slowSpent(g *slowGame, t0 time.Time) {
	if g != nil {
		g.Ns += time.Since(t0).Nanoseconds()
	}
}

// slowMenu counts an encoded position of g's game.
func (g *slowGame) slowMenu(d *dirac.Decision) {
	n := int(d.N)
	g.Opts += n
	if n > g.Max {
		g.Max, g.MaxKind = n, lookKindName(d.Kind)
	}
}

// slowEnd closes row r's entry, if it has one: how its game ended (its score is filled in when the line is written).
func (po *playout) slowEnd(r *poRow, end string) {
	if g := r.sg; g != nil {
		g.End, g.Decs = end, r.steps
		g.Turns = r.sl.s.Turn() - po.root.s.Turn()
	}
}

// slowCollect takes the search's counters off the workers before the caller adds them to the slot's and clears them.
func (po *playout) slowCollect() {
	r := po.slow
	if r == nil {
		return
	}
	for _, w := range po.workers {
		r.st.addPlayout(&w.st)
		r.lookNs += w.lookNs
	}
}

// slowWrite appends the move's line if it took long enough, and ends the record.
func (po *playout) slowWrite(sl *slot, encoded int, res poResult, best int, tau float64, dt int64) {
	r, e := po.slow, po.e
	if r == nil {
		return
	}
	po.slow = nil
	for _, w := range po.workers {
		for _, row := range w.rows {
			row.sg = nil
		}
	}
	ms := float64(dt) / 1e6
	if ms < e.cfg.SlowMs {
		return
	}
	s, d := &sl.s, &sl.d
	st := &r.st
	m := slowMove{Deal: sl.deal, Game: sl.game, Seat: int(po.seat), Model: po.ev.model, Turn: s.Turn(), Step: sl.steps,
		Kind: lookKindName(d.Kind), Sub: int(d.Sub), Ms: ms, Options: int(d.N), Encoded: encoded, Cands: res.C,
		Stack: s.StackLen(), Workers: len(po.workers), Games: e.games, Procs: runtime.GOMAXPROCS(0), Rounds: r.rounds,
		Worlds: res.worlds, MaxW: po.K, Stop: po.stopWhy, Act: uint64(po.acts[best]), Best: best, Second: -1,
		Playouts: st.PoPlayouts, Decisions: st.PoEvals, EndTurn: st.PoStopTurn, EndDepth: st.PoStopDepth,
		EndOver: st.PoStopEnd, Stalls: st.PoStalls, NetEvals: st.GoEvals,
		CacheAsk: st.Pc142Calls[0] + st.Pc142Calls[1], CacheHit: st.Pc142Hits[0] + st.Pc142Hits[1],
		Looks: st.LookDec, LookEvals: st.LookEvals, LookMoves: st.Ext247Greedy, LookAsk: st.Lc251Calls, LookHit: st.Lc251Hits,
		LookMs: float64(r.lookNs) / 1e6, Imagined: r.games}
	for i, p := range []uint8{po.seat, 1 - po.seat} {
		m.Life[i] = s.Life(int(p))
		m.Hand[i] = len(s.FeatZoneList(p, kop.ZoneHand, nil))
		for _, o := range s.FeatBattlefield(p, nil) {
			m.Perms[i]++
			types, _, _, _, ok := s.FeatViewTypes(o)
			if !ok { // as printed
				types = sl.m.tbl.Cards[s.ObjCard(o)].Types
			}
			if types&kop.TCreature != 0 {
				m.Creature[i]++
			}
		}
	}
	var second float64
	for c := range po.acts {
		q := -1.0
		if po.qn[c] > 0 {
			q = po.qsum[c] / float64(po.qn[c])
			if sc := po.choiceScore(c, tau); c != best && (m.Second < 0 || sc > second) {
				m.Second, second = c, sc
			}
		}
		m.Q, m.N, m.LP = append(m.Q, q), append(m.N, po.qn[c]), append(m.LP, po.prior[c])
		if res.worlds == 0 {
			m.Worlds = max(m.Worlds, po.qn[c])
		}
	}
	p1 := po.slowPhases()
	for i, o := range []*slowPhases{&m.Playout, &m.Look} {
		a, b := &r.p0[i], &p1[i]
		*o = slowPhases{Deal: b.Deal - a.Deal, Engine: b.Engine - a.Engine, Encode: b.Encode - a.Encode,
			Net: b.Net - a.Net, Calls: b.Calls - a.Calls, Rows: b.Rows - a.Rows}
	}
	line, err := json.Marshal(&m)
	if err != nil { // a NaN score; a log never ends a game
		return
	}
	e.dumpMu.Lock()
	defer e.dumpMu.Unlock()
	f, err := os.OpenFile(e.cfg.SlowLog, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	if err != nil {
		return
	}
	f.Write(append(line, '\n'))
	f.Close()
}

// choiceScore is candidate c's score in the final choice (search): it has at least one imagined game.
func (po *playout) choiceScore(c int, tau float64) float64 {
	q := po.qsum[c] / float64(po.qn[c])
	switch {
	case len(po.gum) > 0:
		return po.gumbelScore(c, q)
	case tau > 0:
		return po.prior[c] + q/tau
	}
	return q + 1e-9*po.prior[c]
}

// slowOver names how a finished imagined game ended for seat.
func slowOver(s *dirac.State, seat uint8) string {
	switch {
	case gameStopped(s):
		return "stopped"
	case s.Winner() < 0:
		return "draw"
	case s.Winner() == int8(seat):
		return "win"
	}
	return "loss"
}
