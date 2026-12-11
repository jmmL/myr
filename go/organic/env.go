package organic

import (
	"errors"
	"fmt"
	"os"
	"runtime"
	"sync"
	"sync/atomic"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/lab"
	"github.com/adams-shaun/gorge/dirac/search"
	"github.com/adams-shaun/gorge/dirac/search/hbot"
)

// Observation layout, per slot (one pending decision). Token 0 is the deciding player, token 1 the opponent.
const (
	TokNF = 64 // token floats
	TokNI = 8  // token ints
	GloNF = 24 // summary floats
	GloNI = 8  // summary ints
	OptNI = 6  // option ints
	OptNF = 4  // option floats

	VocabZone     = 8
	VocabStackK   = 4
	VocabDecision = 16
	VocabChoice   = 128
	VocabStep     = 16
	VocabAction   = 32
	VocabMode     = 64
)

// Token zone codes (token int 1).
const (
	ZPlayer = iota
	ZHand
	ZBattlefield
	ZGraveyard
	ZExile
	ZStack
	ZOffered // an object shown only because an option names it (a library search, a revealed hand card)
)

// Opponent kinds for the seat the model does not play.
const (
	OppSelf    = 0 // the model plays both seats
	OppRandom  = 1
	OppHBot    = 2
	OppNetwork = 3 // a .dzgw network through dirac/search (netopp.go)
)

// End codes.
const (
	EndNone      = 0
	EndNatural   = 1 // a player won
	EndDraw      = 2 // a draw or an engine stall
	EndTruncated = 3 // over the decision cap
)

// Deal is one fixed game: deck indexes for seat 0 and 1, the seed, and the seat the model plays (-1: both).
type Deal struct {
	A, B    int
	Seed    uint64
	Learner int
}

