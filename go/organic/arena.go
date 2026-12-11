package organic

// Arena play (play/ browser arena, gorge-organic/organic/aline): one a-line model answers a live game's decisions,
// one kernel step at a time, through the same encoder, search and closed list as the evaluations. The model runs
// outside Go (an Evaluator, usually remote.go's Python process); every model ask is answered synchronously.
//
// An Arena holds one Env of one row. Its games share that row, so Pick runs one decision at a time.

import (
	"errors"
	"fmt"
	"os"
	"sync"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/search"
)

var arenaDebug = os.Getenv("ALINE_DEBUG") != ""

// Evaluator answers one encoded row: the option logits (len nopt) and the value (tanh, for the row's deciding seat).
type Evaluator interface {
	Eval(r Row, logits []float32) (value float32, err error)
}

// Row is one encoded position, trimmed to its tokens and options.
type Row struct {
	NTok, NOpt int
	TokF       []float32 // NTok*TokNF
	TokI       []int32   // NTok*TokNI
	GloF       []float32 // GloNF
	GloI       []int32   // GloNI
	OptI       []int32   // NOpt*OptNI
	OptF       []float32 // NOpt*OptNF
}

// ArenaConfig configures an Arena.
type ArenaConfig struct {
	Deck       string  // any deck json of the set: the Env needs one, the arena's games bring their own
	Belief     int     // closed-list decks (the evaluations use every train deck of the pool: 28366)
	BeliefPool string  // pool.tsv of the closed list
	CPUCT      float64 // 0: 0.5
	Greedy     bool    // raw policy picks argmax (default: sample, as the evaluations' raw seats)
	CardsDir   string
	// Play-out search (exp 060; playout.go): Playout play-outs per candidate move (0: off, the seat uses NewGame's
	// sims). It needs GoNet, the model's .orgw export (organic/export_go.py): the play-out rows are answered in Go on
	// GoThreads goroutines (default 1), since the arena's Evaluator answers one row at a time. PlayoutRows (default
	// 128) and PlayoutTau (default 0.02) as exp 060 stage 2; turns 2, depth 40, at most 16 candidates.
	Playout     int
	PlayoutRows int
	PlayoutTau  float64
	GoNet       string
	GoThreads   int
}

// Arena plays a model in live games.
type Arena struct {
	mu   sync.Mutex
	e    *Env
	ev   Evaluator
	err  error // the last evaluation error (a model ask cannot fail inside search; Pick reports it)
	O    int
	bufs *Buffers
}

// NewArena builds the arena's Env (set fdn, one row, search mode) and loads the closed list.
func NewArena(cfg ArenaConfig, ev Evaluator) (*Arena, error) {
	if cfg.Belief <= 0 || cfg.BeliefPool == "" {
		return nil, errors.New("organic arena: a closed list is required (Belief > 0, BeliefPool)")
	}
	cpuct := cfg.CPUCT
	if cpuct == 0 {
		cpuct = 0.5
	}
	ec := Config{Set: "fdn", Decks: []string{cfg.Deck}, Batch: 1, Tokens: 96, Options: 128, Mulligans: 2,
		Workers: 1, CardsDir: cfg.CardsDir, Search: true, Sims: 1, CPUCT: cpuct, Greedy: cfg.Greedy,
		OppBelief: cfg.Belief, OppBeliefPool: cfg.BeliefPool}
	if cfg.Playout > 0 {
		if cfg.GoNet == "" {
			return nil, errors.New("organic arena: play-out search needs GoNet (the model's .orgw export)")
		}
		ec.Playout, ec.PlayoutRows, ec.PlayoutTau = cfg.Playout, cfg.PlayoutRows, cfg.PlayoutTau
		if ec.PlayoutRows <= 0 {
			ec.PlayoutRows = 128
		}
		if ec.PlayoutTau == 0 {
			ec.PlayoutTau = 0.02
		}
		ec.PlayoutTurns, ec.PlayoutDepth, ec.PlayoutCap = 2, 40, 16
		ec.GoNet, ec.GoThreads = []string{cfg.GoNet}, max(1, cfg.GoThreads)
		ec.Batch = 1 + ec.PlayoutRows // row 0 the game, the rest the play-outs (all answered in Go)
	}
	e, err := New(ec)
	if err != nil {
		return nil, err
	}
	B, T, O := ec.Batch, ec.Tokens, ec.Options
	b := &Buffers{TokF: make([]float32, B*T*TokNF), TokI: make([]int32, B*T*TokNI), NTok: make([]int32, B),
		GloF: make([]float32, B*GloNF), GloI: make([]int32, B*GloNI), OptI: make([]int32, B*O*OptNI),
		OptF: make([]float32, B*O*OptNF), NOpt: make([]int32, B), Seat: make([]int32, B), Game: make([]int64, B),
		Active: make([]int32, B), EndGame: make([]int64, B), EndCode: make([]int32, B), EndWinner: make([]int32, B),
		EndSeat: make([]int32, B), EndDeal: make([]int32, B), EndTurns: make([]int32, B), Deal: make([]int32, B)}
	if err := e.Bind(b); err != nil {
		return nil, err
	}
	if err := e.BindSearch(&SearchBuffers{Model: make([]int32, B), Logits: make([]float32, B*O), Value: make([]float32, B)}); err != nil {
		return nil, err
	}
	return &Arena{e: e, ev: ev, O: O, bufs: b}, nil
}

