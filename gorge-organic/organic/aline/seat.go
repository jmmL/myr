// Package aline seats an a-line model (organic.Arena) at a gorged table on dirac: the browser arena's a3 bots.
//
// The host hands the seat a fork of the running game (host.GameSeat). The seat walks the pending decision one kernel
// step at a time (adapter.Game.Picks), lets the model pick each step from its own player's view (organic.ArenaGame:
// the training encoder, and a search that deals the opponent's hidden cards from the closed list), and answers with
// the folded intent, so the log, undo and replay see an ordinary answer.
package aline

import (
	"context"
	"errors"
	"fmt"
	"log"
	"os"
	"slices"
	"sync"
	"time"

	"github.com/adams-shaun/gorge/bots"
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/seat"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/organic"
)

// Served games mark the cards their choices show, as the bots' matches do (exp 193): a search with SeenWorlds keeps them.
func init() { adapter.NoteSeen = organic.NoteSeen }

// Switches are the engine's switches a bot's own seat plays with (bots.Info): the ones its network learned with.
type Switches struct{ AllOptions, KeepHand bool }

// Register adds a policy `name` playing arena's model with sims simulations per searched decision (0: raw policy).
func Register(name, label, desc string, arena *organic.Arena, sims int, sw Switches) {
	seatsMu.Lock()
	seats[name] = seatOf{arena: arena, sims: sims}
	seatsMu.Unlock()
	bots.Register(bots.Entry{
		Info: bots.Info{Name: name, Label: label, Description: desc, Tier: bots.Production,
			Formats: []string{"constructed"}, MaxSeats: 2, Caretaker: "bot", CardSet: arena.CardSet(),
			AllOptions: sw.AllOptions, KeepHand: sw.KeepHand},
		New: func(o bots.Options) (seat.Seat, error) {
			return &Seat{name: name, arena: arena, sims: sims, seed: o.Seed}, nil
		},
	})
}

// AfterMove, when set, runs after each answer (the web app checks its network there).
var AfterMove func()

// Seat is one a-line seat for one match.
type Seat struct {
	name  string
	arena *organic.Arena
	sims  int
	seed  uint64

	mu  sync.Mutex
	g   *organic.ArenaGame
	tbl *kop.Table
	n   int // decisions answered
	bad int // answers that fell back
}

// WantsPaymentActions: casts the floating pool cannot pay are posed as payment actions; the seat answers with them.
func (s *Seat) WantsPaymentActions() bool { return true }

// Decide is the plain seat path, with no game to search: the host takes it when the seat stands in as a human's
// caretaker (a think timeout, a server restart). It passes at priority, else gives the fewest options that validate.
func (s *Seat) Decide(_ context.Context, _ view.View, d decision.Decision) (decision.Intent, error) {
	for i, o := range d.Options {
		if o.Kind == "pass" {
			if in := (decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{i}}); d.Validate(in) == nil {
				return in, nil
			}
		}
	}
	for n := max(d.Min, 0); n <= d.Max && n <= len(d.Options); n++ {
		c := make([]int, n)
		for i := range c {
			c[i] = i
		}
		if in := (decision.Intent{Seq: d.Seq, Player: d.Player, Choices: c}); d.Validate(in) == nil {
			return in, nil
		}
	}
	if len(d.PaymentActions) > 0 && len(d.PaymentActions[0].Plans) > 0 {
		pa := d.PaymentActions[0]
		return decision.Intent{Seq: d.Seq, Player: d.Player,
			Payment: &decision.PaymentSelection{ActionID: pa.ID, Plan: pa.Plans[0]}}, nil
	}
	return decision.Intent{}, errors.New("aline: no plain answer validates")
}