// Config configures an Env.
type Config struct {
	Set          string   `json:"set"`
	Decks        []string `json:"decks"`         // deck json paths
	Batch        int      `json:"batch"`         // slots
	Tokens       int      `json:"tokens"`        // token cap per observation
	Options      int      `json:"options"`       // option cap per observation
	Seed         uint64   `json:"seed"`          // stream seed for random deals
	Mulligans    int      `json:"mulligans"`     // London mulligans per player (dirac default 2)
	Opp          int      `json:"opp"`           // OppSelf, OppRandom or OppHBot
	MaxDecisions int      `json:"max_decisions"` // per game, both seats, including the opponent's
	Pairs        [][2]int `json:"pairs"`         // random deals draw from these deck pairs (empty: any two decks)
	Deals        []Deal   `json:"deals"`         // fixed deals, played once each, in order; random deals when empty
	Workers      int      `json:"workers"`
	CardsDir     string   `json:"cards_dir"` // the card corpus (GORGE_CARDS), for callers whose environment Go cannot read
	// OppNetwork's seat (netopp.go): the .dzgw path, search simulations (0: raw policy), PUCT constant, argmax policy
	OppNet    string  `json:"opp_net"`
	OppSims   int     `json:"opp_sims"`
	OppCPUCT  float64 `json:"opp_cpuct"`
	OppGreedy bool    `json:"opp_greedy"`
	// closed list for the network's search (dplay -belief): this many train decks of the pool.tsv (0: open list)
	OppBelief     int    `json:"opp_belief"`
	OppBeliefPool string `json:"opp_belief_pool"`
	OppBeliefSeed uint64 `json:"opp_belief_seed"`
	// Search mode (search.go): the caller's model plays through dirac/search with Sims simulations (0: raw policy
	// sampled in Go; Greedy: argmax). Under OppSelf the deal's learner seat is model 0 and the other seat model 1 with
	// OppModelSims (a deal with Learner -1: model 0 plays both). The closed list is OppBelief's.
	Search       bool    `json:"search"`
	Sims         int     `json:"sims"`
	OppModelSims int     `json:"opp_model_sims"`
	CPUCT        float64 `json:"cpuct"`
	Greedy       bool    `json:"greedy"`
	// SearchDebug (diagnostics, 054): 1 flip the value's sign, 2 don't search attackers/blockers, 4 value fixed at 0.5,
	// 8 model 0's raw picks are argmax, 16 per-creature attack/block chains (search.Options.PerCreature),
	// 64 declarations searched as subsets (dirac/search's default; the organic default is one pick at a time, SeqDecl)
	SearchDebug int `json:"search_debug"`
	// Training with search (054 step B; needs BindRecord): Record hands every model-seat decision back to the caller
	// as a record row (search.go recordRow); Noise mixes Dirichlet noise into each searched root's priors; a seat's
	// first SampleMoves searched decisions of a game pick a root move with probability proportional to its visits
	// (-1: every decision), the rest the search's own choice.
	Record      bool `json:"record"`
	Noise       bool `json:"noise"`
	SampleMoves int  `json:"sample_moves"`
	// OppAsync (search mode with OppNetwork): a slot whose network opponent is thinking steps out of the lockstep
	// (SearchStep doesn't wait for it) and rejoins at a later step once its move is made, so a slow opponent search
	// (g011 at thousands of sims) doesn't hold every other slot's model round trip. Same games, same results.
	OppAsync bool `json:"opp_async"`
	// Play-out search (playout.go, exp 060): model 0's seat chooses by Playout play-outs per candidate (0: off; the
	// seat's Sims are then unused). Each game slot owns PlayoutRows rows for them: Batch = games x (1 + PlayoutRows).
	// A play-out stops PlayoutTurns turns after the root's turn (default 2) or after PlayoutDepth model decisions
	// (default 40); the choice is argmax log p + Q / PlayoutTau over at most PlayoutCap candidates (default 16).
	// PlayoutClairvoyant deals the opponent's real hand (a diagnostic, never a bot).
	// GoNet (069): per model id (0 the learner's, 1 the opponent's), an .orgw export of the caller's model
	// (organic/export_go.py). A model with one is evaluated in Go (gonet.go) instead of a round trip to the caller;
	// its rows never become Active. Empty or missing: the caller answers as before.
	GoNet []string `json:"go_net"`
	// GoThreads: goroutines evaluating a play-out round's rows in Go (default 1; the tree search asks one at a time)
	GoThreads int `json:"go_threads"`
	// PlayoutWorkers (exp 071): goroutines stepping a slot's play-out rows, each with its own rows, fork pool and
	// world dealer, and each answering its own rows in Go when the seat's model has a Go network (default GoThreads,
	// at least 1). Results do not depend on it: play-out k deals the same world and draws the same random stream on
	// any worker, and Q sums in play-out order.
	PlayoutWorkers     int     `json:"playout_workers"`
	Playout            int     `json:"playout"`
	PlayoutRows        int     `json:"playout_rows"`
	PlayoutTurns       int     `json:"playout_turns"`
	PlayoutDepth       int     `json:"playout_depth"`
	PlayoutTau         float64 `json:"playout_tau"`
	PlayoutCap         int     `json:"playout_cap"`
	PlayoutClairvoyant bool    `json:"playout_clairvoyant"`
	// OppPlayout (exp 065): model 1's seat also chooses by play-out search, OppPlayout play-outs per candidate, with the
	// same rows and settings as model 0 (Playout must be > 0; the seats share the slot's rows, one decides at a time).
	// So a match can set two play-out counts against each other. 0: model 1 as before (raw, or OppModelSims).
	OppPlayout int `json:"opp_playout"`
	// a4 training (exp 074). PlayoutFrac: a play-out seat searches only this share of its eligible decisions (drawn
	// from the slot's random stream) and samples the rest from its policy (<= 0 or >= 1: searches every one, as
	// before). PlayoutTargetTau: temperature of a searched record row's policy target (search.go recordAct; default
	// PlayoutTau). SplitSeats: under OppSelf, random deals draw a learner seat (model 0) and give the other seat to
	// model 1 (e.g. a frozen past copy in Go), as fixed deals with a Learner do; off: model 0 plays both seats.
	// PlayoutHalving / OppPlayoutHalving (exp 066): model 0's / model 1's play-out seat spends its Playout x C
	// play-outs by sequential halving (playout.go) instead of equally; decisions with fewer than 3 candidates are
	// unchanged.
	PlayoutHalving    bool    `json:"playout_halving"`
	OppPlayoutHalving bool    `json:"opp_playout_halving"`
	PlayoutFrac       float64 `json:"playout_frac"`
	PlayoutTargetTau  float64 `json:"playout_target_tau"`
	SplitSeats        bool    `json:"split_seats"`
	// RootPar (rootpar.go): model 0's tree-searching seat runs RootPar independent search trees per decision, Sims /
	// RootPar simulations each, on their own goroutines; each tree's model asks go to its own row, so one caller step
	// answers up to RootPar asks of a game (root parallelism). The root move is the most-visited over all trees among
	// the trees' own choices. Each game slot owns RootPar extra rows: Batch = games x (1 + RootPar). 0 or 1: off (one
	// tree, bit-identical to before). Model 1 keeps one tree (so a match can set root-parallel against serial). Not with
	// Playout, Record or SampleMoves.
	RootPar int `json:"root_par"`
	// OppRootPar: the same for model 1's tree-searching seat (exp 060 stage 2: a3 + play-out search, model 0, against
	// a3 + root-parallel tree search, model 1). The two seats share the slot's extra rows (one decides at a time):
	// Batch = games x (1 + max(playout_rows, root_par, opp_root_par)). Not with Record or SampleMoves.
	OppRootPar int `json:"opp_root_par"`
	// PlayoutJudge (exp 078): per model id, an .orgw export whose value head scores that model's play-outs at their
	// stop points (a component swap: the seat's own model still ranks candidates and plays both sides). Needs the
	// seat's model in Go (GoNet). Empty or missing: the seat's own model judges, as before.
	PlayoutJudge []string `json:"playout_judge"`
	// ExploreMull (exp 080, training only): model 0's sampled mulligan decisions (keep / mulligan) are drawn from
	// (1 - ExploreMull) x policy + ExploreMull x uniform, so a decision whose odds have gone to ~100% keeps being
	// tried. The record row still carries the policy's own log-probability of the move taken. 0: off.
	ExploreMull float64 `json:"explore_mull"`
	// OppPlayoutTurns / OppPlayoutDepth (exp 079): model 1's play-out seat stops its imagined games at its own horizon
	// (0: model 1 uses PlayoutTurns / PlayoutDepth, as before), so two horizons can play each other.
	OppPlayoutTurns int `json:"opp_playout_turns"`
	OppPlayoutDepth int `json:"opp_playout_depth"`
	// Shadow (exp 086, a diagnostic): second opinions. After model 0's play-out seat chooses a move, each entry (at
	// most MaxShadow) searches the same position again with its own settings, and Stats counts by decision category
	// how often it would have played another move (ShDiff of ShDec) and, by its own Q, how much better its move looked
	// than the one played (ShRegret / ShRegretN). The games are exactly those without Shadow. Needs model 0 in Go.
	Shadow []ShadowCfg `json:"shadow"`
}

