package organic

// OppNet: a DraftZero-format network (.dzgw, e.g. the gym's g011) plays the
// seat the model does not, through dirac/search exactly as dplay's aznet seat
// does (dirac/cmd/dplay/az.go in gorge-up): hbot facts and the feat pool from
// gorge's corpus, a neteval.Net evaluator, SeatSearch with an action queue.
// OppSims 0 plays the network's raw policy (search.Options.PolicyOnly), else a
// PUCT search of OppSims simulations at OppCPUCT with RootLCB, as the gym's
// gates. The search is open-list (dplay -belief 0): its worlds re-deal the
// opponent's real hidden cards, which favours the network seat a little.
// OppBelief N > 0 makes it closed-list as the gym's gates (dplay -belief N):
// worlds deal the opponent's hidden cards from a list drawn among N train-split
// pool decks whose colours cover the opponent's seen cards, so the network
// seat never reads the opponent's hidden cards or deck list.
// Mulligans follow dplay's "lands" policy, as in the gates.

import (
	"fmt"
	"math/rand/v2"
	"path/filepath"
	"sort"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/feat"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/lab"
	"github.com/adams-shaun/gorge/dirac/neteval"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/dirac/search"
	"github.com/adams-shaun/gorge/dirac/search/hbot"
	"github.com/adams-shaun/gorge/dirac/search/mull"
)

// netShared is what every net seat reads: the corpus and the weights.
type netShared struct {
	corp *oracle.Corpus
	w    *neteval.Weights
	opts search.Options
}

func newNetShared(cfg Config, set cardset.Set) (*netShared, error) {
	dir, err := cardset.CorpusDir()
	if err != nil {
		return nil, err
	}
	corp, err := oracle.OpenKernelCorpus(dir, "", set.Names())
	if err != nil {
		return nil, err
	}
	w, err := neteval.LoadWeights(cfg.OppNet)
	if err != nil {
		return nil, err
	}
	opts := search.DefaultOptions()
	if cfg.OppSims > 0 {
		opts.Sims, opts.CPUCT, opts.RootLCB = cfg.OppSims, cfg.OppCPUCT, true
		if opts.CPUCT == 0 {
			opts.CPUCT = 0.5
		}
	} else {
		opts.PolicyOnly, opts.PolicyGreedy = true, cfg.OppGreedy
		opts.PriorTopK = search.MaxCands
	}
	ns := &netShared{corp: corp, w: w}
	opts.ClosedList = cfg.OppBelief > 0
	if err := opts.Validate(); err != nil {
		return nil, fmt.Errorf("organic: net seat options: %w", err)
	}
	ns.opts = opts
	return ns, nil
}

// beliefDecks is dplay's initAZ belief sample, for every searching seat's closed list: OppBelief train-split decks of
// OppBeliefPool (shuffled by OppBeliefSeed), skipping any with a card the set
// does not support. The decks are read from the pool's decks/ directory.
func beliefDecks(cfg Config, set cardset.Set) ([][]cardset.Entry, error) {
	rows, err := oracle.ReadPool(cfg.OppBeliefPool, "train")
	if err != nil {
		return nil, err
	}
	names := make([]string, 0, len(rows))
	for _, row := range rows {
		names = append(names, row.Name)
	}
	sort.Strings(names)
	seed := cfg.OppBeliefSeed
	if seed == 0 {
		seed = 7
	}
	rng := rand.New(rand.NewPCG(seed, 0x62656c))
	rng.Shuffle(len(names), func(i, j int) { names[i], names[j] = names[j], names[i] })
	supported := set.Supported()
	dir := filepath.Join(filepath.Dir(cfg.OppBeliefPool), "decks")
	var out [][]cardset.Entry
	for _, name := range names {
		if len(out) == cfg.OppBelief {
			break
		}
		d, err := lab.ReadDeck(filepath.Join(dir, name+".json"))
		if err != nil {
			return nil, err
		}
		ok := true
		for _, c := range d.Cards {
			if i, found := set.Lookup(c.Name); !found || !supported[i] {
				ok = false
				break
			}
		}
		if ok {
			out = append(out, d.Cards)
		}
	}
	if len(out) == 0 {
		return nil, fmt.Errorf("organic: no belief decks from %s", cfg.OppBeliefPool)
	}
	return out, nil
}

// netTable is a matchup's net-seat inputs.
type netTable struct {
	facts *hbot.Facts
	pool  *feat.Pool
}

