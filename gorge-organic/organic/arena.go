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
	DeckI      []int32   // DeckK: the deciding seat's own list, pool card + 1 (exp 099; deck.go)
	DeckN      []float32 // DeckK: copies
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
	// Stop rule (exp 126; the setting for every crown candidate, a5 included, since 2026-12-13): play
	// worlds in rounds of StopStep (default 8) and stop a move's play-outs once the leader is clear by StopZ paired
	// standard errors, or every rival is confidently within ±StopEq win chance of it. Playout is then the cap. 0: off.
	StopZ, StopEq float64
	StopStep      int
	// OpenNet / BottomNet (exp 134/117/192): a learned opening model (117 open_pNN.json) that may redraw the seat's
	// first hand, and a bottoming model for the first mulligan's bottom choice; "": the policy decides, as before.
	OpenNet, BottomNet string
	// OpenRule / BottomRule (exp 200, a8's opening; exp 245): rule files (organic/fit_200.py) for the keep-or-redraw
	// choice and the bottoming; they need GoNet (the rules read the network's vectors in Go). Not with OpenNet /
	// BottomNet.
	OpenRule, BottomRule string
	// LookTau / LookK (exp 202, a8's search; exp 245): the play-out search's imagined games are played by the
	// look-ahead player at this temperature on LookK re-dealt worlds per option (0: the policy plays them).
	LookTau float64
	LookK   int
	// Speed switches (exp 245), each leaving the moves unchanged: CacheMB, 142's play-out cache (MiB per worker; a8's
	// crowned setting is 4); PlayoutBatch and LookBatch (exp 252) and LookCacheMB (exp 251).
	CacheMB, LookCacheMB    int
	PlayoutBatch, LookBatch bool
	// Set, CardsCompat and PlCtr (arena format toggle): the card pool the model was trained on ("": fdn), the smaller
	// pools it extends (Config.CardsCompat, "fdn,fdnblb" for fdnblbmh3) and exp 227's player counters (MH3 models).
	Set, CardsCompat string
	PlCtr            bool
	// PartialBelief: search when the game's table holds only part of the closed list (MH3, whose whole closed list
	// the matchup guards refuse in one table; dirac/adapter CompatibleDecks). Off: such a game plays raw, as before.
	PartialBelief bool
	// Exp 310, for slow moves: CacheKey128 keeps the two caches above by hash (moves unchanged). DropZ (0: off) gives no
	// more worlds to candidates already beaten by that many standard errors, and MaxAsks (0: off) ends a search after
	// that many network asks; both can change a move, and need StopZ.
	CacheKey128 bool
	DropZ       float64
	MaxAsks     int64
	// Exp 319, both 0 (off) by default: DropFrom, the worlds before the first drop (0: 16), and StopEarlyZ, the standard
	// errors to stop before 8 worlds. It plays rounds of StopStep 4, drops from 8 and needs 3 at the first test.
	DropFrom   int
	StopEarlyZ float64
	// FairShare (exp 279, Config.PlayoutFairShare; 0: off): 1 spreads each search round evenly over the workers. For one
	// game that has the machine to itself, as here; moves unchanged.
	FairShare int
	// UnbiasedDeal, SeenWorlds (exps 134 and 193) and StallSkip (exp 298): the MH3 bot's search as its matches play it.
	// Hidden cards are dealt evenly, cards the seat has seen stay where they are, and an imagined game the engine had to
	// stop says nothing about the move. Each can change a move; a8 and a9 had them off in their matches, a10 only
	// UnbiasedDeal on.
	UnbiasedDeal, SeenWorlds, StallSkip bool
	// LookExt (exp 247, look247.go; part of a10, exp 297): the look-ahead player judges a move after the combat, the
	// stack item or the likely reply it leads to, at the decisions LookExtRule picks (kind -> the policy's top
	// probability below which it does; nil: all). LookExtCombatCap: at most so many moves to finish a combat (0: 12).
	// Needs LookTau.
	LookExt bool
	// Like, if set, is an arena whose closed list and card tables this one shares instead of making the same ones again (in a browser, seconds and 80 MB).
	Like             *Arena
	LookExtRule      map[string]float64
	LookExtCombatCap int
}

// Arena plays a model in live games.
type Arena struct {
	mu   sync.Mutex
	e    *Env
	ev   Evaluator
	err  error // the last evaluation error (a model ask cannot fail inside search; Pick reports it)
	O    int
	bufs *Buffers
	// partialOK (ArenaConfig.PartialBelief): a game whose table holds only part of the closed list still searches
	partialOK bool
}

