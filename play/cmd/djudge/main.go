// Command djudge provides Tier 1 offline tactical evaluation for dirac bots:
//   - sample:  collect replayable early/mid/late game prefixes from a pool
//   - diverge: adjudicate policy disagreements between two bots via CRN redeals + deeper no-net search
//   - puzzles: evaluate frozen FDN tactical positions (gorge-start-1 scenarios and replay prefixes)
package main

import (
	"bufio"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"math"
	"math/rand/v2"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strings"
	"sync"
	"sync/atomic"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/feat"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/neteval"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/dirac/search"
	"github.com/adams-shaun/gorge/dirac/search/hbot"
	"github.com/adams-shaun/gorge/dirac/search/mull"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/rules"
)

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}

func run(args []string, stdout, stderr io.Writer) int {
	if len(args) == 0 {
		fmt.Fprintln(stderr, "usage: djudge <sample|diverge|puzzles> [flags]")
		return 2
	}
	sub, rest := args[0], args[1:]
	var err error
	switch sub {
	case "sample":
		err = cmdSample(rest, stdout, stderr)
	case "diverge":
		err = cmdDiverge(rest, stdout, stderr)
	case "puzzles":
		err = cmdPuzzles(rest, stdout, stderr)
	default:
		err = fmt.Errorf("unknown subcommand %q (want sample, diverge, puzzles)", sub)
	}
	if err != nil {
		fmt.Fprintf(stderr, "djudge %s: %v\n", sub, err)
		return 1
	}
	return 0
}

// ---- shared helpers -----------------------------------------------------------------------------------------

const splitmixGamma uint64 = 0x9e3779b97f4a7c15

func splitmix(x uint64) uint64 {
	x += splitmixGamma
	x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9
	x = (x ^ (x >> 27)) * 0x94d049bb133111eb
	return x ^ (x >> 31)
}

func seatSeeds(seed uint64) (out [2]uint64) {
	for p := range out {
		out[p] = splitmix(seed ^ uint64(p+1)*splitmixGamma)
	}
	return out
}

func crnRedeal(s *dirac.State, decider uint8, rseed uint64) {
	r := dirac.NewRand(rseed, 0x63726e31)
	s.RedealOwnLibrary(decider, &r)
	op := 1 - decider
	if s.HandRevealed(op, decider) {
		s.RedealOwnLibrary(op, &r)
	} else {
		var pool [dirac.MaxDeck + 8]kop.CardID
		n := s.HiddenCards(op, pool[:])
		s.DealHidden(op, &r, pool[:n])
	}
	s.ReseedChance(rseed^splitmixGamma, 0xbf58476d1ce4e5b9)
}

func turnBucket(turn int) string {
	switch {
	case turn <= 4:
		return "early"
	case turn <= 8:
		return "mid"
	default:
		return "late"
	}
}

func countUntappedLands(s *dirac.State, tbl *kop.Table, seat uint8) int {
	n := 0
	for o := 0; o < s.NumObjs(); o++ {
		obj := dirac.Obj(o)
		if s.ObjZone(obj) == kop.ZoneBattlefield && s.Controller(obj) == seat && !s.Tapped(obj) {
			if tbl.Cards[s.ObjCard(obj)].Types&kop.TLand != 0 {
				n++
			}
		}
	}
	return n
}

func loadNet(path string) (*neteval.Weights, error) {
	if path == "" {
		return nil, nil
	}
	w, err := neteval.LoadWeights(path)
	if err != nil {
		gw, gerr := neteval.LoadGonet(path)
		if gerr != nil {
			return nil, fmt.Errorf("%s: %w; gonet: %w", path, err, gerr)
		}
		return gw, nil
	}
	return w, nil
}

type envContext struct {
	set    cardset.Set
	corp   *oracle.Corpus
	decks  map[string][]cardset.Entry
	belIDs []string
	belEnt [][]cardset.Entry
}

func openEnv(decksDir, poolPath, split string, beliefN int, beliefSeed uint64) (*envContext, cardset.Set, error) {
	set, err := cardset.ByName("fdn")
	if err != nil {
		return nil, set, err
	}
	cdir, err := cardset.CorpusDir()
	if err != nil {
		return nil, set, err
	}
	corp, err := oracle.OpenKernelCorpus(cdir, "", set.Names())
	if err != nil {
		return nil, set, err
	}
	ctx := &envContext{
		set:   set,
		corp:  corp,
		decks: map[string][]cardset.Entry{},
	}
	if beliefN > 0 && poolPath != "" {
		rows, err := oracle.ReadPool(poolPath, "train")
		if err != nil {
			return nil, set, err
		}
		names := make([]string, 0, len(rows))
		for _, rw := range rows {
			names = append(names, rw.Name)
		}
		sort.Strings(names)
		rng := rand.New(rand.NewPCG(beliefSeed, 0x62656c))
		rng.Shuffle(len(names), func(i, j int) { names[i], names[j] = names[j], names[i] })
		supported := set.Supported()
		for _, name := range names {
			if len(ctx.belEnt) == beliefN {
				break
			}
			ent, ok, err := readDeckChecked(set, supported, decksDir, name)
			if err != nil {
				return nil, set, err
			}
			if ok {
				ctx.decks[name] = ent
				ctx.belIDs = append(ctx.belIDs, name)
				ctx.belEnt = append(ctx.belEnt, ent)
			}
		}
	}
	_ = split
	return ctx, set, nil
}

func readDeckChecked(set cardset.Set, supported []bool, decksDir, name string) ([]cardset.Entry, bool, error) {
	raw, err := os.ReadFile(filepath.Join(decksDir, name+".json"))
	if err != nil {
		return nil, false, err
	}
	f, err := deck.Parse(raw)
	if err != nil {
		return nil, false, fmt.Errorf("%s: %w", name, err)
	}
	var out []cardset.Entry
	ok := true
	for _, c := range f.Cards {
		ix, found := set.Lookup(c.Name)
		if !found || !supported[ix] {
			ok = false
		}
		out = append(out, cardset.Entry{Name: c.Name, Count: c.Count})
	}
	return out, ok, nil
}

type builtMatch struct {
	tbl    *kop.Table
	dA, dB []kop.CardID
	facts  *hbot.Facts
	pool   *feat.Pool // non-nil when needed
	belief *search.Belief
	lands  [2]int
}

