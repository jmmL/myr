// Package parity checks that Battlesphere's bot is the bot that was measured: a game recorded with the evaluator
// (record.py: the bot against itself, both seats searching) is played again by the game server, and every menu and every
// choice must be the same, and the search behind it as long. A part of it starts from a saved game. Both versions of Battlesphere run it, on the bot as
// they load it: play/aline's test on this machine, play/webapp's program in the browser.
package parity

import (
	"context"
	"errors"
	"fmt"
	"path/filepath"
	"slices"
	"strconv"
	"sync"
	"time"

	"github.com/adams-shaun/gorge/bots"
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/seat"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/server/host"
)

// Ask is one choice the engine offered: the engine's options in order, and the one played. Asks with one option are left out.
// Work is how many positions the searches have looked at since the part began: a changed setting shows there long before it
// changes a choice. The server knows it only at the last ask of each answer (-1 at the others).
type Ask struct {
	Player, Kind uint8
	Turn         uint16
	Menu         []dirac.Action
	Pick         dirac.Action
	Work         int64
}

// Part is a stretch of a game to compare. From is how many answers of the game are played in first, as the server does
// with a saved game (0: a new game). Asks is what the evaluator was offered and chose from there on: its seats start
// there too, as a resumed game's do, so the worlds they imagine are the same.
type Part struct {
	Name string
	From int
	Asks []Ask
}

// Game is a game: its decks, seed and moves (from record.py), and what Mark adds (Intents, Parts).
type Game struct {
	Decks     [2]string         `json:"decks"` // the two seats' lobby decks
	TableSeed string            `json:"table_seed"`
	Moves     []dirac.Action    `json:"moves"`
	Intents   []decision.Intent `json:"intents,omitempty"` // the game's answers as a saved game holds them
	Parts     []Part            `json:"parts,omitempty"`
}

// File is a card set's games: the recorded one, and games found by Mark that show a switch of the bot's seat.
type File struct {
	Set   string `json:"set"`
	Games []Game `json:"games"`
}

func (g *Game) table() uint64 {
	n, err := strconv.ParseUint(g.TableSeed, 10, 64)
	if err != nil {
		panic(err)
	}
	return n
}

// seatSeed is the seed that gives an arena seat the search worlds the evaluator gives seat p of the game with this seed
// (organic's runSlot and Arena.NewGame).
func seatSeed(game uint64, p int) uint64 {
	return game ^ uint64(p+1)*0x9e3779b97f4a7c15 ^ 0x5bd1e995
}

// Bot is a bot as a version of Battlesphere has loaded it.
type Bot struct {
	Name  string // registered (bots.Register)
	Arena *organic.Arena
	Sims  int
	Cards *cards.Registry
	Decks string // the folder of the lobby decks
}

func (b *Bot) deck(name string) ([]*cards.Card, []cardset.Entry, error) {
	f, cs, err := deck.Load(b.Cards, filepath.Join(b.Decks, name+".json"))
	if err != nil {
		return nil, nil, err
	}
	var es []cardset.Entry
	for _, c := range f.Cards {
		es = append(es, cardset.Entry{Name: c.Name, Count: c.Count})
	}
	return cs, es, nil
}

// Evaluator plays the game as the evaluator does, from its move `from` on, for n asks (0: to the end): its engine
// settings, its card table, and seats that start at that move. at is the move each ask is.
func (b *Bot) Evaluator(g *Game, set cardset.Set, from, n int) (asks []Ask, at []int, err error) {
	asks, at, _, err = b.evaluator(g, set, from, n)
	return
}

