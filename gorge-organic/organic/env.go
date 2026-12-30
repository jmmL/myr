package organic

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"runtime"
	"sync"
	"sync/atomic"
	"time"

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
	A, B         int
	Seed         uint64
	Learner      int
	Open         int // exp 090 (search mode, Learner >= 0): OpenFree, OpenKeep or OpenRedraw for the learner seat (opening.go)
	BottomChoice int // exp 117 (search mode, Learner >= 0, Open == OpenRedraw): 0=free; k>=1 forces (k-1)-th unique hand card to bottom
	// HandSeed (exp 200, Learner >= 0): nonzero fixes the learner's first seven and its play or draw from this seed
	// and the learner's deck alone (opening200.go fixHand); the rest of the deal comes from Seed.
	HandSeed uint64
	// RedrawSeed (exp 200 stage A, Open == OpenRedraw): nonzero fixes the seven the learner holds at its first
	// mulligan's bottoming from this seed and its deck alone (opening200.go fixRedraw); the library's order stays
	// random from the deal's seed.
	RedrawSeed uint64
}

// Config configures an Env.
type Config struct {
	// like is an Env whose closed list and card tables (Set, CardsCompat, OppBelief) this one shares (ArenaConfig.Like).
	like         *Env
	Set          string   `json:"set"`
	Decks        []string `json:"decks"`         // deck json paths
	Batch        int      `json:"batch"`         // slots
	Tokens       int      `json:"tokens"`        // token cap per observation
	Options      int      `json:"options"`       // option cap per observation
	Seed         uint64   `json:"seed"`          // stream seed for random deals
	Mulligans    int      `json:"mulligans"`     // London mulligans per player (dirac default 2)
	HandSmoother int      `json:"hand_smoother"` // Arena Bo1-style opening-hand smoother candidates (0 off, 2..5)
	Opp          int      `json:"opp"`           // OppSelf, OppRandom or OppHBot
	MaxDecisions int      `json:"max_decisions"` // per game, both seats, including the opponent's
	Pairs        [][2]int `json:"pairs"`         // random deals draw from these deck pairs (empty: any two decks)
	Deals        []Deal   `json:"deals"`         // fixed deals, played once each, in order; random deals when empty
	Workers      int      `json:"workers"`
	CardsDir     string   `json:"cards_dir"` // the card corpus (GORGE_CARDS), for callers whose environment Go cannot read
	// Inputs (exp 193) is the input layout the networks read. 0 or 1: the layout every network up to a7 was trained on,
	// unchanged. 2 (InputsV2): "I started" is the real starting seat (layout 1 reads seat 0 for every game: the engine
	// holds the active player at 0 through the mulligans, when the slot records its starter), summary float 16 says
	// the spell being cast is kicked, and a menu of more than Options options keeps its final Pass/Done. A network
	// records the layout it was trained on (cfg "inputs"); New and SetGoNet refuse a Go network of another layout,
	// and organic/model.py load() a checkpoint of another layout. Inputs is model 0's seat, OppInputs model 1's (so a
	// layout-2 network can play a layout-1 one).
	Inputs    int `json:"inputs"`
	OppInputs int `json:"opp_inputs"`
	// OppNetwork's seat (netopp.go): the .dzgw path, search simulations (0: raw policy), PUCT constant, argmax policy
	OppNet    string  `json:"opp_net"`
	OppSims   int     `json:"opp_sims"`
	OppCPUCT  float64 `json:"opp_cpuct"`
	OppGreedy bool    `json:"opp_greedy"`
	// closed list for the network's search (dplay -belief): this many train decks of the pool.tsv (0: open list)
	OppBelief     int    `json:"opp_belief"`
	OppBeliefPool string `json:"opp_belief_pool"`
	// OppBeliefPools (exp 248, belief248.go): per-set closed lists. Each pool's train decks are loaded (at most
	// OppBelief each, playable in the set), and a matchup deals its imagined opponents from the pool whose decks' cards
	// cover the most of the matchup's two decks' cards (ties: the earlier pool), so an MH3 game's searches deal MH3
	// lists and an FDN game's FDN lists. Replaces OppBeliefPool when set.
	OppBeliefPools []string `json:"opp_belief_pools"`
	OppBeliefSeed  uint64   `json:"opp_belief_seed"`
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
	// PlayoutAsync (exp 135): a slot whose model seat is running a play-out search steps out of the lockstep the same
	// way, so one slow search doesn't hold every other slot's step (in training, every decision returns a record row,
	// so without it each step waits for the slowest search: the CPUs idle). Needs model 0's moves answered in Go
	// (GoNet), so the search never waits on the caller. Same games per slot; which deal a slot draws may differ.
	PlayoutAsync bool `json:"playout_async"`
	// PanicStopFrac / PanicStopCount (exp 245, panicstop.go): Step, Reset, SearchStep and SearchReset fail once
	// recovered engine panics (exp 227/234: a game ended as truncated) exceed PanicStopFrac of the games this process
	// has finished, counting every Env in the process, and number at least PanicStopCount. 0: 0.002 (0.2%) and 3;
	// a negative PanicStopFrac turns the stop off (panic triage runs).
	PanicStopFrac  float64 `json:"panic_stop_frac"`
	PanicStopCount int     `json:"panic_stop_count"`
	// StallSkip (exp 298, stops298.go): an imagined game the engine had to stop says nothing about the move, instead of
	// scoring 0.5.
	StallSkip bool `json:"stall_skip"`
	// MoveTrace (exp 245 parity gates, movetrace.go): file every finished game appends one JSON line to: deal, game,
	// reported seat, end code, winner, turns and every move applied (dirac.Action values, in order). Games are
	// unchanged. "": off.
	MoveTrace string `json:"move_trace"`
	// CutGames: file that every real game without a winner is added to, one JSON line with its cause and all that a
	// replay needs (cutgames.go); CutMeta goes into each line as it is. "": they are only counted (Stats.CutWhy).
	CutGames string          `json:"cut_games"`
	CutMeta  json.RawMessage `json:"cut_meta,omitempty"`
	// SlowLog (exp 297, slow297.go): file every play-out searched move of at least SlowMs ms (0: every one) appends one
	// JSON line to: the position's and the menus' sizes, how the search went and where its time went. SlowGames adds an
	// entry per imagined game. Deals are numbered as in MoveTrace. Games are unchanged; the timers cost a little. "": off.
	SlowLog   string  `json:"slow_log"`
	SlowMs    float64 `json:"slow_ms"`
	SlowGames bool    `json:"slow_games"`
	// SettleShare / SettleMs (exp 173, search.go settle): with slots thinking outside the lockstep, a search step returns
	// only once this share of live slots have rows for the caller, or SettleMs (default 50) has passed. 0: off.
	SettleShare float64 `json:"settle_share"`
	SettleMs    int     `json:"settle_ms"`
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
	PlayoutAllRows     bool    `json:"playout_all_rows"` // keep every row for a seat answered in Go (playout.go newPlayout)
	PlayoutTurns       int     `json:"playout_turns"`
	PlayoutDepth       int     `json:"playout_depth"`
	PlayoutTau         float64 `json:"playout_tau"`
	PlayoutCap         int     `json:"playout_cap"`
	PlayoutClairvoyant bool    `json:"playout_clairvoyant"`
	// PlayoutClairvoyantModels (exp 194): per model id, only that seat's searches (play-out and look-ahead worlds) deal
	// the opponent's real hidden cards: the one-seat perfect-information ceiling. A diagnostic, never a bot (the arena
	// refuses both keys). The other seat keeps the closed list, so OppBelief must stay on.
	PlayoutClairvoyantModels []bool `json:"playout_clairvoyant_models"`
	// OwnDeckOff (exp 099 ablations): leave the deck input empty on every row (deck.go); the default fills it.
	OwnDeckOff bool `json:"own_deck_off"`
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
	PlayoutHalving    bool `json:"playout_halving"`
	OppPlayoutHalving bool `json:"opp_playout_halving"`
	// LookTau / LookK (exp 202, look202.go): per model id, that seat's raw (unsearched) moves sample from
	// logits + V(o) / LookTau, V(o) the model's Go network's value one decision after option o, averaged over LookK
	// re-dealt worlds (default 4); 0: off. Mulligans and bottoming stay raw. Needs search mode, the model's GoNet and the
	// closed list (OppBelief).
	LookTau []float64 `json:"look_tau"`
	LookK   int       `json:"look_k"`
	// PlayoutLookTau / PlayoutLookK (exp 202): per model id, that seat's play-out search plays its imagined games (both
	// seats) with the look-ahead player at this temperature on PlayoutLookK re-dealt worlds per option (default 1).
	PlayoutLookTau []float64 `json:"playout_look_tau"`
	PlayoutLookK   int       `json:"playout_look_k"`
	// exp 209 (look209.go): LookRule (kind -> policy top-probability threshold below which the seat looks; "*" any
	// other kind), PlayoutLookRule (the rule also inside imagined games), LookGreedy (look seats play the best shifted
	// move), LookLog + LookForkP (model 0's looked raw decisions, a share forked against a coupled policy move).
	LookRule        map[string]float64 `json:"look_rule"`
	PlayoutLookRule bool               `json:"playout_look_rule"`
	// PlayoutLookUnsure (exp 309, look309.go): per model id, a rule in LookRule's form for that model's imagined games
	// alone: only choices whose top move is below the threshold get the look. Empty: look everywhere.
	PlayoutLookUnsure []map[string]float64 `json:"playout_look_unsure"`
	LookGreedy        bool                 `json:"look_greedy"`
	// PlayoutLookGreedy (exp 238): per model id, that seat's imagined look-ahead games (PlayoutLookTau) play the best
	// shifted move instead of sampling it (209: greedy +1.1 points over sampling in raw play). Ties go to the first.
	PlayoutLookGreedy []bool `json:"playout_look_greedy"`
	// exp 247 (look247.go): LookExt (per model id) extends that model's looks (raw and imagined): combat completion at
	// attacker/blocker decisions (greedy play until combat damage resolved and the stack is empty, at most
	// LookExtCombatCap decisions, default 12), stack completion when an option leaves an item on the stack (at most
	// LookExtStackCap, default 6), else the opponent's top LookExtReply replies (default 2; negative off).
	// LookExtRule (as LookRule) picks the decisions that get it; the rest keep the plain one-step look.
	LookExt          []bool             `json:"look_ext"`
	LookExtRule      map[string]float64 `json:"look_ext_rule"`
	LookExtReply     int                `json:"look_ext_reply"`
	LookExtCombatCap int                `json:"look_ext_combat_cap"`
	LookExtStackCap  int                `json:"look_ext_stack_cap"`
	// PlayoutCacheProbe / PlayoutCacheMB (exp 142, cache142.go): count repeated network inputs inside play-outs per
	// searched move; a per-worker cache of exact-input answers, cleared each searched move, bounded in MiB (0: off).
	PlayoutCacheProbe bool `json:"playout_cache_probe"`
	PlayoutCacheMB    int  `json:"playout_cache_mb"`
	// PlayoutBatch (exp 252, batch252.go): each play-out worker sends all its rows waiting on the seat's own Go network
	// in one batched call (C batch forward when the C forward is on) instead of one call per row.
	PlayoutBatch bool `json:"playout_batch"`
	// LookCacheMB (exp 251, lookcache251.go): per look scratch, an exact-input cache of the look-ahead player's
	// network values, bounded in MiB (0: off); cleared each searched move (imagined games) or raw look decision.
	LookCacheMB int `json:"look_cache_mb"`
	// CacheKey128 (exp 310, cache310.go): both caches above keep a 128-bit hash of each input instead of the input, so
	// the same MiB hold about a hundred times the positions, and a search's workers share them.
	CacheKey128 bool `json:"cache_key128"`
	// LookBatch (exp 252, lookbatch252.go): the look-ahead player scores all of a decision's (world, option) copies
	// with one batched network call instead of one call each.
	LookBatch bool `json:"look_batch"`
	// PlayoutFairShare (exp 279, playout.go fill): d > 0 caps each play-out worker's concurrent play-outs at
	// ceil(round jobs / (d x workers)); 0 (default) fills every idle row. Games unchanged, except that Accelerate's last
	// bits depend on a batch's size (batch252.go).
	PlayoutFairShare int     `json:"playout_fair_share"`
	LookLog          string  `json:"look_log"`
	LookForkP        float64 `json:"look_fork_p"`
	// Exp 268 (fork268.go), the coupled-fork screen: ForkLog turns a search-mode match into source games played by
	// model 1 on both seats; at a share ForkP (default 0.25) of eligible decisions (ForkKinds, empty: all) model 0's
	// move on the same worlds (ForkFreshCand: fresh ones) and a fresh-world repeat of model 1 (unless ForkNoControl)
	// are chosen too, and where they differ each move is finished ForkReps times (default 2) by model 1's network,
	// raw or (ForkFinishLookTau > 0) as 209's look-ahead player with ForkFinishLookK worlds and ForkFinishLookRule.
	ForkLog            string             `json:"fork_log"`
	ForkP              float64            `json:"fork_p"`
	ForkKinds          []string           `json:"fork_kinds"`
	ForkReps           int                `json:"fork_reps"`
	ForkFreshCand      bool               `json:"fork_fresh_cand"`
	ForkNoControl      bool               `json:"fork_no_control"`
	ForkFinishLookTau  float64            `json:"fork_finish_look_tau"`
	ForkFinishLookK    int                `json:"fork_finish_look_k"`
	ForkFinishLookRule map[string]float64 `json:"fork_finish_look_rule"`
	// CanonCombat (exp 267, canon267.go): per model id, that model declares attackers in ascending object order and
	// blocks in ascending (blocker, attacker) order: its option list inside a declaration offers only picks above the
	// largest served so far (Done always). Off: bit-identical.
	CanonCombat []bool `json:"canon_combat"`
	// Exp 277 probe B (hist277.go): HistLog appends, at a keyed share HistP (default 0.2) of decisions in turns
	// HistTurns [lo, hi] (default 4-12), public snapshot + opponent history features, the closed-list dealer prior and
	// training-only labels (does the opponent hold an instant-speed card, a castable one). Needs OppBelief for the
	// prior (else -1). Play is unchanged.
	HistLog   string  `json:"hist_log"`
	HistP     float64 `json:"hist_p"`
	HistTurns []int   `json:"hist_turns"`
	// Exp 269 (quiet269.go), per model id: PoQuiet (play-outs stop only at quiet positions, at most PoQuietExtra
	// decisions past the cap, default 12) and PoStage2 (close or unsure decisions: the top PoStage2Top (3) searched
	// again on PoStage2K (64) fresh worlds at PoStage2Turns (3)-turn quiet play-outs; triggers PoStage2SE (1.5)
	// standard errors, PoStage2PTop (0.75) top probability on combat/target/turn <= 4). Off: bit-identical.
	PoQuiet       []bool  `json:"po_quiet"`
	PoQuietExtra  int     `json:"po_quiet_extra"`
	PoStage2      []bool  `json:"po_stage2"`
	PoStage2SE    float64 `json:"po_stage2_se"`
	PoStage2PTop  float64 `json:"po_stage2_ptop"`
	PoStage2Top   int     `json:"po_stage2_top"`
	PoStage2K     int     `json:"po_stage2_k"`
	PoStage2Turns int     `json:"po_stage2_turns"`
	// PlayoutGumbel (exp 173, Gumbel AlphaZero's root, Danihelka et al. 2022): model 0's play-out seat draws its
	// PlayoutCap candidates by Gumbel-top-k on the logits (noise seeded from the decision's world seed) instead of the
	// top by logit, ranks them in halving and at the end by g + logit + sigma(Q), sigma(Q) = (GumbelCVisit + the most
	// play-outs any candidate got) x GumbelCScale x Q with Q in [0, 1], and plays the best (PlayoutTau unused).
	// Defaults c_visit 50, c_scale 1 (the paper's). The trainer builds the completed-Q target from the recorded rows.
	PlayoutGumbel bool    `json:"playout_gumbel"`
	GumbelCVisit  float64 `json:"gumbel_c_visit"`
	GumbelCScale  float64 `json:"gumbel_c_scale"`
	PlayoutFrac   float64 `json:"playout_frac"`
	// PlayoutMaxP / PlayoutFracHi (exp 135, targeted search in training): when PlayoutMaxP > 0, a play-out seat
	// searches a decision with probability PlayoutFrac if its policy's top option has probability below PlayoutMaxP
	// (an uncertain move) and PlayoutFracHi otherwise (a confident one; 0: never). The top probability comes from the
	// seat's own root evaluation (its redacted view, cached for the move that follows). PlayoutMaxP 0: PlayoutFrac
	// alone, exactly as before.
	PlayoutMaxP      float64 `json:"playout_max_p"`
	PlayoutFracHi    float64 `json:"playout_frac_hi"`
	PlayoutTargetTau float64 `json:"playout_target_tau"`
	SplitSeats       bool    `json:"split_seats"`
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
	// PlayoutRollout (exp 128): per model id, an .orgw export that picks the moves inside that model's play-outs, for
	// both sides (a cheaper network playing the imagined games). The seat's own model still gives the candidates and
	// their priors, and judges the stop points unless PlayoutJudge says otherwise. Needs the seat's model in Go
	// (GoNet). Empty or missing: the seat's own model plays, as before.
	PlayoutRollout []string `json:"playout_rollout"`
	// ExploreMull (exp 080, training only): model 0's sampled mulligan decisions (keep / mulligan) are drawn from
	// (1 - ExploreMull) x policy + ExploreMull x uniform, so a decision whose odds have gone to ~100% keeps being
	// tried. The record row still carries the policy's own log-probability of the move taken. 0: off.
	ExploreMull float64 `json:"explore_mull"`
	// OppPlayoutTurns / OppPlayoutDepth (exp 079): model 1's play-out seat stops its imagined games at its own horizon
	// (0: model 1 uses PlayoutTurns / PlayoutDepth, as before), so two horizons can play each other.
	OppPlayoutTurns int `json:"opp_playout_turns"`
	OppPlayoutDepth int `json:"opp_playout_depth"`
	// PlayoutTemp / OppPlayoutTemp (exp 123): model 0's / model 1's play-out seat samples every imagined move (both
	// sides of its play-outs) from softmax(logits / T) instead of softmax(logits). 0 or 1: as before, bit-identical.
	// The root's candidates, priors and choice are unchanged.
	PlayoutTemp    float64 `json:"playout_temp"`
	OppPlayoutTemp float64 `json:"opp_playout_temp"`
	// OppPlayoutTau (exp 158): model 1's play-out seat chooses with its own prior weight (0: PlayoutTau, as before), so
	// two settings can play each other. PlayoutPriorFloor / OppPlayoutPriorFloor (exp 158): model 0's / model 1's
	// root choice treats every candidate's prior probability as at least this (over all the decision's options), so a
	// move the model rates near-impossible can still win on its play-outs; 0: off, bit-identical. Play-outs are unchanged.
	OppPlayoutTau        float64 `json:"opp_playout_tau"`
	PlayoutPriorFloor    float64 `json:"playout_prior_floor"`
	OppPlayoutPriorFloor float64 `json:"opp_playout_prior_floor"`
	// PlayoutDump (exp 126, a diagnostic): file that every play-out search decision appends one JSON line to (model,
	// deal, decision kind, candidates' log priors, the model's top, the chosen candidate, K, and every play-out's score
	// in job order: candidate jb % C, world jb / C; -1 for a play-out that did not run). Games are unchanged. "": off.
	PlayoutDump string `json:"playout_dump"`
	// PlayoutStopZ / OppPlayoutStopZ (exp 126 stage 2): model 0's / model 1's play-out seat plays its worlds in rounds
	// of PlayoutStopStep (default 8) and stops once the leader by log p + Q/tau beats every rival by more than StopZ
	// standard errors of their paired (same-world) score difference, in choice-score units; at most Playout worlds,
	// at least one round. Equal allocation only (not with halving). 0: off, bit-identical to before.
	PlayoutStopZ    float64 `json:"playout_stop_z"`
	OppPlayoutStopZ float64 `json:"opp_playout_stop_z"`
	PlayoutStopStep int     `json:"playout_stop_step"`
	// PlayoutStopSteps (exp 319), per model id: that model's worlds per round, in place of PlayoutStopStep. A round of 4
	// lets the many searches that are clear at once stop after 4 worlds instead of 8. Empty or 0: PlayoutStopStep.
	// PlayoutStopEarlyZ, per model id: the standard errors needed to stop before 8 worlds, where a few games that happen
	// to agree look certain; a drop before 8 worlds needs them too. A gap that was the same in every world still counts as
	// certain, as in the stop rule itself. Empty, 0 or less than the model's stop z: its stop z.
	PlayoutStopSteps  []int     `json:"playout_stop_steps"`
	PlayoutStopEarlyZ []float64 `json:"playout_stop_early_z"`
	// PlayoutStopEq / OppPlayoutStopEq (exp 126, the eval and data default since 2026-12-13): with
	// the stop rule on, a rival also counts as settled when its paired Q gap to the leader is confidently within
	// ±StopEq in win chance (|mean| + StopZ standard errors < StopEq): the moves are about equal, so the leader by
	// log p + Q/tau (mostly the model's preference) stands. 0: off.
	PlayoutStopEq    float64 `json:"playout_stop_eq"`
	OppPlayoutStopEq float64 `json:"opp_playout_stop_eq"`
	// PlayoutDropZ, PlayoutDropFrom, PlayoutMaxAsks (exp 310, droprule310.go), each per model id, need that model's stop
	// rule. DropZ z > 0: from DropFrom worlds on (0: 16), a candidate the leader beats by z standard errors gets no
	// more worlds and can't be chosen. MaxAsks n > 0: no new round once the search has asked the network n times
	// (cached answers count, so the stopping point doesn't depend on the machine). Empty or 0: off.
	PlayoutDropZ    []float64 `json:"playout_drop_z"`
	PlayoutDropFrom []int     `json:"playout_drop_from"`
	PlayoutMaxAsks  []int64   `json:"playout_max_asks"`
	// UnbiasedDeal / OppUnbiasedDeal (exp 134): model 0's / model 1's search deals the opponent's hidden cards with
	// search.Options.UnbiasedDeal (a uniform subset when the drawn list leaves more candidates than hidden slots,
	// instead of the lowest card IDs). False: the original dealer, bit-identical.
	UnbiasedDeal    bool `json:"unbiased_deal"`
	OppUnbiasedDeal bool `json:"opp_unbiased_deal"`
	// LookDealSame (exp 328), per model id: the one-step look's own dealer takes its model's UnbiasedDeal and SeenWorlds
	// too. Without it the look (raw and inside imagined games) deals with both off whatever the model's settings say.
	// Empty or false: as before, bit-identical. No effect for a model with both settings off.
	LookDealSame []bool `json:"look_deal_same"`
	// AllOptions / OppAllOptions (exp 249): model 0's / model 1's seat is also offered the plays its untapped sources
	// pay (dirac.PlayAllConfig) that the play surface leaves out because gorge's planner never prices them:
	// Phlage's escape, Six's retrace, Fishing Pole's granted ability. Self-play sets both. The other seat's options,
	// and every game with both off, are unchanged.
	AllOptions    bool `json:"all_options"`
	OppAllOptions bool `json:"opp_all_options"`
	// KeepHand (exp 328), per model id: that model's seat pays for its plays so that as many cards of its hand as possible
	// can still be cast (dirac.Config.KeepHand), in its searches' imagined games too. Self-play sets both.
	KeepHand []bool `json:"keep_hand"`
	// Solver, per model id: one payment solver decides what that model's seat is offered and how it is paid
	// (dirac.Config.Solver). It needs the seat's all_options.
	Solver []bool `json:"solver"`
	// SacMana, per model id: that model's seat may sacrifice an Eldrazi Spawn on its own whenever it has priority
	// (dirac.Config.SacMana), in its searches' imagined games too. It needs the seat's all_options.
	SacMana []bool `json:"sac_mana"`
	// SacTreasure is the same for a Treasure (dirac.Config.SacTreasure).
	SacTreasure []bool `json:"sac_treasure"`
	// OldFees pays ward and "unless you pay" costs by tapping sources in battlefield order, as for every bot up to c1, whether
	// that pays the cost or not. Off, they are paid from a whole plan (dirac.Config.PlanFees). For both seats and every imagined game.
	OldFees bool `json:"old_fees"`
	// SeenWorlds / OppSeenWorlds (exp 193): model 0's / model 1's search worlds keep the cards its seat has seen in
	// place (search.Options.KeepSeen) instead of re-dealing them. Off by default since exp 245, so the crowned bots
	// play bit-identically on the merged build; 193's branch had it on (its OldWorlds switch turned it off).
	// OldWorlds / OppOldWorlds are kept for old callers: they force the old dealer whatever SeenWorlds says.
	SeenWorlds    bool `json:"seen_worlds"`
	OppSeenWorlds bool `json:"opp_seen_worlds"`
	OldWorlds     bool `json:"old_worlds"`
	OppOldWorlds  bool `json:"opp_old_worlds"`
	// Shadow (exp 086, a diagnostic): second opinions. After model 0's play-out seat chooses a move, each entry (at
	// most MaxShadow) searches the same position again with its own settings, and Stats counts by decision category
	// how often it would have played another move (ShDiff of ShDec) and, by its own Q, how much better its move looked
	// than the one played (ShRegret / ShRegretN). The games are exactly those without Shadow. Needs model 0 in Go.
	Shadow []ShadowCfg `json:"shadow"`
	// Opening hands (exp 090 / 117, opening.go; search mode): OpenLog records each fixed deal's learner-seat opening;
	// OpenNet, per model id, a learned opening model's file (""/missing: none) that may redraw that model's first
	// hand; BottomNet, per model id, a learned bottoming model's file for the first mulligan's ChBottom; DealRng
	// restarts a fixed deal's slot random stream from its seed (same play whichever slot takes it).
	OpenLog   bool     `json:"open_log"`
	OpenNet   []string `json:"open_net"`
	BottomNet []string `json:"bottom_net"`
	DealRng   bool     `json:"deal_rng"`
	// OpenPossible (exp 144): K > 0 appends the possible-hands block (opening.go PossNF) to every logged and predicted
	// OpenFeatures, from K other seven-card hands dealt from the seat's own deck. 0: only for an opening model fitted
	// with the block (PossK hands).
	OpenPossible int `json:"open_possible"`
	// Exp 200 (opening200.go): OpenVecs logs the network's vectors at the learner's opening (and per bottoming
	// candidate on BottomChoice 1 deals); OpenTurns logs its value at its own turns 2-4; OpenRule / BottomRule, per
	// model id, a rule file ("" none) for the first keep-or-redraw / first bottoming from the network's own numbers.
	OpenVecs   bool     `json:"open_vecs"`
	OpenTurns  bool     `json:"open_turns"`
	OpenRule   []string `json:"open_rule"`
	BottomRule []string `json:"bottom_rule"`
	// PlainGemm (exp 090): answer Go networks with the plain-Go matrix multiply instead of Accelerate, which is not
	// reproducible when many game goroutines call it at once (gonet_gemm_plain.go). Process-wide and sticky.
	PlainGemm bool `json:"plain_gemm"`
	// CardsCompat (exp 217): a smaller pool this one extends (fdnblb extends fdn). Rows the two share take the smaller
	// pool's exported card programs, so a network trained there reads its cards exactly as it did: an op's C operand
	// (ins_f feature 2) is a table index (subtype, counter, ...) that shifts when a pool grows. "" = off.
	CardsCompat string `json:"cards_compat"`
	// PlCtr (exp 227): the summary floats carry both players' energy, poison and experience counters (floats 16-21,
	// zero otherwise). A net trained without it reads those floats as always zero; organic/convert_227.py zeroes
	// their weights before a net first sees them.
	PlCtr bool `json:"plctr"`
	// CoreMLSock (exp 159): a Unix socket of organic/coreml_serve.py; play-out rows of a model with a name in
	// CoreMLModels (by model id; "" keeps the Go network) go to it while this process has fewer than CoreMLInflight
	// rows waiting on it (0: 384), the rest to the Go network (coreml.go). Needs GoNet for those models.
	CoreMLSock     string   `json:"coreml_sock"`
	CoreMLModels   []string `json:"coreml_models"`
	CoreMLInflight int      `json:"coreml_inflight"`
}