// ShadowCfg is one second opinion (Config.Shadow). Zero values take the main search's setting.
type ShadowCfg struct {
	Playout int `json:"playout"` // play-outs per candidate
	Turns   int `json:"turns"`   // horizon in turns
	Depth   int `json:"depth"`   // play-out model-decision cap
	// Player: an .orgw whose policy ranks the candidates and plays both sides of the play-outs ("": model 0's network);
	// Judge: an .orgw whose value head scores the stop points ("": the player's). Model 0's PlayoutJudge is not used.
	Player string `json:"player"`
	Judge  string `json:"judge"`
	// Salt: 0 deals the same worlds and random streams as the main search (differences come from the settings
	// alone); another value deals other worlds (with the main settings: the search's own noise floor).
	Salt uint64 `json:"salt"`
}

// MaxShadow caps Config.Shadow (Stats keeps fixed arrays).
const MaxShadow = 8

type shadowNets struct{ p, j *GoNet }

// Buffers are the caller's arrays the Env writes each observation and result into, slot-major.
type Buffers struct {
	TokF   []float32 // B*T*TokNF
	TokI   []int32   // B*T*TokNI
	NTok   []int32   // B
	GloF   []float32 // B*GloNF
	GloI   []int32   // B*GloNI
	OptI   []int32   // B*O*OptNI
	OptF   []float32 // B*O*OptNF
	NOpt   []int32   // B
	Seat   []int32   // B: the deciding seat
	Game   []int64   // B: the game id of the pending decision
	Active []int32   // B: 1 when the slot has a pending decision
	// Game ends since the last call: the finished game's id (-1 none), how it ended, the winning seat (-1 none),
	// the model's seat in it (-1 both) and its deal index (-1 random).
	EndGame   []int64
	EndCode   []int32
	EndWinner []int32
	EndSeat   []int32
	EndDeal   []int32
	EndTurns  []int32
	Deal      []int32 // B: the deal index of the pending decision (-1 random)
}

type matchup struct {
	tbl    *kop.Table
	ids    [][]kop.CardID
	poolOf []int32 // matchup CardID -> pool CardID
	facts  *hbot.Facts
	nt     *netTable
	belief *search.Belief // the closed list over Config.OppBelief decks (nil: open list)
	refs   int
}

type slot struct {
	s       dirac.State
	d       dirac.Decision
	p       dirac.Projection
	m       *matchup
	key     [2]int
	game    int64
	deal    int
	learner int // the seat the model plays (-1: both)
	seatRep int // the seat reported as the model's in game ends (a fixed deal's Learner)
	steps   int
	starter uint8
	active  bool
	rng     uint64
	bot     *hbot.Bot
	net     *netSeat
	// search mode
	e        *Env
	resume   chan struct{}
	done     bool
	sst      Stats
	mseat    [2]*modelSeat
	gameSeed uint64
	optMap   []int
	tokOf    [dirac.MaxObj]int16
	tokObj   []int32     // token -> Obj (-1 players and stack abilities), for the hidden-information test
	busy     atomic.Bool // OppAsync: the network opponent is thinking outside the lockstep
	rp       []*rpSub    // RootPar: the slot's extra rows (rootpar.go)
}