func (b *Bot) evaluator(g *Game, set cardset.Set, from, n int) (asks []Ask, at []int, moves []dirac.Action, err error) {
	var lists [][]cardset.Entry
	for _, d := range g.Decks {
		_, es, err := b.deck(d)
		if err != nil {
			return nil, nil, nil, err
		}
		lists = append(lists, es)
	}
	tbl, ids, err := set.MatchupN(append(lists, b.Arena.Belief()...))
	if err != nil {
		return nil, nil, nil, err
	}
	dirac.Register(tbl)
	defer dirac.ReleaseTable(tbl)
	cfg := dirac.PlayConfig()
	cfg.AutoTrample, cfg.Mulligans, cfg.OfferAll, cfg.KeepHand = true, 2, 3, 3
	// The one known difference: the server's engine asks for the order of the cards a scry or surveil puts away, in the
	// bot's imagined games too, and the evaluator's never does. Arena.Pick should clear that, as it does the person's
	// settings; until then the searches' work is counted with it (it moved no choice of the two recorded games).
	cfg.ArrangeRestOrder = true
	seed := host.MatchSeed(g.table(), 1)
	var s dirac.State
	var d dirac.Decision
	s.InitN(tbl, [dirac.MaxSeats][]dirac.CardID{ids[0], ids[1]}, 2, seed, cfg)
	var seats [2]*organic.ArenaGame
	began := work()
	for k := 0; n == 0 || len(asks) < n; k++ {
		s.StepInto(&d)
		if d.Kind == dirac.DkNone {
			return asks, at, moves, nil
		}
		organic.NoteSeen(&s, &d)
		if k < from {
			s.Apply(g.Moves[k])
			moves = append(moves, g.Moves[k])
			continue
		}
		p := d.Player
		if seats[p] == nil {
			if seats[p], err = b.Arena.NewGame(tbl, b.Sims, seatSeed(seed, int(p))); err != nil {
				return nil, nil, nil, err
			}
			if b.Sims > 0 && !seats[p].Searched {
				return nil, nil, nil, errors.New("the evaluator's seat does not search")
			}
		}
		a, err := seats[p].Pick(&s, &d)
		if err != nil {
			return nil, nil, nil, err
		}
		if d.N > 1 {
			asks, at = append(asks, ask(&s, &d, a)), append(at, k)
			asks[len(asks)-1].Work = work() - began
		}
		s.Apply(a)
		moves = append(moves, a)
	}
	return asks, at, moves, nil
}

func ask(s *dirac.State, d *dirac.Decision, a dirac.Action) Ask {
	return Ask{Player: d.Player, Kind: uint8(d.Kind), Turn: uint16(s.Turn()), Menu: slices.Clone(d.Options[:d.N]), Pick: a, Work: -1}
}

// work is how many imagined positions every search of this program has looked at (organic's counters, which must be on).
func work() (n int64) {
	for _, site := range organic.Prof254Snapshot()["prep"].(map[string]any) {
		n += site.(map[string]any)["imagined_decisions"].(int64)
	}
	return
}