// ShadowCfg is one second opinion (Config.Shadow). Zero values take the main search's setting.
type ShadowCfg struct {
	Playout int     `json:"playout"` // play-outs per candidate
	Turns   int     `json:"turns"`   // horizon in turns
	Depth   int     `json:"depth"`   // play-out model-decision cap
	Tau     float64 `json:"tau"`     // prior-anchor weight (0: main search's PlayoutTau)
	Temp    float64 `json:"temp"`    // exp 123: play-out sampling temperature (0: main search's)
	Nested  int     `json:"nested"`  // exp 103: 1=nested 2x4 search at first <80% follow-up, 2=favourite-only control
	// Player: an .orgw whose policy ranks the candidates and plays both sides of the play-outs ("": model 0's network);
	// Judge: an .orgw whose value head scores the stop points ("": the player's). Model 0's PlayoutJudge is not used.
	Player string   `json:"player"`
	Judge  string   `json:"judge"`
	OppMix []string `json:"opp_mix"` // exp 107: per-world simulated opponent .orgw paths ("" = model 0)
	// Salt: 0 deals the same worlds and random streams as the main search (differences come from the settings
	// alone); another value deals other worlds (with the main settings: the search's own noise floor).
	Salt uint64 `json:"salt"`
	// OldWorlds (exp 193): this opinion deals worlds the old way, re-dealing cards the seat has seen (search
	// Options.KeepSeen off): with Salt 0 and the main seat on SeenWorlds, its disagreement share is how often
	// seen-card worlds change the move.
	OldWorlds bool `json:"old_worlds"`
}

