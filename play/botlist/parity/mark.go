package parity

import (
	"errors"
	"fmt"
	"math/rand/v2"
	"slices"
	"strconv"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

const (
	opening = 16 // asks compared from the start
	resumed = 14 // and from the saved game
	short   = 8  // in the games that show a switch
)

// Whole checks the recorded game to its end: the evaluator's play here must be the recorded one, and the server's the
// evaluator's. It returns the evaluator's asks with the move each is, and the server's answers with those before each ask.
func (b *Bot) Whole(g *Game, set cardset.Set) (whole []Ask, move, at []int, err error) {
	if whole, move, err = b.Evaluator(g, set, 0, 0); err != nil {
		return
	}
	for i, a := range whole {
		if move[i] >= len(g.Moves) || a.Pick != g.Moves[move[i]] {
			return nil, nil, nil, fmt.Errorf("choice %d of %d (turn %d): the evaluator's seat plays %d here, not the recorded move", i, len(whole), a.Turn, a.Pick)
		}
	}
	asks, at, answers, err := b.Server(g, 0, 0)
	if err != nil {
		return nil, nil, nil, err
	}
	if why := Compare(whole, asks); why != "" {
		return nil, nil, nil, fmt.Errorf("the whole game: %s", why)
	}
	g.Intents = answers
	return whole, move, at, nil
}

// Mark sets what is compared: of the recorded game (the first) the opening, and a saved game that goes on at an attack in
// the middle; and for each switch a saved game in which the bot's seat without it (the registered bot without[i]) is seen
// to be another bot. raw is the bot without search, which plays
// those games up to the save; without[i]+"raw" is the same bot without both.
func (b *Bot) Mark(f *File, set cardset.Set, raw *Bot, without []string, decks []string) error {
	g := &f.Games[0]
	whole, move, at, err := b.Whole(g, set)
	if err != nil {
		return err
	}
	k := slices.IndexFunc(whole, func(a Ask) bool { return a.Kind == uint8(dirac.DkAttackers) && a.Turn >= 5 && len(a.Menu) >= 3 })
	if k < 1 || at[k] == at[k-1] || len(whole)-k < resumed {
		return errors.New("no attack with a choice from turn 5 on: record another game")
	}
	mid, _, err := b.Evaluator(g, set, move[k], resumed)
	if err != nil {
		return err
	}
	g.Intents = g.Intents[:at[k]]
	g.Parts = []Part{{Name: "a new game", Asks: whole[:opening]}, {Name: "a saved game", From: at[k], Asks: mid}}
	f.Games = f.Games[:1]
	for i, name := range without {
		sw, err := b.shows(set, raw, name, decks, uint64(i+1)<<32)
		if err != nil {
			return err
		}
		f.Games = append(f.Games, sw)
	}
	return nil
}

// shows finds a saved game after which the bot called name, which lacks a switch, is offered something else.
func (b *Bot) shows(set cardset.Set, raw *Bot, name string, decks []string, seed uint64) (Game, error) {
	r := rand.New(rand.NewPCG(seed, 1))
	for range 200 {
		seed++
		g := Game{Decks: [2]string{decks[r.IntN(len(decks))], decks[r.IntN(len(decks))]}, TableSeed: strconv.FormatUint(seed, 10)}
		asks, at, answers, err := raw.Server(&g, 0, 0)
		if err != nil || len(answers) == 0 { // stopped, or over at once
			continue
		}
		same, move, moves, err := raw.evaluator(&g, set, 0, 0)
		if err != nil {
			return g, err
		}
		if why := Compare(same, asks); why != "" {
			return g, fmt.Errorf("without search, decks %v, seed %s: %s", g.Decks, g.TableSeed, why)
		}
		g.Moves, g.Intents = moves, answers
		other := *raw
		other.Name = name + "raw"
		lacks, _, _, err := other.Server(&g, 0, 0)
		if err != nil {
			continue
		}
		k := 0
		for k < len(asks) && k < len(lacks) && slices.Equal(asks[k].Menu, lacks[k].Menu) && asks[k].Pick == lacks[k].Pick {
			k++
		}
		if k -= 2; k < 10 || k+short > len(asks) || at[k] == at[k-1] || at[k] >= len(answers) {
			continue
		}
		want, _, err := b.Evaluator(&g, set, move[k], short)
		if err != nil {
			return g, err
		}
		g.Intents = g.Intents[:at[k]]
		p := Part{Name: "a saved game that shows " + name, From: at[k], Asks: want}
		other.Name = name
		if len(want) < short || other.part(&g, p) == "" {
			continue
		}
		if why := b.part(&g, p); why != "" {
			return g, fmt.Errorf("decks %v, seed %s: %s", g.Decks, g.TableSeed, why)
		}
		g.Parts, g.Moves = []Part{p}, nil
		return g, nil
	}
	return Game{}, fmt.Errorf("no game shows %s", name)
}