func (c *envContext) loadDeck(decksDir, name string) ([]cardset.Entry, error) {
	if ent, ok := c.decks[name]; ok {
		return ent, nil
	}
	ent, ok, err := readDeckChecked(c.set, c.set.Supported(), decksDir, name)
	if err != nil {
		return nil, err
	}
	if !ok {
		return nil, fmt.Errorf("deck %s has unsupported cards", name)
	}
	c.decks[name] = ent
	return ent, nil
}

func (c *envContext) buildMatch(decksDir, deckA, deckB string, needPool bool) (*builtMatch, error) {
	entA, err := c.loadDeck(decksDir, deckA)
	if err != nil {
		return nil, err
	}
	entB, err := c.loadDeck(decksDir, deckB)
	if err != nil {
		return nil, err
	}
	var tbl *kop.Table
	var dA, dB []kop.CardID
	var bel [][]kop.CardID
	if len(c.belEnt) == 0 {
		tbl, dA, dB, err = c.set.Matchup(entA, entB)
		if err != nil {
			return nil, err
		}
	} else {
		lists := make([][]cardset.Entry, 0, 2+len(c.belEnt))
		lists = append(lists, entA, entB)
		lists = append(lists, c.belEnt...)
		var ids [][]kop.CardID
		tbl, ids, err = c.set.MatchupN(lists)
		if err != nil {
			return nil, err
		}
		dA, dB, bel = ids[0], ids[1], ids[2:]
	}
	dirac.Register(tbl)
	bm := &builtMatch{
		tbl:   tbl,
		dA:    dA,
		dB:    dB,
		facts: oracle.HBotFactsSet(c.corp.Reg, tbl, nil, c.set),
	}
	for i, ids := range [][]kop.CardID{dA, dB} {
		for _, id := range ids {
			if tbl.Cards[id].Types&kop.TLand != 0 {
				bm.lands[i]++
			}
		}
	}
	if len(bel) > 0 {
		bm.belief = search.NewBelief(tbl, bel)
	}
	if needPool {
		p, err := oracle.FeatPool(c.corp.Reg, tbl, nil)
		if err != nil {
			dirac.ReleaseTable(tbl)
			return nil, err
		}
		bm.pool = p
	}
	return bm, nil
}

func (bm *builtMatch) release() {
	if bm != nil && bm.tbl != nil {
		dirac.ReleaseTable(bm.tbl)
		bm.tbl = nil
	}
}

// landMulligan answers mulligan/bottom choices matching dplay's "lands" policy.
type landMulligan struct {
	shape   [2][2]int
	planFor [2]int
	plan    [2][]dirac.Obj
	hand    []dirac.Obj
	cards   []mull.Card
}

func (m *landMulligan) newGame(dA, dB []kop.CardID, tbl *kop.Table) {
	m.shape = [2][2]int{}
	for i, ids := range [][]kop.CardID{dA, dB} {
		m.shape[i][0] = len(ids)
		for _, id := range ids {
			if tbl.Cards[id].Types&kop.TLand != 0 {
				m.shape[i][1]++
			}
		}
	}
	m.planFor = [2]int{}
	m.plan = [2][]dirac.Obj{}
}

func (m *landMulligan) answer(s *dirac.State, d *dirac.Decision) dirac.Action {
	if d.Kind == dirac.DkMulligan {
		if d.N < 2 {
			return d.Options[0]
		}
		p := d.Player
		lands := m.handOf(s, p, func(dirac.Obj) bool { return true })
		if mull.KeepLands(lands, len(m.cards), s.Mulligans(p)) {
			return d.Options[0]
		}
		return d.Options[1]
	}
	p := d.Player
	if taken := s.Mulligans(p); m.planFor[p] != taken {
		m.planFor[p] = taken
		m.handOf(s, p, func(o dirac.Obj) bool {
			for _, a := range d.Options[:d.N] {
				if dirac.Obj(a.Source()) == o {
					return true
				}
			}
			return false
		})
		n := min(taken, int(d.N), len(m.cards))
		m.plan[p] = append(m.plan[p][:0], m.hand[:n]...)
	}
	if len(m.plan[p]) > 0 {
		want := m.plan[p][0]
		m.plan[p] = m.plan[p][1:]
		for _, a := range d.Options[:d.N] {
			if dirac.Obj(a.Source()) == want {
				return a
			}
		}
	}
	return d.Options[0]
}

func (m *landMulligan) handOf(s *dirac.State, p uint8, keep func(dirac.Obj) bool) int {
	m.hand = s.FeatZoneList(p, kop.ZoneHand, m.hand[:0])
	kept := m.hand[:0]
	m.cards = m.cards[:0]
	lands := 0
	for _, o := range m.hand {
		if !keep(o) {
			continue
		}
		c := mull.CardOf(s.Table().Cards[s.ObjCard(o)])
		if c.Land {
			lands++
		}
		kept = append(kept, o)
		m.cards = append(m.cards, c)
	}
	m.hand = kept
	return lands
}

type searchSeat struct {
	sr    *search.Searcher
	st    search.SeatState
	queue []dirac.Action
	seed  uint64
}

func newSearchSeat(sims int, cpuct float64, rootLCB, closedList bool, hasNet bool) *searchSeat {
	opts := search.DefaultOptions()
	opts.Sims = sims
	opts.CPUCT = cpuct
	opts.RootLCB = rootLCB
	opts.ClosedList = closedList
	var ev search.Evaluator = search.HeuristicLeaf{}
	if hasNet {
		ev = placeholderEval{}
	}
	return &searchSeat{sr: search.NewSearcher(opts, ev, nil)}
}

type placeholderEval struct{ search.HeuristicLeaf }

func (placeholderEval) HasPrior() bool { return true }

func (ss *searchSeat) bind(bm *builtMatch, w *neteval.Weights) {
	ss.sr.Bot = hbot.New(bm.facts)
	ss.sr.Belief = bm.belief
	if w != nil && bm.pool != nil {
		ss.sr.Eval = neteval.New(w, bm.pool)
	} else {
		ss.sr.Eval = search.HeuristicLeaf{}
	}
}

func (ss *searchSeat) newGame(seed uint64) {
	ss.st = search.SeatState{}
	ss.queue = ss.queue[:0]
	ss.seed = seed
}