// Server plays the game on the game server that Battlesphere runs, with the bot in both seats, from the saved game that
// holds the first `from` answers, for n asks (0: to the end). at is the number of answers given before each ask, and
// saved the answers the server keeps for the last position.
func (b *Bot) Server(g *Game, from, n int) (asks []Ask, at []int, saved []decision.Intent, err error) {
	table := g.table()
	eng, err := adapter.New([]string{b.Arena.CardSet()}, b.Cards, dirac.SurfacePlay)
	if err != nil {
		return nil, nil, nil, err
	}
	// The program's own server uses the same hooks for the games of people: they go back when this is done.
	defer func(resume func(uint64) []decision.Intent, save func(uint64, []decision.Intent), legacy, plain func(uint64) bool) {
		host.ResumeIntents, host.SaveIntents, host.ResumeLegacy, host.ResumePlain = resume, save, legacy, plain
	}(host.ResumeIntents, host.SaveIntents, host.ResumeLegacy, host.ResumePlain)
	host.ResumeLegacy, host.ResumePlain = nil, nil
	host.ResumeIntents = func(uint64) []decision.Intent { return g.Intents[:from] }
	host.SaveIntents = func(_ uint64, ins []decision.Intent) {
		if ins != nil {
			saved = slices.Clone(ins)
		}
	}
	log := &asked{began: work(), n: n, given: from, done: make(chan struct{})}
	seed := host.MatchSeed(table, 1)
	r, err := host.New(host.Options{
		LoadDeck: func(name string) (host.Deck, error) {
			cs, _, err := b.deck(name)
			return host.Deck{Name: name, Cards: cs}, err
		},
		Tokens: b.Cards.Tokens, NameUniverse: b.Cards.Universe(), Engines: map[string]game.Engine{eng.Name(): eng},
		Sleep: func(time.Duration, <-chan struct{}) {}, MaxDecisionsPerTurn: host.DefaultMaxDecisionsPerTurn, HumanKeepBest: true,
		Seats: func(names []string, got uint64) []seat.Seat {
			out := make([]seat.Seat, len(names))
			for p := range out {
				s, err := bots.New(b.Name, bots.Options{Seed: seatSeed(got, p)})
				if err != nil {
					panic(err)
				}
				out[p] = &watched{Seat: s, log: log}
			}
			return out
		}})
	if err != nil {
		return nil, nil, nil, err
	}
	// The server gives seat i of its first game deck i+1.
	if err := r.AddTable(host.TableConfig{ID: "parity", Seats: 2, Decks: []string{g.Decks[1], g.Decks[0]}, Seed: table, Engine: eng.Name(),
		BotPolicy: b.Name, Mulligans: 2, Spectator: view.Omniscient}); err != nil {
		r.Close()
		return nil, nil, nil, err
	}
	if err := r.Start("parity"); err != nil {
		r.Close()
		return nil, nil, nil, err
	}
	over := make(chan struct{})
	go func() { r.Wait("parity"); close(over) }()
	select {
	case <-log.done:
	case <-over:
		if ms, err := r.Matches("parity"); err != nil || len(ms) != 1 || ms[0].Seed != seed {
			log.fail(fmt.Errorf("the server did not play the game with seed %d: %v, %v", seed, ms, err))
		}
	}
	r.Close()
	log.Lock()
	defer log.Unlock()
	return log.asks, log.at, saved, log.err
}

// asked collects what the server's seats were offered and chose.
type asked struct {
	sync.Mutex
	asks  []Ask
	at    []int
	began int64
	n     int
	given int
	err   error
	ended bool
	done  chan struct{}
}

func (l *asked) fail(err error) {
	l.Lock()
	defer l.Unlock()
	if l.err == nil {
		l.err = err
	}
}

// watched is a bot's seat whose engine steps are written down.
type watched struct {
	seat.Seat
	log *asked
}

// WantsPaymentActions is the bot's own answer (organic/aline).
func (w *watched) WantsPaymentActions() bool {
	x, ok := w.Seat.(interface{ WantsPaymentActions() bool })
	return ok && x.WantsPaymentActions()
}

func (w *watched) DecideGame(ctx context.Context, gg game.Game, d decision.Decision) (decision.Intent, error) {
	l := w.log
	if l.ended {
		<-ctx.Done()
		return decision.Intent{}, ctx.Err()
	}
	before := gg.(*adapter.Game).Fork().(*adapter.Game)
	in, err := w.Seat.(host.GameSeat).DecideGame(ctx, gg, d)
	if err != nil {
		l.fail(err)
		return in, err
	}
	asks, err := steps(before, &d, in)
	if err != nil {
		l.fail(fmt.Errorf("answer %d (%s): %w", l.given, d.Kind, err))
	}
	l.Lock()
	if len(asks) > 0 {
		asks[len(asks)-1].Work = work() - l.began
	}
	for _, a := range asks {
		if l.n == 0 || len(l.asks) < l.n {
			l.asks, l.at = append(l.asks, a), append(l.at, l.given)
		}
	}
	l.given++
	if l.ended = l.n > 0 && len(l.asks) >= l.n || l.err != nil; l.ended {
		close(l.done)
	}
	l.Unlock()
	return in, nil
}