// MaxShadow caps Config.Shadow (Stats keeps fixed arrays).
const MaxShadow = 8

type shadowNets struct {
	p, j *GoNet
	opp  []*GoNet
}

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
	// exp 099 (deck.go): the deciding seat's own deck list, DeckK entries per row: pool card + 1 (0 empty) and copies.
	// Not part of org_bind: Bind allocates them when nil, BindDeck replaces them with the caller's.
	DeckI []int32
	DeckN []float32
}

type matchup struct {
	tbl       *kop.Table
	ids       [][]kop.CardID
	poolOf    []int32 // matchup CardID -> pool CardID
	facts     *hbot.Facts
	nt        *netTable
	belief    *search.Belief // the closed list over Config.OppBelief decks (nil: open list)
	histPrior *histPrior     // exp 277: instant-speed shares of the closed-list decks (Config.HistLog only)
	deck      [2][]deckEntry // exp 099: each seat's registered list as pool entries (deck.go)
	refs      int
}

type slot struct {
	seed    uint64         // exp 227: the game's deal seed (replay record)
	hist    []dirac.Action // exp 227: every move applied in this game, in order (replay record)
	hist277 *histSlot      // exp 277 probe B: public event rings (Config.HistLog)
	plc     [2][3]int32    // exp 227: energy, poison, experience of [me, opp], set by encodeAt for the next encodeProjection
	clair   bool           // exp 194: an imagined world dealt with the real hidden cards (worldOppDeck: no sampled list)
	s       dirac.State
	d       dirac.Decision
	p       dirac.Projection
	m       *matchup
	key     [2]int
	game    int64
	deal    int
	learner int          // the seat the model plays (-1: both)
	seatRep int          // the seat reported as the model's in game ends (a fixed deal's Learner)
	possSt  *dirac.State // scratch position for the possible-hands block (opening.go possible)
	ruleSt  *dirac.State // exp 200: scratch position for afterstates (opening200.go)
	handSt  *dirac.State // exp 200: scratch position for Deal.HandSeed (opening200.go fixHand)
	vecSc   *GoScratch   // exp 200: network scratch for posVectors
	steps   int
	starter uint8
	startPl uint8 // exp 193: the seat that really started (starter is layout 1's "I started" seat: always 0 in games)
	reader  uint8 // the caller model that reads every row encoded through this slot, plus one (0: each seat's own model)
	active  bool
	rng     uint64
	bot     *hbot.Bot
	net     *netSeat
	// search mode
	e            *Env
	resume       chan struct{}
	done         bool
	sst          Stats
	mseat        [2]*modelSeat
	fork         *forkSlot // exp 268: the fork screen's per-game counters and finish scratch
	canon        bool      // exp 267: encodeAt offers combat picks in one order (Config.CanonCombat of the model asking)
	canonIdx     []int     // exp 267: scratch, the allowed option indices
	canonOn      bool      // exp 267: encodeAt computed canonIdx for the projection being encoded
	gameSeed     uint64
	optMap       []int
	tokOf        [dirac.MaxObj]int16
	tokObj       []int32     // token -> Obj (-1 players and stack abilities), for the hidden-information test
	busy         atomic.Bool // OppAsync: the network opponent is thinking outside the lockstep
	rp           []*rpSub    // RootPar: the slot's extra rows (rootpar.go)
	open         int         // the deal's Open (opening.go)
	bottomChoice int         // the deal's BottomChoice (opening.go)
	redrawSeed   uint64      // the deal's RedrawSeed (exp 200), cleared once applied
	orec         *OpenRec    // the learner seat's logged opening this game (Config.OpenLog)
	// exp 099 (deck.go): world marks a slot whose states are always search worlds (play-out rows), with worldRoot the
	// searching seat; rowDeck the list the row being encoded gets.
	world     bool
	worldRoot int8
	rowDeck   []deckEntry
	deckScr   []deckEntry
	// exp 331 (rounds331.go): the slot's row, and in StepRounds the call's rounds, those left to play and what it recorded
	row, rounds, left int
	log               slotLog
}