func (ss *searchSeat) pick(s *dirac.State, d *dirac.Decision) (dirac.Action, *search.Result) {
	if a, ok := ss.pop(d); ok {
		return a, nil
	}
	res := ss.sr.SeatSearch(s, d, ss.seed, &ss.st)
	ss.queue = append(ss.queue[:0], res.Acts[:res.NActs]...)
	if a, ok := ss.pop(d); ok {
		return a, res
	}
	return d.Options[0], res
}

func (ss *searchSeat) pop(d *dirac.Decision) (dirac.Action, bool) {
	for len(ss.queue) > 0 {
		a := ss.queue[0]
		ss.queue = ss.queue[1:]
		for _, o := range d.Options[:d.N] {
			if o == a {
				return a, true
			}
		}
	}
	return 0, false
}

func toUint32(acts []dirac.Action) []uint32 {
	out := make([]uint32, len(acts))
	for i, a := range acts {
		out[i] = uint32(a)
	}
	return out
}

func describeAction(s *dirac.State, tbl *kop.Table, a dirac.Action) string {
	code := func(c dirac.TCode) string {
		switch {
		case dirac.IsObjTarget(c):
			if int(c) >= s.NumObjs() {
				return fmt.Sprintf("obj%d", c)
			}
			return tbl.Cards[s.ObjCard(dirac.Obj(c))].Name
		case c >= dirac.PlayerTarget0 && int(c-dirac.PlayerTarget0) < dirac.MaxSeats:
			return fmt.Sprintf("seat%d", c-dirac.PlayerTarget0)
		case c >= dirac.StackTarget0 && c < dirac.PlayerTarget0:
			return fmt.Sprintf("stack[%d]", c-dirac.StackTarget0)
		}
		return "-"
	}
	src, tgt := code(a.Source()), code(a.Target())
	switch a.Kind() {
	case dirac.AkPass:
		return "pass"
	case dirac.AkPlayLand:
		return "play land " + src
	case dirac.AkCast:
		if tgt != "-" {
			return "cast " + src + " -> " + tgt
		}
		return "cast " + src
	case dirac.AkActivate:
		if tgt != "-" {
			return fmt.Sprintf("activate %s ab%d -> %s", src, a.Mode(), tgt)
		}
		return fmt.Sprintf("activate %s ab%d", src, a.Mode())
	case dirac.AkAttack:
		return "attack with " + src
	case dirac.AkBlock:
		return "block " + tgt + " with " + src
	case dirac.AkDone:
		return "done"
	case dirac.AkTarget:
		return "target " + tgt
	case dirac.AkMode:
		return fmt.Sprintf("mode %d", a.Mode())
	case dirac.AkChoose:
		if a.Source() < dirac.MaxObj {
			return "choose " + src
		}
		return fmt.Sprintf("choose %d", a.Mode())
	}
	return fmt.Sprintf("kind%d(%s->%s)", a.Kind(), src, tgt)
}

func describeActs(s *dirac.State, tbl *kop.Table, acts []dirac.Action) string {
	var parts []string
	var cp dirac.State
	cp.CopyFrom(s)
	var d dirac.Decision
	canApply := true
	for _, a := range acts {
		parts = append(parts, describeAction(&cp, tbl, a))
		if canApply {
			cp.StepInto(&d)
			if d.Kind != dirac.DkNone && containsAction(&d, a) {
				cp.Apply(a)
			} else {
				canApply = false
			}
		}
	}
	return strings.Join(parts, "; ")
}

func qSpanOf(res *search.Result) float64 {
	if res == nil || res.N < 2 {
		return 0
	}
	lo, hi := res.Q[0], res.Q[0]
	for i := 1; i < res.N; i++ {
		if res.Q[i] < lo {
			lo = res.Q[i]
		}
		if res.Q[i] > hi {
			hi = res.Q[i]
		}
	}
	return hi - lo
}

// ---- position schema ----------------------------------------------------------------------------------------

type positionRecord struct {
	ID               string   `json:"id"`
	Decks            [2]string `json:"decks"`
	Seed             uint64   `json:"seed"`
	Actions          []uint32 `json:"actions"`
	Turn             int      `json:"turn"`
	Seat             uint8    `json:"seat"`
	Kind             string   `json:"kind"`
	Bucket           string   `json:"bucket"`
	NOptions         int      `json:"n_options"`
	NCands           int      `json:"n_cands"`
	QSpan            float64  `json:"q_span"`
	OppUntappedLands int      `json:"opp_untapped_lands"`
	HasStack         bool     `json:"has_stack"`
	SourceNet        string   `json:"source_net"`
	ChosenActs       []uint32 `json:"chosen_acts,omitempty"`
	ChosenDesc       string   `json:"chosen_desc,omitempty"`
}

// ---- sample subcommand --------------------------------------------------------------------------------------