// Stats are running counters.
type Stats struct {
	Games, Decisions, OppDecisions, Natural, Draws, Truncated, OptTrunc, TokTrunc, OppFallbacks int64
	// search mode: network evaluations asked, answered from the cache, searches run, search fallbacks to the raw policy
	Evals, CacheHits, Searches, Searched, Sims, Fallbacks int64
	BadDeals                                              int64 // matchups that failed to build (skipped)
	Records                                               int64 // record rows with a policy target (Config.Record)
	GoEvals                                               int64 // network evaluations answered in Go (Config.GoNet)
	// play-out search (playout.go): decisions, play-outs, model policy asks inside them, stop reasons, candidates,
	// decisions over PlayoutCap, moves not legal in a dealt world, decisions and overrules of the model's top choice
	// by category (land, combat, cast, other), summed max-min Q over candidates, nanoseconds inside pick
	PoDecisions, PoPlayouts, PoEvals, PoStopTurn, PoStopDepth, PoStopEnd, PoCands, PoCapped, PoMiss int64
	PoByKind, PoOverByKind                                                                          [4]int64
	PoQSpread                                                                                       float64
	PoNanos                                                                                         int64
	PoSHDecisions                                                                                   int64 // decisions searched by halving (066)
	PoChosenN                                                                                       int64 // play-outs on the move played, summed
	// second opinions (Config.Shadow, exp 086), by entry: decisions and disagreements by category, Q(own pick) -
	// Q(main's move) summed over ShRegretN decisions where main's move was among its candidates, play-outs, searches
	// with no scored candidate, nanoseconds
	ShDec, ShDiff                          [MaxShadow][4]int64
	ShRegret                               [MaxShadow]float64
	ShRegretN, ShPlayouts, ShFail, ShNanos [MaxShadow]int64
}

// Env is a batch of dirac games.
type Env struct {
	cfg      Config
	set      cardset.Set
	pool     *kop.Table
	poolName map[string]int32
	Cards    *CardTables
	decks    []lab.Deck
	mu       sync.Mutex
	cache    map[[2]int]*matchup
	slots    []*slot
	b        *Buffers
	gonets   []*GoNet     // Config.GoNet, by model id (nil entries: the caller answers)
	judges   []*GoNet     // Config.PlayoutJudge, by model id (nil: the model judges its own play-outs)
	shadows  []shadowNets // Config.Shadow's networks (nil: model 0's / the player's)
	nextGame int64
	nextDeal int
	dcfg     dirac.Config
	ns       *netShared
	belief   [][]cardset.Entry // closed-list deck lists (OppBelief)
	sb       *SearchBuffers
	pk       *PeekBuffers // training-only targets (peek.go)
	ready    chan int     // OppAsync: slots whose opponent move is made, waiting to rejoin
	badDeals int64        // deals whose matchup failed to build
	gen      uint64       // model generation (SearchFlush): part of every cache key
	wg       sync.WaitGroup
	leafHook func(i int, s *dirac.State, d *dirac.Decision) // tests: every encoded search position
	pickHook func(deal int, a dirac.Action, q []float64)    // tests: every play-out search choice and its candidates' Q sums
	stats    Stats
	games    int     // game slots (Batch without extra rows)
	rows     int     // extra rows per game slot (play-out rows or root-parallel trees; 0: none)
	rowSlot  []*slot // row -> the slot whose encoder scratch wrote it (game slots and play-out rows)
}