// Stats are running counters.
type Stats struct {
	// exp 142 (cache142.go), play-out network calls of the searching seat's own Go network: calls, repeats within a
	// worker's move (probe), answers from the cache, by kind (policy ask, value ask); repeats across the search's
	// workers (probe, per move), searched moves probed, forwards run, hash/compare/forward ns, hash collisions with
	// unequal inputs, entries stored, inserts refused for size, largest cache in bytes
	Pc142Calls, Pc142RepW, Pc142Hits                                                            [2]int64
	Pc142RepM, Pc142Moves, Pc142Fwd, Pc142HashNs, Pc142CmpNs, Pc142FwdNs, Pc142Collide          int64
	Lc251Calls, Lc251Hits, Lc251Fwd, Lc251FwdNs, Lc251Collide, Lc251Full, Lc251Bytes            int64 // exp 251: look cache: calls, hits, forwards, forward ns, collisions, refused inserts, largest cache
	Lb252Calls, Lb252Rows                                                                       int64 // exp 252: batched look calls, positions they scored
	B252Calls, B252Rows                                                                         int64 // exp 252: batched network calls in play-outs, and the rows they answered
	Pc142Stored, Pc142Full, Pc142Bytes                                                          int64
	Games, Decisions, OppDecisions, Natural, Draws, Truncated, OptTrunc, TokTrunc, OppFallbacks int64
	DeckTrunc                                                                                   int64 // exp 099: rows whose deck list had more than DeckK distinct cards
	// search mode: network evaluations asked, answered from the cache, searches run, search fallbacks to the raw policy
	Evals, CacheHits, Searches, Searched, Sims, Fallbacks int64
	SearchLowP, SearchHiP                                 int64  // exp 135: targeted searches of uncertain / confident moves
	BadDeals                                              int64  // matchups that failed to build (skipped)
	BadWhy                                                string // BadDeals by the engine's reason (exp 355), a JSON object of the first maxBadWhy of them; a string keeps Stats comparable
	CutWhy                                                string // games without a winner by cause and reason, refused deals included: a JSON object (cutgames.go)
	Panics                                                int64  // exp 227: games the engine panicked in (ended as truncated, logged once per message)
	RuleStops, CapStops, PoStalls, LookStalls             int64  // exp 298: draws that were stops (unmodelled interaction, engine limit); play-outs and looks that stopped
	OpenDec, OpenMull, BottomDec                          int64  // first hands an OpenNet judged, redrew (090), and ChBottom judged by BottomNet (117)
	Records                                               int64  // record rows with a policy target (Config.Record)
	GoEvals                                               int64  // network evaluations answered in Go (Config.GoNet)
	CmlEvals                                              int64  // play-out evaluations answered by the Core ML server (exp 159)
	// play-out search (playout.go): decisions, play-outs, model policy asks inside them, stop reasons, candidates,
	// decisions over PlayoutCap, moves not legal in a dealt world, decisions and overrules of the model's top choice
	// by category (land, combat, cast, other), summed max-min Q over candidates, nanoseconds inside pick
	PoDecisions, PoPlayouts, PoEvals, PoStopTurn, PoStopDepth, PoStopEnd, PoCands, PoCapped, PoMiss int64
	PoByKind, PoOverByKind                                                                          [4]int64
	PoQSpread                                                                                       float64
	PoNanos                                                                                         int64
	PoSHDecisions                                                                                   int64 // decisions searched by halving (066)
	PoNestedTrig                                                                                    int64 // follow-up decisions with top prob < 80% (103)
	PoChosenN                                                                                       int64 // play-outs on the move played, summed
	PoStopDecisions, PoStopWorlds, PoStopFull                                                       int64 // exp 126: early-stop decisions, worlds played, worlds allowed
	PoDealOverflow                                                                                  int64 // exp 134: world deals whose closed-list residual overflowed the hidden slots
	PoSeenKept, PoSeenOverwrite                                                                     int64 // exp 193: seen hidden cards worlds kept in place; of them, by overwriting a card the deal lacked
	// exp 202 look-ahead player: decisions it chose (raw and imagined), network evaluations it ran, option-world pairs
	// where the option was not legal in the dealt world, pairs whose game ended before the next decision, nanoseconds
	// inside raw looks
	LookDec, LookEvals, LookMiss, LookEnds, LookNanos int64
	// exp 214 Mac timing: searched moves by wall time inside pick, 50 ms bins (bin 199 = 9.95 s or more)
	PoMsHist            [200]int64
	PoSeatNanos         [2]int64 // exp 305: PoNanos and PoDecisions by model id, so two bots are timed in the same games
	PoSeatDecisions     [2]int64
	PoSeatMsHist        [2][200]int64 // exp 297: PoMsHist by model id, and each model's slowest searched move
	PoSeatMaxNanos      [2]int64
	LookSkip, LookForks int64 // exp 209: decisions the look rule skipped; logged forks finished
	// exp 268 fork screen: sampled decisions, candidate moves that differ from the source's, control moves that differ,
	// finishes played, nanoseconds in the extra picks and finishes
	ForkDec, ForkDiff, ForkCtrlDiff, ForkFins, ForkNanos int64
	HistRows                                             int64 // exp 277: history rows logged
	// exp 269: play-outs that played past their stop point to a quiet position; second stages by trigger (close
	// finalists, unsure policy), the ones that changed the move, their nanoseconds
	PoQuietExt           int64
	Po2Dec               [2]int64
	Po2Changed, Po2Nanos int64
	// exp 247 (look247.go): extended (world, option) copies by kind (combat completion, stack completion, reply looked
	// through), greedy moves played in completions, completions stopped by their cap
	Ext247Combat, Ext247Stack, Ext247Reply, Ext247Greedy, Ext247Capped int64
	Ext247Hits                                                         int64 // exp 297: of its policy asks (moves and replies), those the look cache answered
	// second opinions (Config.Shadow, exp 086), by entry: decisions and disagreements by category, Q(own pick) -
	// Q(main's move) summed over ShRegretN decisions where main's move was among its candidates, play-outs, searches
	// with no scored candidate, nanoseconds
	ShDec, ShDiff                          [MaxShadow][4]int64
	ShRegret                               [MaxShadow]float64
	ShRegretN, ShPlayouts, ShFail, ShNanos [MaxShadow]int64
}