func cmdSample(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("sample", flag.ContinueOnError)
	fs.SetOutput(stderr)
	decksDir := fs.String("decks", "", "decks dir")
	poolPath := fs.String("pool", "", "pool.tsv")
	split := fs.String("split", "eval", "pool split")
	netPath := fs.String("net", "", "optional .dzgw network (empty = nonet)")
	firstPair := fs.Int("first-pair", 500, "first pair index")
	pairsN := fs.Int("pairs", 60, "number of deck pairs to play")
	seed := fs.Uint64("seed", 10000, "base seed")
	sims := fs.Int("sims", 100, "simulations per search")
	cpuct := fs.Float64("cpuct", 0.5, "PUCT cpuct")
	belief := fs.Int("belief", 2000, "closed-list belief decks (0=open)")
	perBucket := fs.Int("per-bucket", 40, "target positions per bucket (early, mid, late)")
	minQSpan := fs.Float64("min-qspan", 0.0, "minimum q_span filter")
	kindFilter := fs.String("kind", "", "optional search kind filter (priority, attackers, blockers, ...)")
	minOppLands := fs.Int("min-opp-lands", 0, "optional min opponent untapped lands filter")
	requireStack := fs.Bool("require-stack", false, "require non-empty stack or instant interaction")
	workers := fs.Int("workers", 8, "worker goroutines")
	maxPerGame := fs.Int("max-per-bucket-game", 1, "max positions kept per bucket per game")
	outPath := fs.String("out", "", "output JSONL path (default stdout)")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if *decksDir == "" || *poolPath == "" {
		return fmt.Errorf("-decks and -pool are required")
	}

	w, err := loadNet(*netPath)
	if err != nil {
		return err
	}
	ctx, set, err := openEnv(*decksDir, *poolPath, *split, *belief, 7)
	if err != nil {
		return err
	}
	rows, err := oracle.ReadPool(*poolPath, *split)
	if err != nil {
		return err
	}
	ps := oracle.PairingsFrom(rows, *firstPair, *pairsN, *seed)

	cfg := dirac.LockstepConfig(dirac.SurfaceAutopay)
	cfg.Mulligans = 2

	var mu sync.Mutex
	buckets := map[string][]positionRecord{"early": nil, "mid": nil, "late": nil}
	allFull := func() bool {
		return len(buckets["early"]) >= *perBucket && len(buckets["mid"]) >= *perBucket && len(buckets["late"]) >= *perBucket
	}

	var next atomic.Int64
	var skipped atomic.Int64
	var wg sync.WaitGroup
	nw := min(*workers, max(1, len(ps)))
	for wi := 0; wi < nw; wi++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			var s dirac.State
			var d dirac.Decision
			mull := &landMulligan{}
			ssA := newSearchSeat(*sims, *cpuct, true, *belief > 0, w != nil)
			ssB := newSearchSeat(*sims, *cpuct, true, *belief > 0, w != nil)
			for {
				mu.Lock()
				done := allFull()
				mu.Unlock()
				if done {
					return
				}
				idx := int(next.Add(1) - 1)
				if idx >= len(ps) {
					return
				}
				p := ps[idx]
				bm, err := ctx.buildMatch(*decksDir, p.A, p.B, w != nil)
				if err != nil {
					if skipped.Add(1) <= 3 {
						fmt.Fprintf(stderr, "djudge sample: skip pair %d (%s vs %s): %v\n", p.Index, p.A, p.B, err)
					}
					continue
				}
				s.Init(bm.tbl, bm.dA, bm.dB, p.Seed, cfg)
				mull.newGame(bm.dA, bm.dB, bm.tbl)
				ss := seatSeeds(p.Seed)
				ssA.bind(bm, w)
				ssB.bind(bm, w)
				ssA.newGame(ss[0])
				ssB.newGame(ss[1])

				var acts []uint32
				gameCand := map[string][]positionRecord{"early": nil, "mid": nil, "late": nil}
				for step := 0; step < 6000 && s.Turn() < 60; step++ {
					s.StepInto(&d)
					if d.Kind == dirac.DkNone {
						break
					}
					var act dirac.Action
					var res *search.Result
					if d.Kind == dirac.DkMulligan || (d.Kind == dirac.DkChoose && d.Sub == dirac.ChBottom) {
						act = mull.answer(&s, &d)
					} else if d.Player == 0 {
						act, res = ssA.pick(&s, &d)
					} else {
						act, res = ssB.pick(&s, &d)
					}
					if res != nil && res.Stats.Searched > 0 && d.N >= 2 && res.N >= 2 {
						qs := qSpanOf(res)
						oppLands := countUntappedLands(&s, bm.tbl, 1-d.Player)
						sk := search.KindNames[res.Kind]
						hasStk := d.Kind == dirac.DkPriority && (s.Turn() >= 1) && s.StackLen() > 0
						if qs >= *minQSpan && (*kindFilter == "" || *kindFilter == sk) && oppLands >= *minOppLands && (!*requireStack || hasStk) {
							bk := turnBucket(s.Turn())
							rec := positionRecord{
								ID:               fmt.Sprintf("p%d_s%d", p.Index, step),
								Decks:            [2]string{p.A, p.B},
								Seed:             p.Seed,
								Actions:          append([]uint32(nil), acts...),
								Turn:             s.Turn(),
								Seat:             d.Player,
								Kind:             sk,
								Bucket:           bk,
								NOptions:         int(d.N),
								NCands:           res.N,
								QSpan:            qs,
								OppUntappedLands: oppLands,
								HasStack:         hasStk,
								SourceNet:        *netPath,
								ChosenActs:       toUint32(res.Acts[:res.NActs]),
								ChosenDesc:       describeActs(&s, bm.tbl, res.Acts[:res.NActs]),
							}
							gameCand[bk] = append(gameCand[bk], rec)
						}
					}
					acts = append(acts, uint32(act))
					s.Apply(act)
				}
				bm.release()

				prng := rand.New(rand.NewPCG(p.Seed^0x51a7, uint64(p.Index)))
				mu.Lock()
				for _, bk := range []string{"early", "mid", "late"} {
					cands := gameCand[bk]
					if len(cands) == 0 || len(buckets[bk]) >= *perBucket {
						continue
					}
					prng.Shuffle(len(cands), func(i, j int) { cands[i], cands[j] = cands[j], cands[i] })
					take := min(*maxPerGame, len(cands), *perBucket-len(buckets[bk]))
					buckets[bk] = append(buckets[bk], cands[:take]...)
				}
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	_ = set

	var out io.Writer = stdout
	if *outPath != "" {
		f, err := os.Create(*outPath)
		if err != nil {
			return err
		}
		defer f.Close()
		out = f
	}
	bw := bufio.NewWriter(out)
	total := 0
	for _, bk := range []string{"early", "mid", "late"} {
		for _, rec := range buckets[bk] {
			b, _ := json.Marshal(rec)
			bw.Write(b)
			bw.WriteByte('\n')
			total++
		}
	}
	bw.Flush()
	fmt.Fprintf(stderr, "djudge sample: wrote %d positions (early=%d, mid=%d, late=%d)\n",
		total, len(buckets["early"]), len(buckets["mid"]), len(buckets["late"]))
	return nil
}

// ---- diverge subcommand -------------------------------------------------------------------------------------

type divergePosResult struct {
	ID         string   `json:"id"`
	Bucket     string   `json:"bucket"`
	Turn       int      `json:"turn"`
	Seat       uint8    `json:"seat"`
	Disagree   bool     `json:"disagree"`
	DescA      string   `json:"desc_a"`
	DescB      string   `json:"desc_b"`
	ActsA      []uint32 `json:"acts_a"`
	ActsB      []uint32 `json:"acts_b"`
	WinRateA   float64  `json:"wr_a,omitempty"`
	WinRateB   float64  `json:"wr_b,omitempty"`
	Diff       float64  `json:"diff"`
	Indistinct bool     `json:"indistinct,omitempty"`
}

func playContinuation(root *dirac.State, bm *builtMatch, acts []dirac.Action, decider uint8, rseed uint64, judgeSims int, cpuct float64, closedList bool) float64 {
	var s dirac.State
	s.CopyFrom(root)
	crnRedeal(&s, decider, rseed)
	var d dirac.Decision
	if len(acts) > 0 {
		s.StepInto(&d)
		if d.Kind != dirac.DkNone && containsAction(&d, acts[0]) {
			s.Apply(acts[0])
		}
		for i := 1; i < len(acts); i++ {
			s.StepInto(&d)
			if d.Kind == dirac.DkNone {
				break
			}
			if containsAction(&d, acts[i]) {
				s.Apply(acts[i])
			} else {
				break
			}
		}
	}
	ss := seatSeeds(rseed)
	s0 := newSearchSeat(judgeSims, cpuct, true, closedList, false)
	s1 := newSearchSeat(judgeSims, cpuct, true, closedList, false)
	s0.bind(bm, nil)
	s1.bind(bm, nil)
	s0.newGame(ss[0])
	s1.newGame(ss[1])
	for step := 0; step < 6000 && s.Turn() < 80; step++ {
		s.StepInto(&d)
		if d.Kind == dirac.DkNone {
			break
		}
		var act dirac.Action
		if d.Player == 0 {
			act, _ = s0.pick(&s, &d)
		} else {
			act, _ = s1.pick(&s, &d)
		}
		s.Apply(act)
	}
	over, win := s.Terminal()
	if !over || s.StallReason() != dirac.StallNone || win < 0 {
		return 0.5
	}
	if uint8(win) == decider {
		return 1.0
	}
	return 0.0
}

func containsAction(d *dirac.Decision, a dirac.Action) bool {
	for _, o := range d.Options[:d.N] {
		if o == a {
			return true
		}
	}
	return false
}

func cmdDiverge(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("diverge", flag.ContinueOnError)
	fs.SetOutput(stderr)
	decksDir := fs.String("decks", "", "decks dir")
	poolPath := fs.String("pool", "", "pool.tsv for closed-list belief")
	posPath := fs.String("positions", "", "input positions JSONL")
	netA := fs.String("net-a", "", "challenger .dzgw (empty = nonet)")
	netB := fs.String("net-b", "", "reference .dzgw (empty = nonet)")
	sims := fs.Int("sims", 100, "candidate search sims")
	judgeSims := fs.Int("judge-sims", 120, "third-party no-net judge continuation sims")
	redeals := fs.Int("redeals", 10, "CRN redeals per disagreement")
	cpuct := fs.Float64("cpuct", 0.5, "PUCT cpuct")
	belief := fs.Int("belief", 1000, "closed-list belief decks (0=open)")
	workers := fs.Int("workers", 8, "worker goroutines")
	outPath := fs.String("out", "", "output JSON summary")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if *decksDir == "" || *posPath == "" {
		return fmt.Errorf("-decks and -positions are required")
	}

	wA, err := loadNet(*netA)
	if err != nil {
		return err
	}
	wB, err := loadNet(*netB)
	if err != nil {
		return err
	}
	raw, err := os.ReadFile(*posPath)
	if err != nil {
		return err
	}
	var positions []positionRecord
	sc := bufio.NewScanner(strings.NewReader(string(raw)))
	sc.Buffer(make([]byte, 1024*1024), 8*1024*1024)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line != "" {
			var pr positionRecord
			if err := json.Unmarshal([]byte(line), &pr); err != nil {
				return err
			}
			positions = append(positions, pr)
		}
	}
	if err := sc.Err(); err != nil {
		return err
	}

	ctx, _, err := openEnv(*decksDir, *poolPath, "eval", *belief, 7)
	if err != nil {
		return err
	}
	cfg := dirac.LockstepConfig(dirac.SurfaceAutopay)
	cfg.Mulligans = 2

	results := make([]divergePosResult, len(positions))
	var next atomic.Int64
	var wg sync.WaitGroup
	nw := min(*workers, max(1, len(positions)))
	for wi := 0; wi < nw; wi++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			var root dirac.State
			var d dirac.Decision
			seatA := newSearchSeat(*sims, *cpuct, true, *belief > 0, wA != nil)
			seatB := newSearchSeat(*sims, *cpuct, true, *belief > 0, wB != nil)
			for {
				idx := int(next.Add(1) - 1)
				if idx >= len(positions) {
					return
				}
				pr := positions[idx]
				bm, err := ctx.buildMatch(*decksDir, pr.Decks[0], pr.Decks[1], wA != nil || wB != nil)
				if err != nil {
					continue
				}
				root.Init(bm.tbl, bm.dA, bm.dB, pr.Seed, cfg)
				for _, a := range pr.Actions {
					root.StepInto(&d)
					if d.Kind == dirac.DkNone {
						break
					}
					root.Apply(dirac.Action(a))
				}
				root.StepInto(&d)
				if d.Kind == dirac.DkNone {
					bm.release()
					continue
				}
				seatA.bind(bm, wA)
				seatB.bind(bm, wB)
				decSeed := splitmix(pr.Seed ^ uint64(len(pr.Actions)+1)*splitmixGamma)
				seatA.newGame(decSeed)
				seatB.newGame(decSeed)
				_, resA := seatA.pick(&root, &d)
				_, resB := seatB.pick(&root, &d)
				if resA == nil || resB == nil {
					bm.release()
					continue
				}
				actsA := resA.Acts[:resA.NActs]
				actsB := resB.Acts[:resB.NActs]
				dis := !slices.Equal(actsA, actsB)
				r := divergePosResult{
					ID:       pr.ID,
					Bucket:   pr.Bucket,
					Turn:     pr.Turn,
					Seat:     d.Player,
					Disagree: dis,
					DescA:    describeActs(&root, bm.tbl, actsA),
					DescB:    describeActs(&root, bm.tbl, actsB),
					ActsA:    toUint32(actsA),
					ActsB:    toUint32(actsB),
				}
				if dis {
					var diffs []float64
					sumA, sumB := 0.0, 0.0
					for k := 0; k < *redeals; k++ {
						rseed := splitmix(decSeed ^ uint64(k+1)*0x94d049bb133111eb)
						w1 := playContinuation(&root, bm, actsA, d.Player, rseed, *judgeSims, *cpuct, *belief > 0)
						w2 := playContinuation(&root, bm, actsB, d.Player, rseed, *judgeSims, *cpuct, *belief > 0)
						sumA += w1
						sumB += w2
						diffs = append(diffs, w1-w2)
					}
					meanD := (sumA - sumB) / float64(*redeals)
					r.WinRateA = sumA / float64(*redeals)
					r.WinRateB = sumB / float64(*redeals)
					r.Diff = meanD
					r.Indistinct = isIndistinguishable(diffs)
				}
				results[idx] = r
				bm.release()
			}
		}()
	}
	wg.Wait()

	summary := summarizeDiverge(*netA, *netB, *sims, *judgeSims, *redeals, results)
	enc, _ := json.MarshalIndent(summary, "", "  ")
	if *outPath != "" {
		os.WriteFile(*outPath, append(enc, '\n'), 0o644)
	} else {
		stdout.Write(append(enc, '\n'))
	}
	return nil
}