// New builds an Env: loads the set, its pool table and the decks.
func New(cfg Config) (*Env, error) {
	if cfg.Set == "" {
		cfg.Set = "fdn"
	}
	if cfg.Batch <= 0 {
		cfg.Batch = 256
	}
	if cfg.Tokens <= 0 {
		cfg.Tokens = 96
	}
	if cfg.Options <= 0 {
		cfg.Options = 128
	}
	if cfg.MaxDecisions <= 0 {
		cfg.MaxDecisions = 4000
	}
	if cfg.Workers <= 0 {
		cfg.Workers = runtime.GOMAXPROCS(0)
	}
	if len(cfg.Decks) < 1 {
		return nil, errors.New("organic: no decks")
	}
	if cfg.CardsDir != "" {
		os.Setenv("GORGE_CARDS", cfg.CardsDir)
	}
	set, err := cardset.ByName(cfg.Set)
	if err != nil {
		return nil, err
	}
	pool, err := set.Pool()
	if err != nil {
		return nil, err
	}
	e := &Env{cfg: cfg, set: set, pool: pool, poolName: map[string]int32{}, cache: map[[2]int]*matchup{}}
	for i := range pool.Cards {
		name := pool.CardName(kop.CardID(i))
		if _, dup := e.poolName[name]; !dup {
			e.poolName[name] = int32(i)
		}
	}
	e.Cards = BuildCardTables(pool)
	for m, path := range cfg.GoNet {
		if err = e.SetGoNet(m, path); err != nil {
			return nil, err
		}
	}
	for m, path := range cfg.PlayoutJudge {
		var gn *GoNet
		if path != "" {
			if m >= len(cfg.GoNet) || cfg.GoNet[m] == "" {
				return nil, fmt.Errorf("organic: playout_judge %d needs go_net %d", m, m)
			}
			if gn, err = LoadGoNet(path); err != nil {
				return nil, err
			}
			if gn.C != e.Cards.N+1 {
				return nil, fmt.Errorf("organic: playout_judge %d (%s) has %d card rows, this pool %d", m, path, gn.C, e.Cards.N+1)
			}
		}
		e.judges = append(e.judges, gn)
	}
	if len(cfg.Shadow) > 0 {
		if len(cfg.Shadow) > MaxShadow || cfg.Playout <= 0 || len(e.gonets) == 0 || e.gonets[0] == nil {
			return nil, fmt.Errorf("organic: shadow needs playout > 0, model 0 in Go (go_net) and at most %d entries", MaxShadow)
		}
		load := func(path string) (*GoNet, error) {
			gn, err := LoadGoNet(path)
			if err == nil && gn.C != e.Cards.N+1 {
				err = fmt.Errorf("organic: shadow net %s has %d card rows, this pool %d", path, gn.C, e.Cards.N+1)
			}
			return gn, err
		}
		for _, sh := range cfg.Shadow {
			var nets shadowNets // nil: model 0's network (as set when searching), or the player's as judge
			if sh.Player != "" {
				if nets.p, err = load(sh.Player); err != nil {
					return nil, err
				}
			}
			if sh.Judge != "" {
				if nets.j, err = load(sh.Judge); err != nil {
					return nil, err
				}
			}
			e.shadows = append(e.shadows, nets)
		}
	}
	if cfg.Opp == OppNetwork {
		if e.ns, err = newNetShared(cfg, set); err != nil {
			return nil, err
		}
	}
	if cfg.PlayoutRows < 0 || cfg.Playout > 0 && (!cfg.Search || cfg.PlayoutRows == 0 || cfg.Batch%(1+cfg.PlayoutRows) != 0) {
		return nil, errors.New("organic: play-out search needs search mode and Batch = games x (1 + playout_rows)")
	}
	if cfg.OppPlayout < 0 || cfg.OppPlayout > 0 && (cfg.Playout <= 0 || cfg.OppModelSims > 0 || cfg.OppRootPar > 1) {
		return nil, errors.New("organic: opp_playout needs playout > 0 and no opp_model_sims or opp_root_par")
	}
	if cfg.PlayoutFrac < 0 || cfg.PlayoutTargetTau < 0 || cfg.SplitSeats && (!cfg.Search || cfg.Opp != OppSelf) {
		return nil, errors.New("organic: playout_frac and playout_target_tau must be >= 0; split_seats needs search mode under OppSelf")
	}
	if cfg.RootPar > 1 && (!cfg.Search || cfg.Playout > 0 || cfg.Record || cfg.SampleMoves != 0 || cfg.Batch%(1+cfg.RootPar) != 0) {
		return nil, errors.New("organic: root_par needs search mode, no playout, record or sample_moves, and Batch = games x (1 + root_par)")
	}
	if cfg.OppRootPar > 1 && (!cfg.Search || cfg.OppModelSims == 0 || cfg.Record || cfg.SampleMoves != 0) {
		return nil, errors.New("organic: opp_root_par needs search mode, opp_model_sims > 0, no record or sample_moves")
	}
	if cfg.Search && (cfg.Sims > 0 || cfg.OppModelSims > 0 || cfg.Playout > 0) && cfg.OppBelief <= 0 && !cfg.PlayoutClairvoyant {
		return nil, errors.New("organic: a searching model seat needs the closed list (OppBelief > 0): an open list deals the opponent's real hidden cards")
	}
	if cfg.OppBelief > 0 {
		if e.belief, err = beliefDecks(cfg, set); err != nil {
			return nil, err
		}
	}
	for _, p := range cfg.Decks {
		d, err := lab.ReadDeck(p)
		if err != nil {
			return nil, fmt.Errorf("organic: deck %s: %w", p, err)
		}
		e.decks = append(e.decks, d)
	}
	for i, pr := range cfg.Pairs {
		if pr[0] < 0 || pr[0] >= len(e.decks) || pr[1] < 0 || pr[1] >= len(e.decks) {
			return nil, fmt.Errorf("organic: pair %d out of range", i)
		}
	}
	e.dcfg = dirac.LockstepConfig(dirac.SurfaceAutopay)
	e.dcfg.Mulligans = uint8(cfg.Mulligans)
	switch {
	case cfg.Playout > 0:
		e.rows = cfg.PlayoutRows
	case cfg.RootPar > 1:
		e.rows = cfg.RootPar
	}
	if cfg.OppRootPar > 1 {
		e.rows = max(e.rows, cfg.OppRootPar)
		if cfg.Batch%(1+e.rows) != 0 {
			return nil, errors.New("organic: opp_root_par needs Batch = games x (1 + max(playout_rows, root_par, opp_root_par))")
		}
	}
	e.games = cfg.Batch / (1 + e.rows)
	e.slots = make([]*slot, e.games)
	e.rowSlot = make([]*slot, cfg.Batch)
	for i := range e.slots {
		sl := &slot{e: e, rng: splitmix(cfg.Seed ^ uint64(i+1)*0x9E3779B97F4A7C15), optMap: make([]int, cfg.Options)}
		sl.s.UseForkPool(dirac.NewForkPool())
		e.slots[i] = sl
		e.rowSlot[i] = sl
	}
	return e, nil
}