// Env is a batch of dirac games.
type Env struct {
	help        *Helper // the web app's second engine (helper.go; nil: none)
	cfg         Config
	set         cardset.Set
	pool        *kop.Table
	poolName    map[string]int32
	Cards       *CardTables
	CardsX      *CardTablesX // exp 227 (cardsx.go)
	CardCodes   *CardCodes   // exp 347 (cardcodes.go)
	decks       []lab.Deck
	mu          sync.Mutex
	cache       map[[2]int]*matchup
	slots       []*slot
	b           *Buffers
	gonets      []*GoNet     // Config.GoNet, by model id (nil entries: the caller answers)
	judges      []*GoNet     // Config.PlayoutJudge, by model id (nil: the model judges its own play-outs)
	rollouts    []*GoNet     // Config.PlayoutRollout, by model id (nil: the model plays its own play-outs)
	cml         *cmlClient   // Config.CoreMLSock (exp 159)
	shadows     []shadowNets // Config.Shadow's networks (nil: model 0's / the player's)
	opennets    []*OpenNet   // Config.OpenNet, by model id
	bottomnets  []*OpenNet   // Config.BottomNet, by model id (NF=BottomNF)
	openrules   []*OpenRule  // Config.OpenRule, by model id (exp 200)
	bottomrules []*OpenRule  // Config.BottomRule, by model id (exp 200)
	openLog     []*OpenRec   // Config.OpenLog
	look209     *lookLog     // Config.LookLog (exp 209)
	fork268     *forkLog     // Config.ForkLog (exp 268)
	hist277     *forkLog     // Config.HistLog (exp 277)
	nextGame    int64
	nextDeal    int
	dcfg        dirac.Config
	ns          *netShared
	belief      [][]cardset.Entry // closed-list deck lists (OppBelief)
	beliefSets  []beliefSet       // exp 248: per-set closed lists (OppBeliefPools); belief is the first's
	sb          *SearchBuffers
	pk          *PeekBuffers // training-only targets (peek.go)
	ready       chan int     // OppAsync: slots whose opponent move is made, waiting to rejoin
	badDeals    int64        // deals whose matchup failed to build
	badWhy      map[string]int64
	cut         cutLog // cutgames.go
	gen         uint64 // model generation (SearchFlush): part of every cache key
	wg          sync.WaitGroup
	leafHook    func(i int, s *dirac.State, d *dirac.Decision) // tests: every encoded search position
	applyHook   func(i int)                                    // tests: called before a slot's move is applied (exp 227 panic recovery)
	pickHook    func(deal int, a dirac.Action, q []float64)    // tests: every play-out search choice and its candidates' Q sums
	dumpMu      sync.Mutex                                     // Config.PlayoutDump (exp 126)
	dumpF       *os.File
	stats       Stats
	games       int      // game slots (Batch without extra rows)
	rows        int      // extra rows per game slot (play-out rows or root-parallel trees; 0: none)
	rowSlot     []*slot  // row -> the slot whose encoder scratch wrote it (game slots and play-out rows)
	rowUsed     []rowUse // row -> how much of the bound arrays its last encoding filled (nil: not known, clear it all)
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
	e := &Env{cfg: cfg, set: set, pool: pool, poolName: map[string]int32{}, cache: map[[2]int]*matchup{},
		look209: &lookLog{}}
	for i := range pool.Cards {
		name := pool.CardName(kop.CardID(i))
		if _, dup := e.poolName[name]; !dup {
			e.poolName[name] = int32(i)
		}
	}
	if o := cfg.like; o != nil {
		e.Cards, e.CardsX, e.CardCodes = o.Cards, o.CardsX, o.CardCodes
	} else {
		if e.Cards, err = e.cardTables(); err != nil {
			return nil, err
		}
		if !leanMem {
			e.CardsX = BuildCardTablesX(pool)
		}
		if e.CardCodes, err = BuildCardCodes(pool); err != nil {
			return nil, err
		}
		if leanMem {
			e.dropCardTables()
		}
	}
	if cfg.PlainGemm {
		gemmPlain = true // sticky for the process: an Env without it never switches Accelerate back on under a running one
	}
	for m, path := range cfg.GoNet {
		if err = e.SetGoNet(m, path); err != nil {
			return nil, err
		}
	}
	if cfg.CoreMLSock != "" {
		for m, name := range cfg.CoreMLModels {
			if name != "" && (m >= len(cfg.GoNet) || cfg.GoNet[m] == "") {
				return nil, fmt.Errorf("organic: coreml_models %d needs go_net %d", m, m)
			}
		}
		if e.cml, err = newCMLClient(cfg.CoreMLSock, cfg.CoreMLInflight); err != nil {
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
			if err := e.checkNetInputs(gn, path, m); err != nil {
				return nil, err
			}
		}
		e.judges = append(e.judges, gn)
	}
	for m, path := range cfg.PlayoutRollout {
		var gn *GoNet
		if path != "" {
			if m >= len(cfg.GoNet) || cfg.GoNet[m] == "" {
				return nil, fmt.Errorf("organic: playout_rollout %d needs go_net %d", m, m)
			}
			if gn, err = LoadGoNet(path); err != nil {
				return nil, err
			}
			if gn.C != e.Cards.N+1 {
				return nil, fmt.Errorf("organic: playout_rollout %d (%s) has %d card rows, this pool %d", m, path, gn.C, e.Cards.N+1)
			}
			if err := e.checkNetInputs(gn, path, m); err != nil {
				return nil, err
			}
		}
		e.rollouts = append(e.rollouts, gn)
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
			if err == nil {
				err = e.checkNetInputs(gn, path, 0)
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
			for _, op := range sh.OppMix {
				if op == "" {
					nets.opp = append(nets.opp, nil)
				} else {
					gn, err := load(op)
					if err != nil {
						return nil, err
					}
					nets.opp = append(nets.opp, gn)
				}
			}
			e.shadows = append(e.shadows, nets)
		}
	}
	for _, path := range cfg.OpenNet {
		var on *OpenNet
		if path != "" {
			if on, err = LoadOpenNet(path); err != nil {
				return nil, err
			}
		}
		e.opennets = append(e.opennets, on)
	}
	for _, path := range cfg.BottomNet {
		var bn *OpenNet
		if path != "" {
			if bn, err = LoadBottomNet(path); err != nil {
				return nil, err
			}
		}
		e.bottomnets = append(e.bottomnets, bn)
	}
	for k, path := range append(append([]string(nil), cfg.OpenRule...), cfg.BottomRule...) {
		var r *OpenRule
		bottom := k >= len(cfg.OpenRule)
		if path != "" {
			if r, err = LoadOpenRule(path, bottom); err != nil {
				return nil, err
			}
			if mi := k; bottom {
				mi = k - len(cfg.OpenRule)
				if mi < len(cfg.BottomNet) && cfg.BottomNet[mi] != "" {
					return nil, fmt.Errorf("organic: model %d has both bottom_net and bottom_rule", mi)
				}
			} else if mi < len(cfg.OpenNet) && cfg.OpenNet[mi] != "" {
				return nil, fmt.Errorf("organic: model %d has both open_net and open_rule", mi)
			}
		}
		if bottom {
			e.bottomrules = append(e.bottomrules, r)
		} else {
			e.openrules = append(e.openrules, r)
		}
	}
	if (cfg.OpenLog || len(cfg.OpenNet) > 0 || len(cfg.BottomNet) > 0 || len(cfg.OpenRule) > 0 || len(cfg.BottomRule) > 0 ||
		cfg.OpenVecs || cfg.OpenTurns) && !cfg.Search {
		return nil, errors.New("organic: open_log, open_net, bottom_net and the exp 200 opening options need search mode")
	}
	if (cfg.OpenVecs || cfg.OpenTurns) && !cfg.OpenLog {
		return nil, errors.New("organic: open_vecs and open_turns need open_log")
	}
	for k, d := range cfg.Deals {
		if d.Open < OpenFree || d.Open > OpenRedraw || d.Open != OpenFree && (d.Learner < 0 || !cfg.Search || cfg.Record) {
			return nil, fmt.Errorf("organic: deal %d: open needs search mode without record, a learner seat and 0-2", k)
		}
		if d.BottomChoice < 0 || (d.BottomChoice > 0 && d.Open != OpenRedraw) {
			return nil, fmt.Errorf("organic: deal %d: bottom_choice needs open_redraw and >=0", k)
		}
		if d.RedrawSeed != 0 && d.Open != OpenRedraw {
			return nil, fmt.Errorf("organic: deal %d: redraw_seed needs open_redraw", k)
		}
		if d.HandSeed != 0 && d.Learner < 0 {
			return nil, fmt.Errorf("organic: deal %d: hand_seed needs a learner seat", k)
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
	if cfg.PlayoutAsync && (len(cfg.GoNet) == 0 || cfg.GoNet[0] == "" || cfg.Playout <= 0) {
		return nil, errors.New("organic: PlayoutAsync needs Playout > 0 and model 0 answered in Go (GoNet)")
	}
	for m, t := range cfg.LookTau {
		if t < 0 || t > 0 && (!cfg.Search || m >= len(cfg.GoNet) || cfg.GoNet[m] == "" || cfg.OppBelief <= 0) {
			return nil, errors.New("organic: look_tau needs search mode, the model's go_net and the closed list (opp_belief)")
		}
	}
	if err := checkLookRule(cfg.LookExtRule); err != nil { // exp 247
		return nil, err
	}
	if err := checkLookRule(cfg.LookRule); err != nil {
		return nil, err
	}
	if err := checkSlow(&cfg); err != nil { // exp 297
		return nil, err
	}
	if err := checkFork(&cfg); err != nil { // exp 268
		return nil, err
	}
	if cfg.HistLog != "" {
		e.hist277 = &forkLog{path: cfg.HistLog}
	}
	if cfg.ForkLog != "" {
		e.fork268 = &forkLog{path: cfg.ForkLog}
	}
	if cfg.LookForkP < 0 || cfg.LookForkP > 1 || cfg.LookLog != "" && (len(cfg.LookTau) == 0 || cfg.LookTau[0] <= 0) {
		return nil, errors.New("organic: look_log needs look_tau for model 0, look_fork_p in [0, 1]")
	}
	if err := checkLookUnsure(&cfg); err != nil { // exp 309
		return nil, err
	}
	for m, t := range cfg.PlayoutLookTau {
		po := m == 0 && cfg.Playout > 0 || m == 1 && cfg.OppPlayout > 0
		if t < 0 || t > 0 && (!po || m >= len(cfg.GoNet) || cfg.GoNet[m] == "") {
			return nil, errors.New("organic: playout_look_tau needs that model's play-out search and go_net")
		}
	}
	if err := cfg.checkStopStep319(); err != nil {
		return nil, err
	}
	if err := cfg.checkDropRule310(); err != nil {
		return nil, err
	}
	if cfg.PlayoutFrac < 0 || cfg.PlayoutMaxP < 0 || cfg.PlayoutMaxP > 1 || cfg.PlayoutFracHi < 0 || cfg.PlayoutFracHi > 1 || cfg.PlayoutTargetTau < 0 || cfg.SplitSeats && (!cfg.Search || cfg.Opp != OppSelf) {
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
	if cfg.OppBelief > 0 && len(cfg.OppBeliefPools) > 0 { // exp 248: one closed list per set
		if err = e.loadBeliefSets(cfg, set); err != nil {
			return nil, err
		}
	} else if cfg.like != nil {
		e.belief = cfg.like.belief
	} else if cfg.OppBelief > 0 {
		if e.belief, err = beliefDecks(cfg, set); err != nil {
			return nil, err
		}
	}
	for _, p := range cfg.Decks {
		d, err := lab.ReadDeck(p)
		if err != nil {
			return nil, fmt.Errorf("organic: deck %s: %w", p, err)
		}
		if leanMem {
			e.internDeck(&d)
		}
		e.decks = append(e.decks, d)
	}
	for i, pr := range cfg.Pairs {
		if pr[0] < 0 || pr[0] >= len(e.decks) || pr[1] < 0 || pr[1] >= len(e.decks) {
			return nil, fmt.Errorf("organic: pair %d out of range", i)
		}
	}
	// the play surface (exp 160): every castable spell is offered, Eaten Alive, {X} spells and Luminous Rebuke
	// included, which the autopay surface (everything before 160) never offered unless mana already floated
	e.dcfg = dirac.PlayConfig()
	e.dcfg.AutoTrample = true // trample damage is assigned by rule, as in every game trained on or measured
	if cfg.HandSmoother != 0 && (cfg.HandSmoother < 2 || cfg.HandSmoother > 5) {
		return nil, fmt.Errorf("organic: hand_smoother must be 0 or 2..5 (got %d)", cfg.HandSmoother)
	}
	e.dcfg.Mulligans = uint8(cfg.Mulligans)
	for m, on := range cfg.Solver {
		if on && (cfg.OldFees || m == 0 && !cfg.AllOptions || m == 1 && !cfg.OppAllOptions || m > 1) {
			return nil, fmt.Errorf("organic: solver %d needs that model's all_options, and no old_fees", m)
		}
	}
	for m, on := range cfg.SacMana {
		if on && (cfg.OldFees || m == 0 && !cfg.AllOptions || m == 1 && !cfg.OppAllOptions || m > 1) {
			return nil, fmt.Errorf("organic: sac_mana %d needs that model's all_options, and no old_fees", m)
		}
	}
	for m, on := range cfg.SacTreasure {
		if on && (cfg.OldFees || m == 0 && !cfg.AllOptions || m == 1 && !cfg.OppAllOptions || m > 1) {
			return nil, fmt.Errorf("organic: sac_treasure %d needs that model's all_options, and no old_fees", m)
		}
	}
	e.dcfg.PlanFees = !cfg.OldFees
	e.dcfg.HandSmoother = uint8(cfg.HandSmoother)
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
		if leanMem {
			sl.s.UseForkPool(new(dirac.ForkPool)) // grows to the depth the game needs
		} else {
			sl.s.UseForkPool(dirac.NewForkPool())
		}
		e.slots[i] = sl
		e.rowSlot[i] = sl
	}
	return e, nil
}

// Config returns the effective configuration.
func (e *Env) Config() Config { return e.cfg }

// maxBadWhy bounds Stats.BadWhy: a reason can name cards.
const maxBadWhy = 64

// Stats returns the running counters.
func (e *Env) Stats() Stats {
	st := e.stats
	if e.cfg.Search {
		st = e.searchStats()
	}
	e.mu.Lock()
	st.BadDeals = e.badDeals
	if len(e.badWhy) > 0 {
		b, _ := json.Marshal(e.badWhy)
		st.BadWhy = string(b)
	}
	e.mu.Unlock()
	st.CutWhy = e.cutWhy()
	return st
}

// Bind sets the arrays observations are written into. From then on only this Env may write to them: an encoding clears
// just what the row's last one filled.
func (e *Env) Bind(b *Buffers) error {
	B, T, O := e.cfg.Batch, e.cfg.Tokens, e.cfg.Options
	if len(b.TokF) != B*T*TokNF || len(b.TokI) != B*T*TokNI || len(b.NTok) != B || len(b.GloF) != B*GloNF ||
		len(b.GloI) != B*GloNI || len(b.OptI) != B*O*OptNI || len(b.OptF) != B*O*OptNF || len(b.NOpt) != B ||
		len(b.Seat) != B || len(b.Game) != B || len(b.Active) != B || len(b.EndGame) != B || len(b.EndCode) != B ||
		len(b.EndWinner) != B || len(b.EndSeat) != B || len(b.EndDeal) != B || len(b.EndTurns) != B || len(b.Deal) != B {
		return errors.New("organic: buffer sizes do not match the config")
	}
	if b.DeckI == nil || b.DeckN == nil {
		b.DeckI, b.DeckN = make([]int32, B*DeckK), make([]float32, B*DeckK)
	} else if len(b.DeckI) != B*DeckK || len(b.DeckN) != B*DeckK {
		return errors.New("organic: deck buffer sizes do not match the config")
	}
	e.b = b
	e.rowUsed = make([]rowUse, B)
	for i := range e.rowUsed {
		e.rowUsed[i] = rowUse{T, O} // the caller's arrays may hold anything
	}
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
		lists := append([][]cardset.Entry{e.decks[key[0]].Cards, e.decks[key[1]].Cards}, e.beliefFor(key)...)
		var ids [][]kop.CardID
		if tbl, ids, err = e.set.MatchupN(lists); err != nil {
			return nil, err
		}
		a, b, bel = ids[0], ids[1], ids[2:]
	} else if tbl, a, b, err = e.set.Matchup(e.decks[key[0]].Cards, e.decks[key[1]].Cards); err != nil {
		return nil, err
	}
	dirac.RegisterBuilt(tbl)
	m := &matchup{tbl: tbl, ids: [][]kop.CardID{a, b}, poolOf: make([]int32, len(tbl.Cards)), refs: 1}
	for c := range tbl.Cards {
		id, ok := e.poolName[tbl.CardName(kop.CardID(c))]
		if !ok {
			id = -1
		}
		m.poolOf[c] = id
	}
	m.deck[0], m.deck[1] = deckOf(a, m.poolOf, nil), deckOf(b, m.poolOf, nil)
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
		if e.cfg.HistLog != "" {
			m.histPrior = histPriorOf(tbl, bel)
		}
	}
	if len(e.cache) > e.matchupCacheCap() { // drop unused tables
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

// matchupCacheMax: matchups kept before unused ones are released (a variable so tests can force releases).
var matchupCacheMax = 1024

// matchupCacheBigBelief: the cap when the belief pool is large. Each matchup's table then holds the belief decks'
// cards and its belief over them, about 5 MB with the full 28,366-deck training pool (exp 202's memory probe), so
// 1,024 cached matchups held ~5 GB per process; random deck pairs (self-play, raw matches over the training decks)
// almost never reuse a matchup, so a small cap costs nothing. Cached tables are only reused, never read for results,
// so the cap cannot change a game.
var matchupCacheBigBelief = 32

func (e *Env) matchupCacheCap() int {
	if len(e.belief) > 1000 {
		return min(matchupCacheMax, matchupCacheBigBelief)
	}
	return matchupCacheMax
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
		sl.open, sl.bottomChoice, sl.redrawSeed = OpenFree, 0, 0
		if deal >= 0 {
			sl.open = e.cfg.Deals[deal].Open
			sl.bottomChoice = e.cfg.Deals[deal].BottomChoice
			sl.redrawSeed = e.cfg.Deals[deal].RedrawSeed
			if e.cfg.DealRng {
				sl.rng = splitmix(seed ^ 0x5851F42D4C957F2D)
			}
		}
		sl.orec = nil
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
			if why := err.Error(); e.badWhy[why] > 0 || len(e.badWhy) < maxBadWhy {
				if e.badWhy == nil {
					e.badWhy = map[string]int64{}
				}
				e.badWhy[why]++
			}
			e.mu.Unlock()
			e.noteRefused(key, err.Error())
			continue
		}
		if sl.m != nil {
			e.putMatchup(sl.m)
		}
		sl.m, sl.key, sl.game, sl.deal, sl.learner, sl.seatRep, sl.steps = m, key, id, deal, learner, learner, 0
		sl.seed, sl.hist = seed, sl.hist[:0] // exp 227: a panicking game's replay record
		if e.cfg.Opp == OppSelf {
			sl.learner = -1 // both seats go to the caller (head-to-head: it picks a model per seat)
		}
		var decks [dirac.MaxSeats][]dirac.CardID
		decks[0], decks[1] = m.ids[0], m.ids[1]
		sl.s.InitN(m.tbl, decks, 2, seed, e.gameConfig(sl))
		if deal >= 0 && e.cfg.Deals[deal].HandSeed != 0 {
			seed = e.fixHand(sl, m, decks, uint8(learner), seed, e.cfg.Deals[deal].HandSeed)
		}
		sl.gameSeed = seed
		sl.starter, sl.startPl = sl.s.ActivePlayer(), sl.s.StartingPlayer()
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
	gamesEnded.Add(1) // exp 245 panic stop
	e.openDone(sl)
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
	if b.EndWinner[i] < 0 {
		cause, why := cutCause(&sl.s, code != EndTruncated)
		e.noteCut(sl, cause, why)
	}
	if e.cfg.MoveTrace != "" {
		e.traceGame(sl, b.EndCode[i], b.EndWinner[i], sl.hist) // exp 245
	}
}

// advance runs the slot to its next decision for the model, starting and finishing games as needed.
func (e *Env) advance(sl *slot, i int, st *Stats) {
	for {
		sl.s.StepInto(&sl.d)
		NoteSeen(&sl.s, &sl.d) // exp 193: what this decision shows its chooser (action_visibility.go)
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
				st.noteDraw(&sl.s)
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
			sl.hist = append(sl.hist, a)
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
		e.stats.RuleStops += s.RuleStops
		e.stats.CapStops += s.CapStops
		e.stats.OptTrunc += s.OptTrunc
		e.stats.TokTrunc += s.TokTrunc
		e.stats.DeckTrunc += s.DeckTrunc
		e.stats.OppFallbacks += s.OppFallbacks
		e.stats.Panics += s.Panics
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
	return e.panicStop()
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
		e.stepSafe(sl, i, st, sl.d.Options[sl.optMap[k]])
		if sl.active {
			e.b.Active[i] = 1
		} else {
			e.b.Active[i] = 0
		}
	})
	if bad != nil {
		return bad
	}
	return e.panicStop()
}