func isIndistinguishable(diffs []float64) bool {
	n := len(diffs)
	if n == 0 {
		return true
	}
	sum := 0.0
	for _, x := range diffs {
		sum += x
	}
	mean := sum / float64(n)
	if math.Abs(mean) < 1e-9 {
		return true
	}
	if n < 2 {
		return true
	}
	var ss float64
	for _, x := range diffs {
		d := x - mean
		ss += d * d
	}
	se := math.Sqrt(ss/float64(n-1)) / math.Sqrt(float64(n))
	return math.Abs(mean) < 1.96*se
}

func summarizeDiverge(netA, netB string, sims, judgeSims, redeals int, rows []divergePosResult) map[string]any {
	valid := make([]divergePosResult, 0, len(rows))
	var disagree []divergePosResult
	var exactTies, indistinct int
	for _, r := range rows {
		if r.ID == "" {
			continue
		}
		valid = append(valid, r)
		if r.Disagree {
			disagree = append(disagree, r)
			if math.Abs(r.Diff) < 1e-9 {
				exactTies++
			}
			if r.Indistinct {
				indistinct++
			}
		}
	}
	nVal := len(valid)
	nDis := len(disagree)
	meanDis, seDis := meanSE(disagree, func(r divergePosResult) float64 { return r.Diff })
	meanAll, seAll := meanSE(valid, func(r divergePosResult) float64 { return r.Diff })
	disRate := 0.0
	tieRate := 0.0
	indRate := 0.0
	if nVal > 0 {
		disRate = float64(nDis) / float64(nVal)
	}
	if nDis > 0 {
		tieRate = float64(exactTies) / float64(nDis)
		indRate = float64(indistinct) / float64(nDis)
	}
	return map[string]any{
		"net_a":                   netA,
		"net_b":                   netB,
		"sims":                    sims,
		"judge_sims":              judgeSims,
		"redeals":                 redeals,
		"n_positions":             nVal,
		"n_disagree":              nDis,
		"disagree_rate":           disRate,
		"mean_diff_given_disagree": meanDis, // wr(A) - wr(B) when disagreeing
		"ci95_given_disagree":     1.96 * seDis,
		"net_delta_all":           meanAll, // overall expected delta wr(A) - wr(B)
		"ci95_all":                1.96 * seAll,
		"exact_tie_rate":          tieRate,
		"indistinguishable_rate":  indRate,
		"positions":               valid,
	}
}

