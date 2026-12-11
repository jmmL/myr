// Browser arena server for Myr bots on the dirac engine.
//
// Starts gorged with one or more Myr bot seats registered alongside the built-in bots.
// Each seat uses the exact same encoder, play-out search, and hidden-card belief pool as evaluation.
//
//	playaline -root /path/to/myr \
//	    -aline "a4-po=models/a4/final.pt,sims=1,playout=144,gonet=models/a4/final.orgw,label=a4 + play-out search" \
//	    -engine dirac -dirac-autopay -seats 2 -vsbot ...
package main

import (
	"fmt"
	"log"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"

	_ "github.com/adams-shaun/gorge/bots/all"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/draft/gorgedevents"
	"github.com/adams-shaun/gorge/server/gorged"
	"github.com/jmmL/myr/go/organic"
	"github.com/jmmL/myr/go/organic/aline"
)

type spec struct {
	name, ckpt, label string
	sims              int
	playout           int    // play-out search: play-outs per candidate (0: tree search at sims)
	gonet             string // the checkpoint's .orgw export (needed for play-out search)
}

func parseSpec(v string) (spec, error) {
	parts := strings.Split(v, ",")
	name, ckpt, ok := strings.Cut(parts[0], "=")
	if !ok || name == "" || ckpt == "" {
		return spec{}, fmt.Errorf("-aline %q: want name=checkpoint[,sims=N][,playout=N,gonet=PATH][,label=...]", v)
	}
	s := spec{name: name, ckpt: ckpt}
	for _, kv := range parts[1:] {
		k, val, _ := strings.Cut(kv, "=")
		switch k {
		case "sims":
			n, err := strconv.Atoi(val)
			if err != nil || n < 0 {
				return spec{}, fmt.Errorf("-aline %s: sims %q", name, val)
			}
			s.sims = n
		case "playout":
			n, err := strconv.Atoi(val)
			if err != nil || n < 0 {
				return spec{}, fmt.Errorf("-aline %s: playout %q", name, val)
			}
			s.playout = n
		case "gonet":
			s.gonet = val
		case "label":
			s.label = val
		default:
			return spec{}, fmt.Errorf("-aline %s: unknown option %q", name, k)
		}
	}
	if s.playout > 0 && (s.gonet == "" || s.sims == 0) {
		return spec{}, fmt.Errorf("-aline %s: playout needs gonet=PATH and sims > 0", name)
	}
	return s, nil
}

func firstExisting(paths ...string) string {
	for _, p := range paths {
		if p == "" {
			continue
		}
		if _, err := os.Stat(p); err == nil {
			return p
		}
	}
	if len(paths) > 0 {
		return paths[0]
	}
	return ""
}

func main() {
	root, python, cardsDir, beliefPool, initDeck := ".", "", "", "", ""
	belief := 28366
	var specs []spec
	var rest []string
	args := os.Args[1:]
	for i := 0; i < len(args); i++ {
		a := args[i]
		key, val, hasEq := strings.Cut(a, "=")
		takes := func() string {
			if hasEq {
				return val
			}
			i++
			if i >= len(args) {
				log.Fatalf("%s needs a value", key)
			}
			return args[i]
		}
		switch strings.TrimPrefix(key, "-") {
		case "-aline", "aline":
			s, err := parseSpec(takes())
			if err != nil {
				log.Fatal(err)
			}
			specs = append(specs, s)
		case "-root", "root":
			root = takes()
		case "-python", "python":
			python = takes()
		case "-aline-cards", "aline-cards":
			cardsDir = takes()
		case "-aline-belief", "aline-belief":
			n, err := strconv.Atoi(takes())
			if err != nil || n <= 0 {
				log.Fatalf("-aline-belief: want a positive count")
			}
			belief = n
		case "-aline-belief-pool", "aline-belief-pool":
			beliefPool = takes()
		case "-aline-deck", "aline-deck":
			initDeck = takes()
		default:
			rest = append(rest, a)
		}
	}
	root, _ = filepath.Abs(root)
	if python == "" {
		python = os.Getenv("MYR_PYTHON")
	}
	if python == "" {
		python = firstExisting(filepath.Join(root, ".venv/bin/python"), "python3")
	}
	if cardsDir == "" {
		cardsDir = os.Getenv("GORGE_CARDS")
	}
	if cardsDir == "" {
		cardsDir = firstExisting(
			filepath.Join(root, ".cards"),
			filepath.Join(root, "../gorge/.cards"),
		)
	}
	if beliefPool == "" {
		beliefPool = os.Getenv("MYR_DECK_POOL")
	}
	if beliefPool == "" {
		if p := firstExisting(filepath.Join(root, "data/fdn/pool.tsv")); p != "" {
			if _, err := os.Stat(p); err == nil {
				beliefPool = p
			}
		}
	}
	if initDeck == "" {
		matches, _ := filepath.Glob(filepath.Join(root, "play/decks-aline/*.json"))
		if len(matches) > 0 {
			initDeck = matches[0]
		}
	}
	arenas := map[string]*organic.Arena{}
	for _, s := range specs {
		key := fmt.Sprintf("%s|%d", s.ckpt, s.playout) // play-out search is an Env setting: its own arena
		ar := arenas[key]
		if ar == nil {
			log.Printf("aline: loading %s", s.ckpt)
			pm, err := organic.StartPipeModel(root, python, "organic/arena_model.py", "--ckpt", s.ckpt)
			if err != nil {
				log.Fatal(err)
			}
			ar, err = organic.NewArena(organic.ArenaConfig{
				Deck:       initDeck,
				Belief:     belief,
				BeliefPool: beliefPool,
				CardsDir:   cardsDir,
				Playout:    s.playout,
				GoNet:      relPath(root, s.gonet),
				GoThreads:  max(1, runtime.NumCPU()/2),
			}, pm)
			if err != nil {
				log.Fatal(err)
			}
			arenas[key] = ar
			adapter.ExtraDecks = ar.Belief() // every table holds the closed list's cards, so the search can deal from it
		}
		label := s.label
		if label == "" {
			label = fmt.Sprintf("%s (%d sims)", s.name, s.sims)
		}
		desc := fmt.Sprintf("Myr model %s; %d search simulations per decision (0: raw policy).", s.ckpt, s.sims)
		if s.playout > 0 {
			desc = fmt.Sprintf("Myr model %s with play-out search: %d play-outs per candidate move, 2 turns deep, "+
				"the model playing both seats.", s.ckpt, s.playout)
		}
		aline.Register(s.name, label, desc, ar, s.sims)
		log.Printf("aline: registered %s: %s", s.name, label)
	}
	events := &gorgedevents.Plugin{}
	os.Exit(gorged.Main(rest, gorged.Extensions{Events: events, Flags: events.Flags}))
}

func relPath(root, p string) string {
	if p == "" || filepath.IsAbs(p) {
		return p
	}
	return filepath.Join(root, p)
}