func (ns *netShared) table(tbl *kop.Table, set cardset.Set) (*netTable, error) {
	pool, err := oracle.FeatPool(ns.corp.Reg, tbl, nil)
	if err != nil {
		return nil, err
	}
	return &netTable{facts: oracle.HBotFactsSet(ns.corp.Reg, tbl, nil, set), pool: pool}, nil
}

// netSeat is one slot's network seat.
type netSeat struct {
	sr    *search.Searcher
	st    search.SeatState
	queue []dirac.Action
	seed  uint64
	bound *netTable
	// the mulligan round ("lands"), served one bottomed card per ask
	work    mull.Work
	hand    []dirac.Obj
	cards   []mull.Card
	planFor int
	plan    []dirac.Obj
	// counters
	searched, fallbacks int
}

type placeholderNet struct{ search.HeuristicLeaf }

func (placeholderNet) HasPrior() bool { return true }

func newNetSeat(ns *netShared) *netSeat {
	return &netSeat{sr: search.NewSearcher(ns.opts, placeholderNet{}, nil),
		hand: make([]dirac.Obj, 0, dirac.MaxObj), cards: make([]mull.Card, 0, dirac.MaxObj)}
}

// newGame points the seat at its table and starts a game; seed is the seat's seed (dplay seatSeeds).
func (z *netSeat) newGame(ns *netShared, t *netTable, bel *search.Belief, seed uint64) {
	if z.bound != t {
		z.sr.Bot = hbot.New(t.facts)
		z.sr.Eval = neteval.New(ns.w, t.pool)
		z.bound = t
	}
	z.sr.Belief = bel
	z.st, z.queue, z.seed, z.planFor, z.plan = search.SeatState{}, z.queue[:0], seed, 0, z.plan[:0]
}

func (z *netSeat) pick(s *dirac.State, d *dirac.Decision) dirac.Action {
	if d.Kind == dirac.DkMulligan || d.Kind == dirac.DkChoose && d.Sub == dirac.ChBottom {
		return z.mulligan(s, d)
	}
	if a, ok := z.next(d); ok {
		return a
	}
	res := z.sr.SeatSearch(s, d, z.seed, &z.st)
	z.searched += res.Stats.Searched
	z.queue = append(z.queue[:0], res.Acts[:res.NActs]...)
	if a, ok := z.next(d); ok {
		return a
	}
	z.fallbacks++
	return d.Options[0]
}

func (z *netSeat) next(d *dirac.Decision) (dirac.Action, bool) {
	for len(z.queue) > 0 {
		a := z.queue[0]
		z.queue = z.queue[1:]
		for _, o := range d.Options[:d.N] {
			if o == a {
				return a, true
			}
		}
	}
	return 0, false
}

// mulligan is dplay's "lands" policy (dirac/cmd/dplay/mulligan.go).
func (z *netSeat) mulligan(s *dirac.State, d *dirac.Decision) dirac.Action {
	p := d.Player
	if d.Kind == dirac.DkMulligan {
		if d.N < 2 {
			return d.Options[0]
		}
		lands := z.handOf(s, p, func(dirac.Obj) bool { return true })
		if mull.KeepLands(lands, len(z.cards), s.Mulligans(p)) {
			return d.Options[0]
		}
		return d.Options[1]
	}
	if taken := s.Mulligans(p); z.planFor != taken {
		z.planFor = taken
		z.handOf(s, p, func(o dirac.Obj) bool {
			for _, a := range d.Options[:d.N] {
				if dirac.Obj(a.Source()) == o {
					return true
				}
			}
			return false
		})
		n := min(taken, int(d.N), len(z.cards))
		z.plan = z.plan[:0]
		for _, i := range mull.BottomToLands(z.cards, n, &z.work) {
			z.plan = append(z.plan, z.hand[i])
		}
	}
	if len(z.plan) > 0 {
		want := z.plan[0]
		z.plan = z.plan[1:]
		for _, a := range d.Options[:d.N] {
			if dirac.Obj(a.Source()) == want {
				return a
			}
		}
	}
	return d.Options[0]
}

func (z *netSeat) handOf(s *dirac.State, p uint8, keep func(dirac.Obj) bool) int {
	z.hand = s.FeatZoneList(p, kop.ZoneHand, z.hand[:0])
	kept := z.hand[:0]
	z.cards = z.cards[:0]
	lands := 0
	for _, o := range z.hand {
		if !keep(o) {
			continue
		}
		c := mull.CardOf(s.Table().Cards[s.ObjCard(o)])
		if c.Land {
			lands++
		}
		kept = append(kept, o)
		z.cards = append(z.cards, c)
	}
	z.hand = kept
	return lands
}