// NewArena builds the arena's Env (set cfg.Set, fdn by default; one row, search mode) and loads the closed list.
func NewArena(cfg ArenaConfig, ev Evaluator) (*Arena, error) {
	if (cfg.Belief > 0) != (cfg.BeliefPool != "") || cfg.Belief < 0 || cfg.Playout > 0 && cfg.Belief == 0 {
		return nil, errors.New("organic arena: search requires a closed list (Belief > 0, BeliefPool)")
	}
	cpuct := cfg.CPUCT
	if cpuct == 0 {
		cpuct = 0.5
	}
	set := cfg.Set
	if set == "" {
		set = "fdn"
	}
	ec := Config{Set: set, CardsCompat: cfg.CardsCompat, PlCtr: cfg.PlCtr, Decks: []string{cfg.Deck}, Batch: 1, Tokens: 96, Options: 128, Mulligans: 2,
		Workers: 1, CardsDir: cfg.CardsDir, Search: true, CPUCT: cpuct, Greedy: cfg.Greedy,
		OppBelief: cfg.Belief, OppBeliefPool: cfg.BeliefPool}
	if cfg.Belief > 0 {
		ec.Sims = 1
	}
	if cfg.Like != nil {
		if o := cfg.Like.e.cfg; o.Set != ec.Set || o.CardsCompat != ec.CardsCompat || o.OppBelief != ec.OppBelief || o.OppBeliefPool != ec.OppBeliefPool {
			return nil, errors.New("organic arena: Like has other cards or another closed list")
		}
		ec.like = cfg.Like.e
	}
	if cfg.BottomNet != "" && cfg.OpenNet == "" {
		return nil, errors.New("organic arena: BottomNet needs OpenNet")
	}
	if cfg.OpenNet != "" {
		ec.OpenNet = []string{cfg.OpenNet} // model id 0: the arena's seat
	}
	if cfg.BottomNet != "" {
		ec.BottomNet = []string{cfg.BottomNet}
	}
	if (cfg.OpenRule != "" || cfg.BottomRule != "" || cfg.LookTau > 0) && cfg.GoNet == "" {
		return nil, errors.New("organic arena: OpenRule, BottomRule and LookTau need GoNet (the model's .orgw export)")
	}
	if cfg.OpenRule != "" {
		ec.OpenRule = []string{cfg.OpenRule}
	}
	if cfg.BottomRule != "" {
		ec.BottomRule = []string{cfg.BottomRule}
	}
	if cfg.LookTau < 0 || cfg.LookTau > 0 && cfg.Playout <= 0 {
		return nil, errors.New("organic arena: LookTau needs play-out search")
	}
	if cfg.LookExt && cfg.LookTau <= 0 || !cfg.LookExt && (cfg.LookExtRule != nil || cfg.LookExtCombatCap != 0) {
		return nil, errors.New("organic arena: LookExt needs LookTau, and LookExtRule and LookExtCombatCap need LookExt")
	}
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
		ec.PlayoutStopZ, ec.PlayoutStopEq, ec.PlayoutStopStep = cfg.StopZ, cfg.StopEq, cfg.StopStep
		ec.GoNet, ec.GoThreads = []string{cfg.GoNet}, max(1, cfg.GoThreads)
		ec.Batch = 1 + ec.PlayoutRows // row 0 the game, the rest the play-outs (all answered in Go)
		if cfg.LookTau > 0 {
			ec.PlayoutLookTau, ec.PlayoutLookK = []float64{cfg.LookTau}, max(cfg.LookK, 1)
		}
		if cfg.LookExt {
			ec.LookExt, ec.LookExtRule, ec.LookExtCombatCap = []bool{true}, cfg.LookExtRule, cfg.LookExtCombatCap
		}
		ec.PlayoutCacheMB, ec.LookCacheMB = cfg.CacheMB, cfg.LookCacheMB
		ec.PlayoutBatch, ec.LookBatch = cfg.PlayoutBatch, cfg.LookBatch
		ec.PlayoutFairShare = cfg.FairShare
		ec.UnbiasedDeal, ec.SeenWorlds, ec.StallSkip = cfg.UnbiasedDeal, cfg.SeenWorlds, cfg.StallSkip
		ec.CacheKey128, ec.PlayoutDropZ, ec.PlayoutMaxAsks = cfg.CacheKey128, []float64{cfg.DropZ}, []int64{cfg.MaxAsks}
		ec.PlayoutDropFrom, ec.PlayoutStopEarlyZ = []int{cfg.DropFrom}, []float64{cfg.StopEarlyZ}
	} else if cfg.GoNet != "" {
		ec.GoNet, ec.GoThreads = []string{cfg.GoNet}, max(1, cfg.GoThreads)
	}
	if err := checkArenaConfig(ec); err != nil {
		return nil, err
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
	return &Arena{e: e, ev: ev, O: O, bufs: b, partialOK: cfg.PartialBelief}, nil
}