func meanSE(rows []divergePosResult, f func(divergePosResult) float64) (float64, float64) {
	n := len(rows)
	if n == 0 {
		return 0, 0
	}
	sum := 0.0
	for _, r := range rows {
		sum += f(r)
	}
	mean := sum / float64(n)
	if n < 2 {
		return mean, 0
	}
	ss := 0.0
	for _, r := range rows {
		d := f(r) - mean
		ss += d * d
	}
	return mean, math.Sqrt(ss/float64(n-1)) / math.Sqrt(float64(n))
}

// ---- puzzles subcommand -------------------------------------------------------------------------------------

type puzzleFile struct {
	Version   int          `json:"version"`
	Set       string       `json:"set"`
	Notes     string       `json:"notes"`
	Positions []puzzleItem `json:"positions"`
}

type puzzleItem struct {
	ID                     string          `json:"id"`
	Category               string          `json:"category"` // lethal, blocks, stack_interaction, open_mana
	Source                 string          `json:"source"`   // gorge-start-1, high_q_span, control
	Type                   string          `json:"type"`     // scenario | replay
	Description            string          `json:"description"`
	Seat                   uint8           `json:"seat"`
	Scenario               json.RawMessage `json:"scenario,omitempty"`
	MinWinRate             float64         `json:"min_win_rate,omitempty"`
	MaxTurns               int             `json:"max_turns,omitempty"`
	ExpectedActionContains []string        `json:"expected_action_contains,omitempty"`
	Decks                  [2]string       `json:"decks,omitempty"`
	Seed                   uint64          `json:"seed,omitempty"`
	Actions                []uint32        `json:"actions,omitempty"`
	BestActs               []uint32        `json:"best_acts,omitempty"`
	Tolerance              float64         `json:"tolerance,omitempty"`
}

func kernelStartFromSpec(sp *rules.StartSpec) (*dirac.Start, error) {
	if sp == nil {
		return nil, nil
	}
	st := &dirac.Start{Seats: make([]dirac.StartSeat, len(sp.Seats))}
	for p := range sp.Seats {
		g := &sp.Seats[p]
		k := &st.Seats[p]
		if len(g.Tokens) > 0 {
			return nil, fmt.Errorf("p%d: tokens not supported in StartSpec", p)
		}
		if len(g.FaceDown) > 0 {
			return nil, fmt.Errorf("p%d: face-down not supported in StartSpec", p)
		}
		k.Hand, k.Graveyard, k.Exile, k.Library = g.Hand, g.Graveyard, g.Exile, g.Library
		k.Tapped, k.BackFace, k.Life = g.Tapped, g.BackFace, g.Life
		for _, ix := range g.Battlefield {
			if !slices.ContainsFunc(g.Attach, func(a rules.StartAttach) bool { return a.Card == ix }) {
				k.Battlefield = append(k.Battlefield, ix)
			}
		}
		for _, c := range g.Counters {
			kind, ok := lookupCounterKind(c.Kind)
			if !ok {
				return nil, fmt.Errorf("p%d: unsupported counter kind %q", p, c.Kind)
			}
			k.Counters = append(k.Counters, dirac.StartCounter{Card: c.Card, Kind: kind, N: c.N})
		}
		for _, a := range g.Attach {
			k.Attach = append(k.Attach, dirac.StartAttach{Card: a.Card, HostSeat: a.ToSeat, HostCard: a.To})
		}
	}
	return st, nil
}