// stepSafe plays a slot's move and runs it to its next decision. An engine panic (a rules-kernel bug on some card,
// e.g. 220's BLB "autopay found no plan" after ~62,000 games) ends that game as truncated and deals the next one,
// instead of killing a training process holding hours of work (exp 227); each distinct message is logged once with
// the game's decks. Recovery only changes runs that would otherwise have crashed.
func (e *Env) stepSafe(sl *slot, i int, st *Stats, a dirac.Action) {
	for tries := 0; ; tries++ {
		done := func() (ok bool) {
			defer func() {
				if r := recover(); r != nil {
					st.Panics++
					notePanicGame()
					e.logPanic(sl, r)
					b := e.b
					b.EndGame[i], b.EndSeat[i], b.EndDeal[i], b.EndTurns[i] = sl.game, int32(sl.seatRep), int32(sl.deal), 0
					b.EndWinner[i], b.EndCode[i] = -1, EndTruncated
					st.Games++
					st.Truncated++
					sl.active = false
					ok = false
				}
			}()
			if tries == 0 {
				if e.applyHook != nil {
					e.applyHook(i)
				}
				sl.hist = append(sl.hist, a)
				sl.s.Apply(a)
				sl.steps++
				st.Decisions++
			}
			sl.active = false
			e.advance(sl, i, st)
			return true
		}()
		if done || tries >= 8 {
			return
		}
		if !e.newGame(sl) { // the panicked game is over; the next deal starts from a fresh State
			sl.active = false
			return
		}
	}
}