// steps is the engine's asks behind one answer: the server folds the engine's steps into one question.
func steps(g *adapter.Game, d *decision.Decision, in decision.Intent) (out []Ask, err error) {
	next := func(chosen []int, closed bool, rest []int, want int) error {
		picks := g.Picks(chosen, closed, rest)
		if picks == nil {
			return fmt.Errorf("no engine step for choice %d", want)
		}
		s, kd := g.PickPosition()
		for i, p := range picks {
			if p.Choice == want {
				if kd.N > 1 {
					out = append(out, ask(s, kd, kd.Options[i]))
				}
				return nil
			}
		}
		return fmt.Errorf("choice %d is not among the engine's %d options", want, len(picks))
	}
	if in.Payment != nil {
		k := slices.IndexFunc(d.PaymentActions, func(a decision.PaymentAction) bool { return a.ID == in.Payment.ActionID })
		return out, next(nil, false, nil, adapter.PickPaid-k)
	}
	for i, c := range in.Choices {
		if err := next(in.Choices[:i], false, nil, c); err != nil {
			return out, err
		}
	}
	if d.Min == 1 && d.Max == 1 {
		return out, nil
	}
	if picks := g.Picks(in.Choices, false, nil); picks != nil { // the answer needs its Done
		oneList := d.Kind != decision.KArrange && d.Kind != decision.KAttackers && d.Kind != decision.KBlockers
		if oneList && len(in.Choices) >= d.Max && !(len(picks) == 1 && picks[0].Choice == adapter.PickDone) {
			return out, nil // the engine has gone on to the next question, whose Done it isn't (as organic/aline's walk reads it)
		}
		if err := next(in.Choices, false, nil, adapter.PickDone); err != nil {
			if len(in.Choices) >= d.Max {
				return out, nil // the engine has gone on to the next question
			}
			return out, err
		}
		for i := range max(len(in.Rest)-1, 0) {
			if err := next(in.Choices, true, in.Rest[:i], in.Rest[i]); err != nil {
				return out, err
			}
		}
	}
	return out, nil
}

// Compare names the first place where the server's asks are not the evaluator's ("" when there is none).
func Compare(want, got []Ask) string {
	for i, w := range want {
		if i >= len(got) {
			return fmt.Sprintf("the server's game stopped after %d of %d choices", len(got), len(want))
		}
		switch g := got[i]; {
		case w.Player != g.Player || w.Kind != g.Kind || w.Turn != g.Turn:
			return fmt.Sprintf("choice %d: the evaluator asks player %d (kind %d, turn %d), the server player %d (kind %d, turn %d)", i, w.Player, w.Kind, w.Turn, g.Player, g.Kind, g.Turn)
		case !slices.Equal(w.Menu, g.Menu):
			return fmt.Sprintf("choice %d (player %d, kind %d, turn %d): the menus differ: the evaluator offers %v, the server %v", i, w.Player, w.Kind, w.Turn, w.Menu, g.Menu)
		case w.Pick != g.Pick:
			return fmt.Sprintf("choice %d (player %d, kind %d, turn %d): the evaluator plays %d, the server %d, of %v", i, w.Player, w.Kind, w.Turn, w.Pick, g.Pick, w.Menu)
		case g.Work >= 0 && w.Work != g.Work:
			return fmt.Sprintf("choice %d (player %d, kind %d, turn %d): the same move, but the evaluator's searches had looked at %d positions, the server's at %d: a setting of the search differs", i, w.Player, w.Kind, w.Turn, w.Work, g.Work)
		}
	}
	if len(got) > len(want) {
		return fmt.Sprintf("the server's game goes on after the evaluator's %d choices", len(want))
	}
	return ""
}

// Check plays every part on the server and returns one line a part; err holds those that differ.
func (b *Bot) Check(f *File) (lines []string, err error) {
	for i := range f.Games {
		for _, p := range f.Games[i].Parts {
			t := time.Now()
			why := b.part(&f.Games[i], p)
			if why != "" {
				why = fmt.Sprintf("%s, %s: %s", f.Set, p.Name, why)
				lines, err = append(lines, why), errors.Join(err, errors.New(why))
				continue
			}
			lines = append(lines, fmt.Sprintf("%s, %s: %d menus, choices and searches as in the evaluator (%.1f s)", f.Set, p.Name, len(p.Asks), time.Since(t).Seconds()))
		}
	}
	if len(lines) == 0 {
		return nil, fmt.Errorf("%s: no recorded choices to compare", f.Set)
	}
	return lines, err
}

func (b *Bot) part(g *Game, p Part) string {
	got, _, _, err := b.Server(g, p.From, len(p.Asks))
	if err != nil {
		return err.Error()
	}
	return Compare(p.Asks, got)
}