// checkArenaConfig refuses settings no arena bot may play with (exp 245): a search that deals the opponent's real
// hidden cards (PlayoutClairvoyant, exp 194's PlayoutClairvoyantModels) would cheat against a person.
func checkArenaConfig(ec Config) error {
	if ec.PlayoutClairvoyant {
		return errors.New("organic arena: playout_clairvoyant sees the opponent's hand")
	}
	for _, c := range ec.PlayoutClairvoyantModels {
		if c {
			return errors.New("organic arena: playout_clairvoyant_models sees the opponent's hidden cards")
		}
	}
	return nil
}

// Table is the full card table used to encode observations from other engines.
func (a *Arena) Table() *kop.Table { return a.e.pool }

// PickObserved encodes a seat-visible position and returns the index of a
// candidate. The options describe host choices, so they are never applied in
// Dirac. The projection must contain no concealed card identities.
func (g *ArenaGame) PickObserved(p *dirac.Projection, d *dirac.Decision, cast *CastContext, keywords func(dirac.Obj) kop.KwMask) (int, error) {
	a := g.a
	a.mu.Lock()
	defer a.mu.Unlock()
	if d.N == 0 {
		return 0, errors.New("organic arena: a step with no options")
	}
	a.err = nil
	a.e.encodeProjection(g.sl, p, d, 0, &g.sl.sst, cast, keywords)
	a.evalRow()
	if a.err != nil {
		return 0, a.err
	}
	n := int(a.e.b.NOpt[0])
	index := policyIndex(a.e.sb.Logits[:n], a.e.cfg.Greedy, g.sl)
	return g.sl.optMap[index], nil
}

// CardSet is the card set the arena's model and closed list are for: a game on another set has no search.
func (a *Arena) CardSet() string { return a.e.cfg.Set }

// Belief is the closed list's deck lists, for the game tables (dirac/adapter ExtraDecks).
func (a *Arena) Belief() [][]cardset.Entry { return a.e.belief }

// evalRow answers row 0 through the Evaluator (pyEval.wait).
func (a *Arena) evalRow() {
	b, sb := a.e.b, a.e.sb
	nt, no := int(b.NTok[0]), int(b.NOpt[0])
	r := Row{NTok: nt, NOpt: no, TokF: b.TokF[:nt*TokNF], TokI: b.TokI[:nt*TokNI], GloF: b.GloF[:GloNF],
		GloI: b.GloI[:GloNI], OptI: b.OptI[:no*OptNI], OptF: b.OptF[:no*OptNF], DeckI: b.DeckI[:DeckK], DeckN: b.DeckN[:DeckK]}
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

// SetStartingPlayer records the host's starting seat before the first pick
// in a reconstructed game.
func (g *ArenaGame) SetStartingPlayer(seat uint8) {
	g.a.mu.Lock()
	defer g.a.mu.Unlock()
	g.sl.starter, g.sl.startPl = seat, seat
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
	if sims > 0 && len(a.e.belief) == 0 {
		return nil, errors.New("organic arena: search requires a closed list")
	}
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
		// every closed-list deck, or (a per-set closed list the game's decks clash with, dirac/adapter
		// CompatibleDecks) the part that fits beside them: the search deals only decks in the table, never the
		// opponent's own hidden cards. FDN's closed list always fits whole.
		if len(bel) == len(a.e.belief) || a.partialOK && len(bel) > 0 {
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
	if sims == 0 {
		z.po = nil // the arena's play-outs would deal the opponent's real cards without a closed list
	}
	z.ev.wait = a.evalRow
	z.newGame(m.belief, splitmix(seed^0x5bd1e995))
	if h := a.e.help; h != nil && searched { // the helper builds the table while the opening hands are chosen
		if h.drain(); h.up && h.off == "" {
			h.announce(tbl)
		}
	}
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
	g.sl.s.ClearKeepBest()   // a person's seat may pay by it (-human-keep-best); the bot's imagined games pay as in its matches
	g.sl.s.ClearOpenDivide() // nor does a bot's imagined game ask a person to divide what its matches assigned by rule
	g.sl.s.SetAutoTrample()  // and no seat of it, the bot's own included, is asked to divide trample damage
	g.sl.s.SetPlanFees(a.e.dcfg.PlanFees)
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