// panicSeen counts each panic message; the first maxPanicStacks games of a message log their stack (one message can
// have several causes: exp 248's three crashes shared one, and only the first had a stack).
var panicSeen sync.Map

const maxPanicStacks = 20

func (e *Env) logPanic(sl *slot, r any) {
	msg := fmt.Sprint(r)
	e.noteCut(sl, "panic", msg)
	c := e.gameConfig(sl)
	rec := map[string]any{"panic": msg, "set": e.cfg.Set, "cards_compat": e.cfg.CardsCompat, "deal": sl.deal,
		"seed": sl.seed, "key": sl.key, "learner": sl.learner, "game": sl.game, "moves": sl.hist, "offer_all": c.OfferAll,
		"keep_hand": c.KeepHand, "solver": c.Solver, "sac_mana": c.SacMana, "sac_treasure": c.SacTreasure, "old_fees": !c.PlanFees}
	if k := sl.key; k[0] >= 0 && k[0] < len(e.cfg.Decks) && k[1] >= 0 && k[1] < len(e.cfg.Decks) {
		rec["decks"] = [2]string{e.cfg.Decks[k[0]], e.cfg.Decks[k[1]]}
	}
	raw, _ := json.Marshal(rec)
	// every panicking game's replay record: deck pair, deal seed, every move applied (dirac is deterministic, so
	// the same matchup, seed and moves reach the panic again)
	fmt.Fprintf(os.Stderr, "[organic] PANIC_REPLAY %s\n", raw)
	n, _ := panicSeen.LoadOrStore(msg, new(atomic.Int32))
	if n.(*atomic.Int32).Add(1) > maxPanicStacks {
		return
	}
	fmt.Fprintf(os.Stderr, "[organic] engine panic, game ended as truncated (deal %d): %s\n%s\n", sl.deal, msg, panicStack(r))
}

