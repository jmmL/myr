package organic

import (
	"fmt"
	"math"
	"sync"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/oracle"
)

// NetSeats plays a network's own choices, without search, in lockstep games
// (kfuzz -net): both seats sample from the network's policy, as self-play does.
type NetSeats struct {
	net  *GoNet
	cfg  ArenaConfig
	mu   sync.Mutex
	free []*Arena // arenas no game holds
}

// NewNetSeats loads the .orgw network path for cfg's card set (Set,
// CardsCompat, PlCtr; Deck is any deck file of the set).
func NewNetSeats(path string, cfg ArenaConfig) (*NetSeats, error) {
	net, err := LoadGoNet(path)
	if err != nil {
		return nil, err
	}
	n := &NetSeats{net: net, cfg: cfg}
	a, err := n.arena()
	if err != nil {
		return nil, err
	}
	n.free = append(n.free, a)
	return n, nil
}

type netRows struct {
	net *GoNet
	sc  GoScratch
}

func (e *netRows) Eval(r Row, logits []float32) (float32, error) {
	v := e.net.ForwardDeck(&e.sc, r.TokF, r.TokI, r.NTok, r.GloF, r.GloI, r.OptI, r.OptF, r.NOpt, r.DeckI, r.DeckN, logits)
	for _, x := range logits {
		if math.IsNaN(float64(x)) || math.IsInf(float64(x), 0) {
			return 0, fmt.Errorf("a logit is %v", x)
		}
	}
	return v, nil
}

func (n *NetSeats) arena() (*Arena, error) {
	n.mu.Lock()
	if k := len(n.free); k > 0 {
		a := n.free[k-1]
		n.free = n.free[:k-1]
		n.mu.Unlock()
		return a, nil
	}
	n.mu.Unlock()
	a, err := NewArena(n.cfg, &netRows{net: n.net})
	if err != nil {
		return nil, err
	}
	if n.net.C != len(a.Table().Cards)+1 {
		return nil, fmt.Errorf("the network has rows for %d cards and tokens, the card set %s holds %d: export it for this engine", n.net.C-1, a.CardSet(), len(a.Table().Cards))
	}
	return a, a.e.checkNetInputs(n.net, "the network", 0)
}

// Start is an oracle.ChooserFor. The game holds an arena until Close.
func (n *NetSeats) Start(tbl *kop.Table, seed uint64) (oracle.Chooser, error) {
	a, err := n.arena()
	if err != nil {
		return nil, err
	}
	g := &netGame{n: n, a: a}
	for p := range g.seat {
		if g.seat[p], err = a.NewGame(tbl, 0, splitmix(seed+uint64(p))); err != nil {
			return nil, err
		}
	}
	return g, nil
}

type netGame struct {
	n    *NetSeats
	a    *Arena
	seat [2]*ArenaGame
}

func (g *netGame) Pick(s *dirac.State, d *dirac.Decision) (dirac.Action, error) {
	if s.Decisions == 0 {
		// As self-play: input layout 1 reads seat 0 as the starter in every game (slot.starter).
		g.seat[0].sl.startPl, g.seat[1].sl.startPl = s.StartingPlayer(), s.StartingPlayer()
	}
	return g.seat[d.Player].Pick(s, d)
}

// Close gives the game's arena back.
func (g *netGame) Close() {
	g.n.mu.Lock()
	defer g.n.mu.Unlock()
	g.n.free = append(g.n.free, g.a)
}
