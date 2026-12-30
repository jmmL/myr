// Package spellbench runs an a-line model against Spellbench's neutral v2 API.
package spellbench

import (
	"fmt"
	"math"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/server/spellbench/protocol"
)

// Bot is one stdio agent. Each game starts with a fresh seat and random stream.
type Bot struct {
	arena           *organic.Arena
	table           *kop.Table
	set             cardset.Set
	cards           map[string]kop.CardID
	game            *organic.ArenaGame
	seatName        string
	player, starter uint8
	own             []kop.CardID
	seed            uint64
	playouts        int
	world           dirac.State
	Stats           Stats
}

// Stats accounts for each type of decision returned to the host.
type Stats struct {
	Forced          int            `json:"forced"`
	Raw             int            `json:"raw"`
	Search          int            `json:"search"`
	SearchFallbacks map[string]int `json:"search_fallbacks,omitempty"`
	Simulations     int64          `json:"simulations"`
}

type evaluator struct {
	net     *organic.GoNet
	scratch organic.GoScratch
}

func (e *evaluator) Eval(r organic.Row, logits []float32) (float32, error) {
	value := e.net.ForwardDeck(&e.scratch, r.TokF, r.TokI, r.NTok, r.GloF, r.GloI, r.OptI, r.OptF, r.NOpt, r.DeckI, r.DeckN, logits)
	for _, logit := range logits {
		if math.IsNaN(float64(logit)) || math.IsInf(float64(logit), 0) {
			return 0, fmt.Errorf("non-finite policy logit")
		}
	}
	return value, nil
}

// New loads the model and the same Foundations table used by a-line inference.
func New(cfg organic.ArenaConfig) (*Bot, error) {
	net, err := organic.LoadGoNet(cfg.GoNet)
	if err != nil {
		return nil, err
	}
	arena, err := organic.NewArena(cfg, &evaluator{net: net})
	if err != nil {
		return nil, err
	}
	table := arena.Table()
	if net.C != len(table.Cards)+1 {
		return nil, fmt.Errorf("model has %d card rows, Foundations table needs %d", net.C, len(table.Cards)+1)
	}
	set, err := cardset.ByName("fdn")
	if err != nil {
		return nil, err
	}
	b := &Bot{arena: arena, table: table, set: set, cards: make(map[string]kop.CardID), playouts: cfg.Playout}
	for i := range table.Cards {
		name := table.CardName(kop.CardID(i))
		if _, ok := b.cards[name]; !ok {
			b.cards[name] = kop.CardID(i)
		}
	}
	return b, nil
}

// Start accepts only the player's own deck. It never receives an opponent list.
func (b *Bot) Start(name, startingSeat string, deck []protocol.DeckRow, seed uint64) error {
	player, ok := seat(name)
	starter, validStarter := seat(startingSeat)
	if !ok || !validStarter {
		return fmt.Errorf("a Foundations game needs two seats and a declared starting seat")
	}
	var own []kop.CardID
	for _, row := range deck {
		if row.Count == 0 || uint64(len(own))+uint64(row.Count) > dirac.MaxDeck {
			return fmt.Errorf("own deck exceeds supported size or contains a zero count")
		}
		for i := uint32(0); i < row.Count; i++ {
			own = append(own, b.card(&row.Name))
		}
	}
	if len(own) == 0 {
		return fmt.Errorf("missing own deck")
	}
	sims := 0
	if b.playouts > 0 {
		sims = 1
	}
	game, err := b.arena.NewGame(b.table, sims, seed)
	if err != nil {
		return err
	}
	if sims > 0 && !game.Searched {
		return fmt.Errorf("Foundations table is missing cards from the closed prior")
	}
	game.SetStartingPlayer(starter)
	game.SetOwnDeck(player, own) // exp 099: an observed position does not hold the seat's whole deck
	b.game, b.seatName, b.player, b.starter, b.seed, b.own = game, name, player, starter, seed, own
	b.Stats = Stats{SearchFallbacks: make(map[string]int)}
	return nil
}

// Choose always returns a candidate ID supplied by the host.
func (b *Bot) Choose(d *protocol.SeatDecision) (uint32, error) {
	if b.game == nil || d.ActingSeat != b.seatName || d.Observation.Viewer != b.seatName {
		return 0, fmt.Errorf("decision does not belong to the active game and seat")
	}
	if len(d.Candidates) == 1 {
		b.Stats.Forced++
		return d.Candidates[0].CandidateID, nil
	}
	p, err := b.position(d)
	if err != nil {
		return 0, err
	}
	if b.playouts > 0 {
		index, reason, err := b.search(p, d)
		if err != nil {
			return 0, err
		}
		if reason == "" {
			b.Stats.Search++
			return d.Candidates[index].CandidateID, nil
		}
		b.Stats.SearchFallbacks[reason]++
	}
	index, err := b.game.PickObserved(&p.board, &p.decision, p.cast,
		func(o dirac.Obj) kop.KwMask { return p.keywords[o] })
	if err != nil {
		return 0, err
	}
	b.Stats.Raw++
	return d.Candidates[index].CandidateID, nil
}