// Config returns the effective configuration.
func (e *Env) Config() Config { return e.cfg }

// Stats returns the running counters.
func (e *Env) Stats() Stats {
	st := e.stats
	if e.cfg.Search {
		st = e.searchStats()
	}
	e.mu.Lock()
	st.BadDeals = e.badDeals
	e.mu.Unlock()
	return st
}

// Bind sets the arrays observations are written into.
func (e *Env) Bind(b *Buffers) error {
	B, T, O := e.cfg.Batch, e.cfg.Tokens, e.cfg.Options
	if len(b.TokF) != B*T*TokNF || len(b.TokI) != B*T*TokNI || len(b.NTok) != B || len(b.GloF) != B*GloNF ||
		len(b.GloI) != B*GloNI || len(b.OptI) != B*O*OptNI || len(b.OptF) != B*O*OptNF || len(b.NOpt) != B ||
		len(b.Seat) != B || len(b.Game) != B || len(b.Active) != B || len(b.EndGame) != B || len(b.EndCode) != B ||
		len(b.EndWinner) != B || len(b.EndSeat) != B || len(b.EndDeal) != B || len(b.EndTurns) != B || len(b.Deal) != B {
		return errors.New("organic: buffer sizes do not match the config")
	}
	e.b = b
	return nil
}

func splitmix(x uint64) uint64 {
	x += 0x9E3779B97F4A7C15
	x = (x ^ x>>30) * 0xBF58476D1CE4E5B9
	x = (x ^ x>>27) * 0x94D049BB133111EB
	return x ^ x>>31
}

func (sl *slot) next() uint64 { sl.rng = splitmix(sl.rng); return sl.rng }

func (sl *slot) intn(n int) int { return int(sl.next() % uint64(n)) }

func (e *Env) getMatchup(key [2]int) (*matchup, error) {
	e.mu.Lock()
	defer e.mu.Unlock()
	if m, ok := e.cache[key]; ok {
		m.refs++
		return m, nil
	}
	var tbl *kop.Table
	var a, b []kop.CardID
	var bel [][]kop.CardID
	var err error
	if len(e.belief) > 0 { // the table also holds the belief decks' cards
		lists := append([][]cardset.Entry{e.decks[key[0]].Cards, e.decks[key[1]].Cards}, e.belief...)
		var ids [][]kop.CardID
		if tbl, ids, err = e.set.MatchupN(lists); err != nil {
			return nil, err
		}
		a, b, bel = ids[0], ids[1], ids[2:]
	} else if tbl, a, b, err = e.set.Matchup(e.decks[key[0]].Cards, e.decks[key[1]].Cards); err != nil {
		return nil, err
	}
	dirac.Register(tbl)
	m := &matchup{tbl: tbl, ids: [][]kop.CardID{a, b}, poolOf: make([]int32, len(tbl.Cards)), refs: 1}
	for c := range tbl.Cards {
		id, ok := e.poolName[tbl.CardName(kop.CardID(c))]
		if !ok {
			id = -1
		}
		m.poolOf[c] = id
	}
	if e.cfg.Opp == OppHBot {
		m.facts = hbot.NewFacts(tbl)
	}
	if e.ns != nil {
		if m.nt, err = e.ns.table(tbl, e.set); err != nil {
			return nil, err
		}
	}
	if len(bel) > 0 {
		m.belief = search.NewBelief(tbl, bel)
	}
	if len(e.cache) > 1024 { // drop unused tables
		for k, old := range e.cache {
			if old.refs == 0 {
				dirac.ReleaseTable(old.tbl)
				delete(e.cache, k)
			}
		}
	}
	e.cache[key] = m
	return m, nil
}