func lookupCounterKind(name string) (kop.CounterKind, bool) {
	for c, n := range canon.CounterNames {
		if n != "" && n == name && kop.CounterKind(c) != kop.CtrOther {
			return kop.CounterKind(c), true
		}
	}
	for x, n := range kop.CtrXNames {
		if n == name {
			return kop.CtrCharge + kop.CounterKind(x), true
		}
	}
	return 0, false
}

func cardNameOf(c *cards.Card) string {
	if c == nil {
		return ""
	}
	if len(c.Faces) > 0 && c.Faces[0] != nil && c.Faces[0].Name != "" {
		return c.Faces[0].Name
	}
	return c.Path
}

type puzzleOutcome struct {
	ID       string  `json:"id"`
	Category string  `json:"category"`
	Source   string  `json:"source"`
	Type     string  `json:"type"`
	Passed   bool    `json:"passed"`
	Score    float64 `json:"score"`
	RefScore float64 `json:"ref_score,omitempty"`
	Action   string  `json:"action"`
	Error    string  `json:"error,omitempty"`
}

func cmdPuzzles(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("puzzles", flag.ContinueOnError)
	fs.SetOutput(stderr)
	puzzlesPath := fs.String("puzzles", "", "path to pilot_fdn.json")
	decksDir := fs.String("decks", "", "decks dir for replay puzzles")
	poolPath := fs.String("pool", "", "pool.tsv for belief")
	netPath := fs.String("net", "", "model .dzgw (empty = nonet)")
	sims := fs.Int("sims", 100, "evaluation search sims")
	judgeSims := fs.Int("judge-sims", 150, "judge continuation sims for replay puzzles")
	redeals := fs.Int("redeals", 10, "trials / CRN redeals per puzzle")
	cpuct := fs.Float64("cpuct", 0.5, "PUCT cpuct")
	belief := fs.Int("belief", 1000, "closed-list belief for replay puzzles (0=open)")
	outPath := fs.String("out", "", "output JSON report")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if *puzzlesPath == "" {
		return fmt.Errorf("-puzzles is required")
	}

	raw, err := os.ReadFile(*puzzlesPath)
	if err != nil {
		return err
	}
	var pf puzzleFile
	if err := json.Unmarshal(raw, &pf); err != nil {
		return err
	}
	w, err := loadNet(*netPath)
	if err != nil {
		return err
	}
	ctx, _, err := openEnv(*decksDir, *poolPath, "eval", *belief, 7)
	if err != nil {
		return err
	}

	outcomes := make([]puzzleOutcome, len(pf.Positions))
	var next atomic.Int64
	var wg sync.WaitGroup
	nw := min(8, max(1, len(pf.Positions)))
	for wi := 0; wi < nw; wi++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for {
				idx := int(next.Add(1) - 1)
				if idx >= len(pf.Positions) {
					return
				}
				puz := pf.Positions[idx]
				var po puzzleOutcome
				switch puz.Type {
				case "scenario":
					po = evalScenarioPuzzle(ctx, puz, w, *sims, *redeals, *cpuct)
				case "replay":
					po = evalReplayPuzzle(ctx, *decksDir, puz, w, *sims, *judgeSims, *redeals, *cpuct, *belief > 0)
				default:
					po = puzzleOutcome{ID: puz.ID, Category: puz.Category, Source: puz.Source, Type: puz.Type, Error: "unknown type"}
				}
				outcomes[idx] = po
			}
		}()
	}
	wg.Wait()

	byCat := map[string][2]int{}
	for _, po := range outcomes {
		st := byCat[po.Category]
		st[1]++
		if po.Passed {
			st[0]++
		}
		byCat[po.Category] = st
	}

	totPass := 0
	for _, o := range outcomes {
		if o.Passed {
			totPass++
		}
	}
	catSummary := map[string]map[string]any{}
	for k, v := range byCat {
		catSummary[k] = map[string]any{
			"passed": v[0],
			"total":  v[1],
			"rate":   float64(v[0]) / float64(max(1, v[1])),
		}
	}
	rep := map[string]any{
		"net":         *netPath,
		"sims":        *sims,
		"n_puzzles":   len(outcomes),
		"passed":      totPass,
		"pass_rate":   float64(totPass) / float64(max(1, len(outcomes))),
		"by_category": catSummary,
		"results":     outcomes,
	}
	enc, _ := json.MarshalIndent(rep, "", "  ")
	if *outPath != "" {
		os.WriteFile(*outPath, append(enc, '\n'), 0o644)
	} else {
		stdout.Write(append(enc, '\n'))
	}
	return nil
}

func scenarioToMatchup(ctx *envContext, raw json.RawMessage) (*oracle.Scenario, *kop.Table, [2][]kop.CardID, *dirac.Start, error) {
	sc, err := oracle.ParseScenario(raw)
	if err != nil {
		return nil, nil, [2][]kop.CardID{}, nil, err
	}
	m, err := ctx.corp.ScenarioMatchup(sc, 0)
	if err != nil {
		return nil, nil, [2][]kop.CardID{}, nil, err
	}
	entries := func(cs []*cards.Card) []cardset.Entry {
		var out []cardset.Entry
		for _, c := range cs {
			nm := cardNameOf(c)
			ix := slices.IndexFunc(out, func(e cardset.Entry) bool { return e.Name == nm })
			if ix < 0 {
				out = append(out, cardset.Entry{Name: nm})
				ix = len(out) - 1
			}
			out[ix].Count++
		}
		return out
	}
	tbl, dA, dB, err := ctx.set.Matchup(entries(m.SeatDeck(0)), entries(m.SeatDeck(1)))
	if err != nil {
		return nil, nil, [2][]kop.CardID{}, nil, err
	}
	st, err := kernelStartFromSpec(m.Start)
	if err != nil {
		return nil, nil, [2][]kop.CardID{}, nil, err
	}
	dirac.Register(tbl)
	return sc, tbl, [2][]kop.CardID{dA, dB}, st, nil
}