// DecideGame answers d from g, a fork of the live game.
func (s *Seat) DecideGame(ctx context.Context, gg game.Game, d decision.Decision) (decision.Intent, error) {
	g, ok := gg.(*adapter.Game)
	if !ok {
		return decision.Intent{}, errors.New("aline: plays only at a dirac table")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if os.Getenv("ALINE_DEBUG") != "" {
		log.Printf("aline %s: DecideGame %s seq %d", s.name, d.Kind, d.Seq)
	}
	if s.g == nil || s.tbl != g.Table() {
		ag, err := s.arena.NewGame(g.Table(), s.sims, s.seed)
		if err != nil {
			return decision.Intent{}, err
		}
		s.g, s.tbl = ag, g.Table()
		if s.sims > 0 && !ag.Searched {
			log.Printf("aline %s: the game's table lacks the closed list's cards: playing the raw policy", s.name)
		}
	}
	s.n++
	began := time.Now()
	in, err := walk(g, &d, s.g.Pick)
	if AfterMove != nil {
		AfterMove()
	}
	if t := time.Since(began); t >= 100*time.Millisecond && os.Getenv("ALINE_TIMES") != "" {
		log.Printf("aline %s: decision %d (%s): %.2f s", s.name, s.n, d.Kind, t.Seconds())
	}
	if err == nil {
		err = g.Submit(in) // the fork is ours: a dry run of the answer
	}
	if err != nil {
		s.bad++
		log.Printf("aline %s: decision %d (%s): %v; falling back", s.name, s.n, d.Kind, err)
		return fallback(g, &d)
	}
	return in, nil
}

// walk answers d by pick's choice at each of its kernel steps.
func walk(g *adapter.Game, d *decision.Decision, pick func(*dirac.State, *dirac.Decision) (dirac.Action, error)) (decision.Intent, error) {
	multi := d.Min != 1 || d.Max != 1
	var chosen, rest []int
	closed := false
	for step := 0; ; step++ {
		if step > 4*len(d.Options)+8 {
			return decision.Intent{}, errors.New("the answer did not finish")
		}
		picks := g.Picks(chosen, closed, rest)
		if picks == nil {
			if step == 0 {
				return decision.Intent{}, errors.New("no kernel step to pick")
			}
			break
		}
		// The kernel can go straight on to the next decision's ask (which of two cards found goes where): the answer
		// is whole at the decision's maximum, unless it is waiting for its Done (as dirac/oracle's adapter side reads it).
		oneList := d.Kind != decision.KArrange && d.Kind != decision.KAttackers && d.Kind != decision.KBlockers
		if multi && oneList && !closed && len(chosen) >= d.Max && !(len(picks) == 1 && picks[0].Choice == adapter.PickDone) {
			break
		}
		st, kd := g.PickPosition()
		act, err := pick(st, kd)
		if err != nil {
			return decision.Intent{}, err
		}
		j := -1
		for i := 0; i < int(kd.N); i++ {
			if kd.Options[i] == act {
				j = i
				break
			}
		}
		if j < 0 || j >= len(picks) {
			return decision.Intent{}, errors.New("the pick is not on offer")
		}
		p := picks[j]
		switch {
		case p.Choice == adapter.PickDone:
			closed = true
		case p.Choice >= 0 && closed:
			rest = append(rest, p.Choice)
		case p.Choice >= 0:
			chosen = append(chosen, p.Choice)
		case p.Choice <= adapter.PickPaid:
			k := adapter.PickPaid - p.Choice
			if k >= len(d.PaymentActions) || len(d.PaymentActions[k].Plans) == 0 {
				return decision.Intent{}, fmt.Errorf("payment action %d is not offered", k)
			}
			pa := d.PaymentActions[k]
			return decision.Intent{Seq: d.Seq, Player: d.Player,
				Payment: &decision.PaymentSelection{ActionID: pa.ID, Plan: pa.Plans[0]}}, nil
		default:
			return decision.Intent{}, errors.New("a kernel step the decision has no option for")
		}
		if !multi {
			break
		}
	}
	in := decision.Intent{Seq: d.Seq, Player: d.Player, Choices: chosen}
	if len(rest) > 0 && d.Kind == decision.KArrange {
		for i := range d.Options { // the kernel implies the last card of the other pile
			if !slices.Contains(chosen, i) && !slices.Contains(rest, i) {
				rest = append(rest, i)
			}
		}
		in.Rest = rest
	}
	return in, nil
}

// fallback is the first answer the fork accepts: pass at priority, else the fewest options in offered order.
func fallback(g *adapter.Game, d *decision.Decision) (decision.Intent, error) {
	var tries [][]int
	for i, o := range d.Options {
		if o.Kind == "pass" {
			tries = append(tries, []int{i})
		}
	}
	for n := max(d.Min, 0); n <= d.Max && n <= len(d.Options); n++ {
		c := make([]int, n)
		for i := range c {
			c[i] = i
		}
		tries = append(tries, c)
	}
	for _, c := range tries {
		in := decision.Intent{Seq: d.Seq, Player: d.Player, Choices: c}
		if d.Validate(in) == nil && g.Submit(in) == nil {
			return in, nil
		}
	}
	return decision.Intent{}, errors.New("aline: no fallback answer is accepted")
}

// seats are the registered bots, for a lesson to be played on as the bot at the table would.
var (
	seatsMu sync.Mutex
	seats   = map[string]seatOf{}
)

type seatOf struct {
	arena *organic.Arena
	sims  int
}

// BotsOf is a registered bot in both seats of a new game (nil seats: no such bot).
func BotsOf(name string, seed uint64) (out [2]*Seat) {
	seatsMu.Lock()
	defer seatsMu.Unlock()
	if s, ok := seats[name]; ok {
		for i := range out {
			out[i] = &Seat{name: name, arena: s.arena, sims: s.sims, seed: seed}
		}
	}
	return
}
