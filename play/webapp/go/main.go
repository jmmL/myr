//go:build js && wasm

// Command webapp is Battlesphere as a web page: gorged and one a-line bot, compiled to WebAssembly and run in a browser
// worker. The page's requests reach gorged over an in-memory connection (bridge.go); nothing leaves the device.
// The bot is the one play/battlesphere.json gives for the card set, as on the Mac (play/botlist), with the network answered in Go
// instead of a Python child process.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"os"
	"syscall/js"
	"time"

	"battlesphere/botlist"

	_ "github.com/adams-shaun/gorge/bots/all"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/organic/aline"
	"github.com/adams-shaun/gorge/organic/tutor"
	"github.com/adams-shaun/gorge/server/gorged"
)

// config is globalThis.gorgeConfig, set by the worker before the program starts.
type config struct {
	Set         string // "fdn" or "mh3"
	TimeLimitMs int    // most time a searched move may take; 0: no limit (the measured bot)
	Build       string // names the program and data files, so that two engines know they are the same
	Moves       int    // the speed test's length (0: the usual one)
	Helper      bool   // this is the second engine (helper.go): no game server, only the main engine's imagined games
}

// goEval answers Battlesphere's one-row asks with the Go copy of the network.
type goEval struct {
	n  *organic.GoNet
	sc organic.GoScratch
}

func (g *goEval) Eval(r organic.Row, logits []float32) (float32, error) {
	return g.n.ForwardDeck(&g.sc, r.TokF, r.TokI, r.NTok, r.GloF, r.GloI, r.OptI, r.OptF, r.NOpt, r.DeckI, r.DeckN, logits), nil
}

// helper is the main engine's side of the second engine; it does nothing until the page starts one.
var helper *organic.Helper

func main() {
	var cfg config
	if err := json.Unmarshal([]byte(js.Global().Get("gorgeConfig").String()), &cfg); err != nil {
		fail(err)
	}
	server, bot, err := theBot(cfg.Set)
	if err != nil {
		fail(err)
	}
	ac, err := bot.Config("/bot")
	if err != nil {
		fail(err)
	}
	ac.CardsDir, ac.GoThreads = "/cards", 1
	if cfg.Helper {
		ac.PlayoutRows = 64 // half a round at most (16 moves, 4 worlds); each row is memory
	}
	organic.WebTimeLimit = time.Duration(cfg.TimeLimitMs) * time.Millisecond

	status("Loading the bot")
	net, err := organic.LoadGoNet(ac.GoNet)
	if err != nil {
		fail(err)
	}
	startCheck(net, !cfg.Helper)
	if os.Getenv("CHECK_RECORD") == "1" {
		organic.RecordRow = record
	}
	aline.AfterMove = moveCheck
	ar, err := organic.NewArena(ac, &goEval{n: net})
	if err != nil {
		fail(err)
	}
	if cfg.Helper {
		fail(serveHelper(ar, cfg.Build))
	}
	helper = useHelper(ar, cfg.Build)
	bel := ar.Belief()
	if ac.PartialBelief {
		bel = fitting(bel)
	}
	// A game's card table must hold every card the search may deal. It is built from the set of card names, so one
	// list of them all gives the same table as the decks themselves and saves reading 28,000 decks at every check
	// (80 s of start-up in a browser).
	all := union(bel)
	adapter.ExtraDecks = all
	adapter.ExtraDecksBySet = map[string][][]cardset.Entry{ac.Set: all}
	if cfg.Moves > 0 {
		counted = cfg.Moves
	}
	aline.Register(bot.Name, bot.Label, bot.Label+" with search", ar, bot.Sims, aline.Switches{AllOptions: bot.AllOptions, KeepHand: bot.KeepHand})
	offerBench(bot.Name, ac.Set)
	offerParity(ar, bot)
	teach := ac
	teach.Like = ar
	lessons := tutor.New(map[string]func() (*organic.Arena, error){bot.Name: func() (*organic.Arena, error) { return tutor.TeachArena(teach) }})
	lessons.Light = true
	lessons.Idle = 24 * time.Hour // the page says when it leaves, and a phone's page can sleep for long
	offerLessonTest(lessons, bot.Name, ac.Set)

	status("Starting the game server")
	ln := newPipeListener()
	// What only this version sets: one card set and bot at a time, no limits meant for strangers, folders in memory.
	args := append(server, "-dirac-sets", ac.Set, "-bot-policy", bot.Name, "-bot-policies", bot.Name, "-feedback", "", "-rate-limit", "0",
		"-max-on-demand-tables", "2", "-pace", "250ms", "-cards", "/cards", "-dir", "/data", "-decks", "/decks",
		"-art-dir", "/tmp/art", "-site-name", "Battlesphere")
	done := make(chan error, 1)
	keepGames()
	go func() { done <- gorged.Serve(context.Background(), args, ln, gorged.Extensions{Lessons: lessons}) }()
	bridge(ln)
	log.Print("webapp: bridge ready")
	js.Global().Call("gorgeReady")
	fail(<-done)
}

// theBot is the chosen card set's bot, from the part of play/battlesphere.json that pack.py puts in its bundle.
func theBot(set string) ([]string, botlist.Spec, error) {
	server, l, err := botlist.Read("/bot/battlesphere.json")
	if err != nil {
		return nil, botlist.Spec{}, err
	}
	if len(l) != 1 {
		return nil, botlist.Spec{}, fmt.Errorf("%d bots for %q", len(l), set)
	}
	return server, l[0], nil
}

// fitting is the part of MH3's closed list that one card table holds, from the indices worked out at build time (the
// search for them takes about a minute natively).
func fitting(bel [][]cardset.Entry) [][]cardset.Entry {
	var idx []int
	b, err := os.ReadFile("/bot/fitting.json")
	if err == nil {
		err = json.Unmarshal(b, &idx)
	}
	if err != nil {
		fail(err)
	}
	out := make([][]cardset.Entry, 0, len(idx))
	for _, i := range idx {
		out = append(out, bel[i])
	}
	return out
}

func union(decks [][]cardset.Entry) [][]cardset.Entry {
	seen := map[string]bool{}
	var one []cardset.Entry
	for _, d := range decks {
		for _, e := range d {
			if !seen[e.Name] {
				seen[e.Name] = true
				one = append(one, cardset.Entry{Name: e.Name, Count: 1})
			}
		}
	}
	return [][]cardset.Entry{one}
}

func status(s string) { js.Global().Call("gorgeStatus", s) }

func fail(err error) {
	js.Global().Call("gorgeFail", fmt.Sprint(err))
	panic(err)
}