func evalScenarioPuzzle(ctx *envContext, puz puzzleItem, w *neteval.Weights, sims, trials int, cpuct float64) puzzleOutcome {
	po := puzzleOutcome{ID: puz.ID, Category: puz.Category, Source: puz.Source, Type: puz.Type}
	sc, tbl, decks, st, err := scenarioToMatchup(ctx, puz.Scenario)
	if err != nil {
		po.Error = err.Error()
		return po
	}
	bm := &builtMatch{
		tbl:   tbl,
		dA:    decks[0],
		dB:    decks[1],
		facts: oracle.HBotFactsSet(ctx.corp.Reg, tbl, nil, ctx.set),
	}
	if w != nil {
		p, err := oracle.FeatPool(ctx.corp.Reg, tbl, nil)
		if err != nil {
			dirac.ReleaseTable(tbl)
			po.Error = err.Error()
			return po
		}
		bm.pool = p
	}
	defer bm.release()

	kcfg := dirac.LockstepConfig(dirac.SurfaceAutopay)
	kcfg.Mulligans = 0
	maxTurns := max(sc.MaxTurns, puz.MaxTurns)
	if maxTurns <= 0 {
		maxTurns = 4
	}
	trialsN := max(1, trials)
	wins := 0.0
	var s dirac.State
	var d dirac.Decision
	seedNext := uint64(1)
	for k := 0; k < trialsN; k++ {
		gseed := sc.GameSeed(seedNext)
		seedNext = gseed + 1
		s.InitNStart(bm.tbl, [dirac.MaxSeats][]kop.CardID{bm.dA, bm.dB}, 2, gseed, kcfg, st)
		candSeat := newSearchSeat(sims, cpuct, true, false, w != nil)
		oppSeat := newSearchSeat(100, cpuct, true, false, false)
		candSeat.bind(bm, w)
		oppSeat.bind(bm, nil)
		ss := seatSeeds(gseed)
		if puz.Seat == 0 {
			candSeat.newGame(ss[0])
			oppSeat.newGame(ss[1])
		} else {
			oppSeat.newGame(ss[0])
			candSeat.newGame(ss[1])
		}
		firstRecorded := false
		for step := 0; step < 3000 && s.Turn() <= sc.Turn+maxTurns; step++ {
			s.StepInto(&d)
			if d.Kind == dirac.DkNone {
				break
			}
			var act dirac.Action
			var res *search.Result
			if d.Player == puz.Seat {
				act, res = candSeat.pick(&s, &d)
				if k == 0 && !firstRecorded && res != nil {
					po.Action = describeActs(&s, bm.tbl, res.Acts[:res.NActs])
					firstRecorded = true
				}
			} else {
				act, _ = oppSeat.pick(&s, &d)
			}
			s.Apply(act)
		}
		over, win := s.Terminal()
		if over && s.StallReason() == dirac.StallNone && win == int8(puz.Seat) {
			wins += 1.0
		} else if !over || win < 0 {
			// Ongoing at turn cap counts as 0 for lethal/win scenarios; non-losing check can set min_win_rate accordingly
		}
	}
	wr := wins / float64(trialsN)
	po.Score = wr
	po.RefScore = puz.MinWinRate
	actOK := len(puz.ExpectedActionContains) == 0
	lowAct := strings.ToLower(po.Action)
	for _, want := range puz.ExpectedActionContains {
		if strings.Contains(lowAct, strings.ToLower(want)) {
			actOK = true
			break
		}
	}
	wrOK := puz.MinWinRate <= 0 || wr >= puz.MinWinRate
	po.Passed = actOK && wrOK
	return po
}

func evalReplayPuzzle(ctx *envContext, decksDir string, puz puzzleItem, w *neteval.Weights, sims, judgeSims, redeals int, cpuct float64, closedList bool) puzzleOutcome {
	po := puzzleOutcome{ID: puz.ID, Category: puz.Category, Source: puz.Source, Type: puz.Type}
	bm, err := ctx.buildMatch(decksDir, puz.Decks[0], puz.Decks[1], w != nil)
	if err != nil {
		po.Error = err.Error()
		return po
	}
	defer bm.release()

	cfg := dirac.LockstepConfig(dirac.SurfaceAutopay)
	cfg.Mulligans = 2
	var root dirac.State
	var d dirac.Decision
	root.Init(bm.tbl, bm.dA, bm.dB, puz.Seed, cfg)
	for _, a := range puz.Actions {
		root.StepInto(&d)
		if d.Kind == dirac.DkNone {
			po.Error = "ended during replay prefix"
			return po
		}
		root.Apply(dirac.Action(a))
	}
	root.StepInto(&d)
	if d.Kind == dirac.DkNone {
		po.Error = "terminal at puzzle decision"
		return po
	}

	candSeat := newSearchSeat(sims, cpuct, true, closedList, w != nil)
	candSeat.bind(bm, w)
	decSeed := splitmix(puz.Seed ^ uint64(len(puz.Actions)+1)*splitmixGamma)
	candSeat.newGame(decSeed)
	_, res := candSeat.pick(&root, &d)
	if res == nil {
		po.Error = "nil search result"
		return po
	}
	chosen := res.Acts[:res.NActs]
	po.Action = describeActs(&root, bm.tbl, chosen)

	best := make([]dirac.Action, len(puz.BestActs))
	for i, a := range puz.BestActs {
		best[i] = dirac.Action(a)
	}
	if len(best) > 0 && slices.Equal(chosen, best) {
		po.Score = 1.0
		po.RefScore = 1.0
		po.Passed = true
		return po
	}
	if len(puz.ExpectedActionContains) > 0 {
		lowAct := strings.ToLower(po.Action)
		for _, want := range puz.ExpectedActionContains {
			if strings.Contains(lowAct, strings.ToLower(want)) {
				po.Score = 1.0
				po.RefScore = 1.0
				po.Passed = true
				return po
			}
		}
	}
	if len(best) == 0 {
		po.Passed = false
		return po
	}

	// Adjudicate alternative line via CRN deep no-net continuation
	sumC, sumB := 0.0, 0.0
	for k := 0; k < redeals; k++ {
		rseed := splitmix(decSeed ^ uint64(k+1)*0x94d049bb133111eb)
		sumC += playContinuation(&root, bm, chosen, d.Player, rseed, judgeSims, cpuct, closedList)
		sumB += playContinuation(&root, bm, best, d.Player, rseed, judgeSims, cpuct, closedList)
	}
	wrC := sumC / float64(redeals)
	wrB := sumB / float64(redeals)
	tol := puz.Tolerance
	if tol <= 0 {
		tol = 0.08
	}
	po.Score = wrC
	po.RefScore = wrB
	po.Passed = wrC >= wrB-tol
	return po
}