// Belief is the closed list's deck lists, for the game tables (dirac/adapter ExtraDecks).
func (a *Arena) Belief() [][]cardset.Entry { return a.e.belief }

// evalRow answers row 0 through the Evaluator (pyEval.wait).
func (a *Arena) evalRow() {
	b, sb := a.e.b, a.e.sb
	nt, no := int(b.NTok[0]), int(b.NOpt[0])
	r := Row{NTok: nt, NOpt: no, TokF: b.TokF[:nt*TokNF], TokI: b.TokI[:nt*TokNI], GloF: b.GloF[:GloNF],
		GloI: b.GloI[:GloNI], OptI: b.OptI[:no*OptNI], OptF: b.OptF[:no*OptNF]}
	v, err := a.ev.Eval(r, sb.Logits[:no])
	if err != nil {
		if a.err == nil {
			a.err = err
		}
		for j := range sb.Logits[:no] {
			sb.Logits[j] = 0
		}
		v = 0
	}
	sb.Value[0] = v
	b.Active[0] = 0
}

// ArenaGame is one seat of one live game.
type ArenaGame struct {
	a        *Arena
	sl       *slot
	z        *modelSeat
	Sims     int  // the search's simulations (0: raw policy)
	Searched bool // the closed list is in the game's table, so the seat searches
}

// NewGame starts a seat on tbl, the live game's table, with sims simulations per searched decision (0: raw policy;
// with play-out search, any sims > 0 turns it on).
// The seat searches only if every closed-list deck's cards are in tbl (dirac/adapter ExtraDecks); otherwise it plays
// its raw policy, since a search without the closed list would deal the opponent's real hidden cards.
func (a *Arena) NewGame(tbl *kop.Table, sims int, seed uint64) (*ArenaGame, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	m := &matchup{tbl: tbl, poolOf: make([]int32, len(tbl.Cards)), refs: 1}
	at := make(map[string]kop.CardID, len(tbl.Cards))
	for c := len(tbl.Cards) - 1; c >= 0; c-- {
		name := tbl.CardName(kop.CardID(c))
		at[name] = kop.CardID(c)
		id, ok := a.e.poolName[name]
		if !ok {
			id = -1
		}
		m.poolOf[c] = id
	}
	searched := false
	if sims > 0 {
		var bel [][]kop.CardID
		for _, deck := range a.e.belief {
			var ids []kop.CardID
			for _, en := range deck {
				id, ok := at[en.Name]
				if !ok {
					ids = nil
					break
				}
				for k := 0; k < en.Count; k++ {
					ids = append(ids, id)
				}
			}
			if ids != nil {
				bel = append(bel, ids)
			}
		}
		if len(bel) == len(a.e.belief) {
			m.belief = search.NewBelief(tbl, bel)
			searched = true
		} else {
			sims = 0
		}
	}
	sl := &slot{e: a.e, rng: splitmix(seed ^ 0x9E3779B97F4A7C15), optMap: make([]int, a.O), learner: -1, seatRep: -1}
	sl.s.UseForkPool(dirac.NewForkPool())
	sl.m = m
	z := a.e.newModelSeat(sl, 0, 0, sims)
	z.ev.wait = a.evalRow
	z.newGame(m.belief, splitmix(seed^0x5bd1e995))
	return &ArenaGame{a: a, sl: sl, z: z, Sims: sims, Searched: searched}, nil
}

// Pick is the seat's action at kernel step d of position s (s on the game's table; d.Player is the seat).
func (g *ArenaGame) Pick(s *dirac.State, d *dirac.Decision) (dirac.Action, error) {
	a := g.a
	a.mu.Lock()
	defer a.mu.Unlock()
	if d.N == 0 {
		return 0, errors.New("organic arena: a step with no options")
	}
	if d.N == 1 {
		return d.Options[0], nil
	}
	a.err = nil
	g.sl.s.CopyFrom(s)
	g.sl.s.SetNoElide(false) // the served game poses every decision; a3 trained and searches with forced ones applied
	g.sl.d = *d
	act := g.z.pick(g.sl)
	if arenaDebug {
		b := a.e.b
		fmt.Fprintf(os.Stderr, "arena: p%d kind %d sub %d turn %d N %d nopt %d ntok %d -> %v (kind %d) logits %v value %.3f\n",
			d.Player, d.Kind, d.Sub, s.Turn(), d.N, b.NOpt[0], b.NTok[0], act, act.Kind(), a.e.sb.Logits[:b.NOpt[0]], a.e.sb.Value[0])
	}
	if a.err != nil {
		return 0, fmt.Errorf("organic arena: model: %w", a.err)
	}
	for _, o := range d.Options[:d.N] {
		if o == act {
			return act, nil
		}
	}
	return 0, errors.New("organic arena: the pick is not on offer")
}

// Stats are the arena's running counters (searches, fallbacks, evaluations).
func (g *ArenaGame) Stats() Stats { return g.sl.sst }
