//go:build exp297

package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"battlesphere/botlist"
	"battlesphere/botlist/parity"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/organic/aline"
)

// TestParity: the bots of play/battlesphere.json, as this program loads them, are offered and choose on the game server
// what the evaluator was offered and chose in the recorded games of play/parity, from the start and from a saved game.
//
//	PARITY=mark  first writes into those files what is compared (after record.py): the whole game must agree for that
//	PARITY=full  also compares the whole games (minutes)
//	SET          fdn or mh3: only that one
//
// ORGANIC_GONET=cloop is the exact arithmetic the games were recorded with; the test sets it.
func TestParity(t *testing.T) {
	how := os.Getenv("PARITY")
	if os.Getenv("ORGANIC_GONET") != "cloop" {
		t.Fatal("run with ORGANIC_GONET=cloop")
	}
	var err error
	if root, err = filepath.Abs(data()); err != nil {
		t.Fatal(err)
	}
	_, specs, err := botlist.Read("../battlesphere.json")
	if err != nil {
		t.Fatal(err)
	}
	reg, err := cards.SharedCorpus(filepath.Join(root, "gorge-organic/.cards"))
	if err != nil {
		t.Fatal(err)
	}
	for i, side := range []string{"fdn", "mh3"} {
		if only := os.Getenv("SET"); only != "" && only != side {
			continue
		}
		file := "../parity/" + side + ".json"
		var g parity.File
		b, err := os.ReadFile(file)
		if err == nil {
			err = json.Unmarshal(b, &g)
		}
		if err != nil {
			t.Fatal(err)
		}
		s := specs[i]
		organic.SetProf254(true) // counts the positions the searches look at
		_, _, arenas := load([]botlist.Spec{s}, nil, s.Belief, nil)
		bot := parity.Bot{Name: s.Name, Arena: arenas[s.Name], Cards: reg, Decks: "../decks-aline", Sims: s.Sims}
		if how == "mark" || how == "full" {
			set, err := cardset.ByName(s.Set)
			if err != nil {
				t.Fatal(err)
			}
			if how == "full" {
				if _, _, _, err := bot.Whole(&g.Games[0], set); err != nil {
					t.Errorf("%s: %v", side, err)
				}
			} else {
				mark(t, s, &bot, &g, set)
				b, err := json.Marshal(g)
				if err == nil {
					err = os.WriteFile(file, append(b, '\n'), 0o644)
				}
				if err != nil {
					t.Fatal(err)
				}
			}
		}
		lines, err := bot.Check(&g)
		for _, l := range lines {
			t.Log(l)
		}
		if err != nil {
			t.Error("not the bot that was measured")
		}
		if len(g.Games) != 2+i || !holds(g, dirac.DkAttackers) || !holds(g, dirac.DkMulligan) {
			t.Error("the parts must hold an opening, a combat and what shows the switches of the bot's seat")
		}
	}
}

// mark registers the bot without search, and without each switch of its seat, to find the games that show them.
func mark(t *testing.T, s botlist.Spec, bot *parity.Bot, g *parity.File, set cardset.Set) {
	quick := noSearch(t, s, bot.Arena)
	var without []string
	for name, sw := range map[string]aline.Switches{"": {AllOptions: true, KeepHand: true}, "no-alloptions": {KeepHand: true}, "no-keephand": {AllOptions: true}} {
		if name != "" {
			without = append(without, name)
			aline.Register(name, name, "", bot.Arena, bot.Sims, sw)
		}
		aline.Register(name+"raw", name, "", quick, 0, sw)
	}
	slices.Sort(without)
	if g.Set == "fdn" { // no Foundations lobby deck can show all_options: 150 games with and without it were the same
		without = []string{"no-keephand"}
	}
	raw := *bot
	raw.Name, raw.Arena, raw.Sims = "raw", quick, 0
	prefix := map[string]string{"fdn": "FDN", "mh3": "MH3"}[g.Set]
	var decks []string
	files, _ := filepath.Glob(bot.Decks + "/*.json")
	for _, f := range files {
		if name := strings.TrimSuffix(filepath.Base(f), ".json"); strings.Contains(name, prefix) {
			decks = append(decks, name)
		}
	}
	if err := bot.Mark(g, set, &raw, without, decks); err != nil {
		t.Fatalf("%s: %v", g.Set, err)
	}
}

// noSearch is bot s without its search, sharing its arena's cards: for games played quickly to a position.
func noSearch(t *testing.T, s botlist.Spec, like *organic.Arena) *organic.Arena {
	ac, err := s.Config(root)
	if err != nil {
		t.Fatal(err)
	}
	net, err := organic.LoadGoNet(ac.GoNet)
	if err != nil {
		t.Fatal(err)
	}
	ar, err := organic.NewArena(organic.ArenaConfig{Deck: ac.Deck, Belief: ac.Belief, BeliefPool: ac.BeliefPool, Set: ac.Set, CardsCompat: ac.CardsCompat,
		PlCtr: ac.PlCtr, PartialBelief: ac.PartialBelief, CardsDir: ac.CardsDir, GoNet: ac.GoNet, OpenRule: ac.OpenRule, BottomRule: ac.BottomRule,
		Greedy: true, Like: like}, &goEval{n: net})
	if err != nil {
		t.Fatal(err)
	}
	return ar
}

func holds(f parity.File, k dirac.DecisionKind) bool {
	for _, g := range f.Games {
		for _, p := range g.Parts {
			for _, a := range p.Asks {
				if a.Kind == uint8(k) {
					return true
				}
			}
		}
	}
	return false
}