func (e *Env) putMatchup(m *matchup) {
	e.mu.Lock()
	m.refs--
	e.mu.Unlock()
}

// newGame deals the slot's next game; false when fixed deals are exhausted.
func (e *Env) newGame(sl *slot) bool {
	for tries := 0; tries < 100; tries++ {
		var key [2]int
		var seed uint64
		learner := -1
		deal := -1
		e.mu.Lock()
		if len(e.cfg.Deals) > 0 {
			if e.nextDeal >= len(e.cfg.Deals) {
				e.mu.Unlock()
				return false
			}
			deal = e.nextDeal
			e.nextDeal++
			d := e.cfg.Deals[deal]
			key, seed, learner = [2]int{d.A, d.B}, d.Seed, d.Learner
		}
		id := e.nextGame
		e.nextGame++
		e.mu.Unlock()
		if deal < 0 {
			if len(e.cfg.Pairs) > 0 {
				key = e.cfg.Pairs[sl.intn(len(e.cfg.Pairs))]
				if sl.intn(2) == 1 {
					key[0], key[1] = key[1], key[0]
				}
			} else {
				key = [2]int{sl.intn(len(e.decks)), sl.intn(len(e.decks))}
			}
			seed = sl.next()
			if e.cfg.Opp != OppSelf || e.cfg.SplitSeats {
				learner = sl.intn(2)
			}
		}
		m, err := e.getMatchup(key)
		if err != nil {
			e.mu.Lock()
			e.badDeals++ // a fixed deal is skipped (its score stays unset); a random one is redrawn
			e.mu.Unlock()
			continue
		}
		if sl.m != nil {
			e.putMatchup(sl.m)
		}
		sl.m, sl.key, sl.game, sl.deal, sl.learner, sl.seatRep, sl.steps = m, key, id, deal, learner, learner, 0
		if e.cfg.Opp == OppSelf {
			sl.learner = -1 // both seats go to the caller (head-to-head: it picks a model per seat)
		}
		var decks [dirac.MaxSeats][]dirac.CardID
		decks[0], decks[1] = m.ids[0], m.ids[1]
		sl.s.InitN(m.tbl, decks, 2, seed, e.dcfg)
		sl.gameSeed = seed
		sl.starter = sl.s.ActivePlayer()
		if m.facts != nil {
			sl.bot = hbot.New(m.facts)
		}
		if m.nt != nil && learner >= 0 {
			if sl.net == nil {
				sl.net = newNetSeat(e.ns)
			}
			sl.net.newGame(e.ns, m.nt, m.belief, splitmix(seed^uint64(2-learner)*0x9e3779b97f4a7c15)) // dplay seatSeeds
		}
		return true
	}
	return false
}

func (e *Env) finish(sl *slot, i int, code int32) {
	over, win := sl.s.Terminal()
	b := e.b
	b.EndGame[i] = sl.game
	b.EndSeat[i] = int32(sl.seatRep)
	b.EndDeal[i] = int32(sl.deal)
	b.EndTurns[i] = int32(sl.s.Turn())
	b.EndWinner[i] = -1
	switch {
	case code == EndTruncated:
		b.EndCode[i] = EndTruncated
	case over && win >= 0:
		b.EndCode[i] = EndNatural
		b.EndWinner[i] = int32(win)
	default:
		b.EndCode[i] = EndDraw
	}
}

// advance runs the slot to its next decision for the model, starting and finishing games as needed.
func (e *Env) advance(sl *slot, i int, st *Stats) {
	for {
		sl.s.StepInto(&sl.d)
		if sl.d.Kind == dirac.DkNone || sl.steps >= e.cfg.MaxDecisions {
			code := int32(EndNatural)
			if sl.d.Kind != dirac.DkNone {
				code = EndTruncated
			}
			e.finish(sl, i, code)
			st.Games++
			switch e.b.EndCode[i] {
			case EndNatural:
				st.Natural++
			case EndDraw:
				st.Draws++
			case EndTruncated:
				st.Truncated++
			}
			if !e.newGame(sl) {
				sl.active = false
				return
			}
			continue
		}
		if sl.learner >= 0 && int(sl.d.Player) != sl.learner {
			var a dirac.Action
			switch {
			case e.cfg.Opp == OppHBot && sl.bot != nil:
				a = sl.d.Options[sl.bot.Pick(&sl.s, &sl.d)]
			case sl.net != nil:
				f := sl.net.fallbacks
				a = sl.net.pick(&sl.s, &sl.d)
				st.OppFallbacks += int64(sl.net.fallbacks - f)
			default:
				a = sl.d.Options[sl.intn(int(sl.d.N))]
			}
			sl.s.Apply(a)
			sl.steps++
			st.OppDecisions++
			continue
		}
		sl.active = true
		e.encode(sl, i, st)
		return
	}
}