// TokenObjs is the Obj behind each token of slot i's observation (-1 for players and stack abilities): test use.
func (e *Env) TokenObjs(i int) []int32 { return e.rowSlot[i].tokObj }

// SlotState exposes slot i's game (tests and probes only).
func (e *Env) SlotState(i int) (*dirac.State, *dirac.Decision) { return &e.slots[i].s, &e.slots[i].d }

// SetGoNet loads model m's Go network from an .orgw export ("" removes it: the caller answers that model again) and
// forgets every cached model answer, as SearchFlush. A training loop calls it between steps after each update, so the
// search keeps running on the new weights without a round trip to the caller. Waits for searches running outside
// the lockstep (OppAsync, PlayoutAsync) to finish first (before 2026-12-14: refused).
func (e *Env) SetGoNet(m int, path string) error {
	if m < 0 || m > 15 {
		return fmt.Errorf("organic: go_net model id %d", m)
	}
	// a slot thinking outside the lockstep (OppAsync, PlayoutAsync) may be using the network: wait for every such
	// slot to finish its search (it then parks for a resume, its ready signal buffered) before swapping
	t0 := time.Now()
	for _, sl := range e.slots {
		for sl.busy.Load() {
			if time.Since(t0) > 10*time.Minute {
				return errors.New("organic: SetGoNet waited 10 min for a busy slot (OppAsync / PlayoutAsync)")
			}
			time.Sleep(time.Millisecond)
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
		if err := e.checkNetInputs(gn, path, m); err != nil {
			return err
		}
	}
	for len(e.gonets) <= m {
		e.gonets = append(e.gonets, nil)
	}
	e.gonets[m] = gn
	e.gen++
	return nil
}

// Close releases the Env's matchup tables from dirac's global registry (dirac.Register) and drops its caches. The Env
// must not be used afterwards, and no game of it may still be running. Before 2026-12-15 nothing released them: a
// process that made one Env per chunk (playout_eval) kept every chunk's tables, each with the closed list's cards,
// and grew by gigabytes over a long match (134).
func (e *Env) Close() {
	e.mu.Lock()
	defer e.mu.Unlock()
	for k, m := range e.cache {
		dirac.ReleaseTable(m.tbl)
		delete(e.cache, k)
	}
}

// unbiasedDeal is whether model's searches deal hidden cards with search.Options.UnbiasedDeal (exp 134).
func (e *Env) unbiasedDeal(model int32) bool {
	if model == 1 {
		return e.cfg.OppUnbiasedDeal
	}
	return e.cfg.UnbiasedDeal
}

// seenWorlds is whether model's searches keep seen cards in their worlds (exp 193; Config.SeenWorlds, off by default
// since exp 245; OldWorlds forces it off).
func (e *Env) seenWorlds(model int32) bool {
	if model == 1 {
		return e.cfg.OppSeenWorlds && !e.cfg.OppOldWorlds
	}
	return e.cfg.SeenWorlds && !e.cfg.OldWorlds
}

// InputsV2 is input layout 2 (exp 193; Config.Inputs).
const InputsV2 = 2

// inputsLayout is the layout a Config reads (0 means 1).
func inputsLayout(v int) int { return max(v, 1) }

// layout is the input layout model m reads (Config.Inputs / OppInputs; 0 means 1).
func (e *Env) layout(m int32) int {
	if m == 1 {
		return inputsLayout(e.cfg.OppInputs)
	}
	return inputsLayout(e.cfg.Inputs)
}

// gameConfig is the engine config of the slot's next game: the env's, with AllOptions and OppAllOptions set on the
// seats their models play.
func (e *Env) gameConfig(sl *slot) dirac.Config {
	c := e.dcfg
	for p := uint8(0); p < 2; p++ {
		if m := sl.seatModel(p); m == 0 && e.cfg.AllOptions || m == 1 && e.cfg.OppAllOptions {
			c.OfferAll |= 1 << p
		}
		if m := int(sl.seatModel(p)); m < len(e.cfg.KeepHand) && e.cfg.KeepHand[m] {
			c.KeepHand |= 1 << p
		}
		if m := int(sl.seatModel(p)); m < len(e.cfg.Solver) && e.cfg.Solver[m] {
			c.Solver |= 1 << p
		}
		if m := int(sl.seatModel(p)); m < len(e.cfg.SacMana) && e.cfg.SacMana[m] {
			c.SacMana |= 1 << p
		}
		if m := int(sl.seatModel(p)); m < len(e.cfg.SacTreasure) && e.cfg.SacTreasure[m] {
			c.SacTreasure |= 1 << p
		}
	}
	return c
}

// seatLayout is the input layout of a row for seat p of sl: the layout of the model that reads it. That is the model
// playing the seat, except in a search, where the searching model answers for both seats (slot.reader).
func (e *Env) seatLayout(sl *slot, p uint8) int {
	if sl.reader > 0 {
		return e.layout(int32(sl.reader) - 1)
	}
	return e.layout(sl.seatModel(p))
}

// checkNetInputs refuses a Go network for model m trained on another input layout than m's seat reads (exp 193).
func (e *Env) checkNetInputs(gn *GoNet, path string, m int) error {
	if gn != nil && gn.Inputs != e.layout(int32(m)) {
		return fmt.Errorf("organic: %s was trained on input layout %d, model %d's seat reads layout %d (Config.Inputs / OppInputs)",
			path, gn.Inputs, m, e.layout(int32(m)))
	}
	return nil
}