func (e *Env) clearEnds() {
	b := e.b
	for i := range b.EndGame {
		b.EndGame[i], b.EndCode[i], b.EndWinner[i], b.EndSeat[i], b.EndDeal[i], b.EndTurns[i] = -1, 0, -1, -1, -1, 0
	}
}

func (e *Env) parallel(f func(i int, st *Stats)) {
	n := len(e.slots)
	w := e.cfg.Workers
	if w > n {
		w = n
	}
	stats := make([]Stats, w)
	var wg sync.WaitGroup
	for k := 0; k < w; k++ {
		wg.Add(1)
		go func(k int) {
			defer wg.Done()
			for i := k; i < n; i += w {
				f(i, &stats[k])
			}
		}(k)
	}
	wg.Wait()
	for _, s := range stats {
		e.stats.Games += s.Games
		e.stats.Decisions += s.Decisions
		e.stats.OppDecisions += s.OppDecisions
		e.stats.Natural += s.Natural
		e.stats.Draws += s.Draws
		e.stats.Truncated += s.Truncated
		e.stats.OptTrunc += s.OptTrunc
		e.stats.TokTrunc += s.TokTrunc
		e.stats.OppFallbacks += s.OppFallbacks
	}
}

// Reset deals a game in every slot and writes the first observations.
func (e *Env) Reset() error {
	if e.b == nil {
		return errors.New("organic: Bind first")
	}
	e.clearEnds()
	e.parallel(func(i int, st *Stats) {
		sl := e.slots[i]
		sl.active = false
		e.b.Active[i] = 0
		if !e.newGame(sl) {
			return
		}
		e.advance(sl, i, st)
		if sl.active {
			e.b.Active[i] = 1
		}
	})
	return nil
}

// Step applies one chosen option index per active slot and advances every slot to its next decision.
func (e *Env) Step(actions []int32) error {
	if len(actions) != len(e.slots) {
		return errors.New("organic: one action per slot")
	}
	e.clearEnds()
	var bad error
	var badMu sync.Mutex
	e.parallel(func(i int, st *Stats) {
		sl := e.slots[i]
		if !sl.active {
			e.b.Active[i] = 0
			return
		}
		k := int(actions[i])
		if k < 0 || k >= int(e.b.NOpt[i]) {
			badMu.Lock()
			bad = fmt.Errorf("organic: slot %d action %d outside its %d options", i, k, e.b.NOpt[i])
			badMu.Unlock()
			k = 0
		}
		sl.s.Apply(sl.d.Options[sl.optMap[k]])
		sl.steps++
		st.Decisions++
		sl.active = false
		e.advance(sl, i, st)
		if sl.active {
			e.b.Active[i] = 1
		} else {
			e.b.Active[i] = 0
		}
	})
	return bad
}

// TokenObjs is the Obj behind each token of slot i's observation (-1 for players and stack abilities): test use.
func (e *Env) TokenObjs(i int) []int32 { return e.rowSlot[i].tokObj }

// SlotState exposes slot i's game (tests and probes only).
func (e *Env) SlotState(i int) (*dirac.State, *dirac.Decision) { return &e.slots[i].s, &e.slots[i].d }

// SetGoNet loads model m's Go network from an .orgw export ("" removes it: the caller answers that model again) and
// forgets every cached model answer, as SearchFlush. A training loop calls it between steps after each update, so the
// search keeps running on the new weights without a round trip to the caller. Not while an opponent search runs
// outside the lockstep (OppAsync).
func (e *Env) SetGoNet(m int, path string) error {
	if m < 0 || m > 15 {
		return fmt.Errorf("organic: go_net model id %d", m)
	}
	for _, sl := range e.slots {
		if sl.busy.Load() {
			return errors.New("organic: SetGoNet while a slot is busy (OppAsync)")
		}
	}
	var gn *GoNet
	if path != "" {
		var err error
		if gn, err = LoadGoNet(path); err != nil {
			return err
		}
		if gn.C != e.Cards.N+1 { // row 0 is "no card"
			return fmt.Errorf("organic: go_net %d (%s) has %d card rows, this pool %d", m, path, gn.C, e.Cards.N+1)
		}
	}
	for len(e.gonets) <= m {
		e.gonets = append(e.gonets, nil)
	}
	e.gonets[m] = gn
	e.gen++
	return nil
}
