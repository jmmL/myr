// Command playaline serves Battlesphere on the dirac engine with a-line bots (models that make every decision
// themselves, organic/): each -aline flag registers one bot, model + search settings, playing through the same
// encoder, search and closed list as the evaluations (gorge-organic/organic/arena.go). The network is answered by its
// Go copy (the .orgw of gonet), as in the web version and in the matches. Every other flag goes to gorged.
//
//	playaline -root /path/to/mtg-rl -aline "x=net.pt,gonet=net.orgw,sims=1,playout=64,label=x + search" \
//	    -battlesphere play/battlesphere.json -seats 2 -vsbot ...
package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"

	"battlesphere/botlist"

	_ "github.com/adams-shaun/gorge/bots/all"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/draft/gorgedevents"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/organic/aline"
	"github.com/adams-shaun/gorge/organic/tutor"
	"github.com/adams-shaun/gorge/server/gorged"
	"github.com/adams-shaun/gorge/server/history"
)

var root = "."

// engine is the engine's commit, which the launcher fills in (-ldflags -X main.engine=...).
var engine string

func main() {
	belief := 28366
	var specs []botlist.Spec
	inUse := map[string]bool{} // the bots of play/battlesphere.json, whose labels are names
	var rest, only []string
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
			s, err := botlist.Parse(takes())
			if err != nil {
				log.Fatal(err)
			}
			specs = append(specs, s)
		case "-battlesphere", "battlesphere": // the bots and server flags of play/battlesphere.json; later flags win
			server, bots, err := botlist.Read(takes())
			if err != nil {
				log.Fatal(err)
			}
			specs = append(specs, bots...)
			for _, b := range bots {
				inUse[b.Name] = true
			}
			rest = append(server, rest...)
		case "-only", "only": // names, with spaces: the bots to load of all that are given
			only = strings.Fields(takes())
		case "-root", "root":
			root = takes()
		case "-aline-belief", "aline-belief":
			n, err := strconv.Atoi(takes())
			if err != nil || n <= 0 {
				log.Fatalf("-aline-belief: want a positive count")
			}
			belief = n
		default:
			rest = append(rest, a)
		}
	}
	root, _ = filepath.Abs(root)
	made, lessons, _ := load(specs, only, belief, inUse)
	events := &gorgedevents.Plugin{}
	os.Exit(gorged.Main(rest, gorged.Extensions{Events: events, Flags: events.Flags, Lessons: tutor.New(lessons),
		Made: func(policy string) history.Made { return made[policy] }}))
}

// load registers the bots (all, or those named in only) and gives the tables their cards. It returns what the history of
// finished games says of each bot, how to make its teacher, and its arena.
func load(specs []botlist.Spec, only []string, belief int, inUse map[string]bool) (map[string]history.Made, map[string]func() (*organic.Arena, error), map[string]*organic.Arena) {
	byName := map[string]*organic.Arena{}
	arenas := map[botlist.Spec]*organic.Arena{}
	lessons := map[string]func() (*organic.Arena, error){} // the teacher's own copy of a bot's network, made when a lesson is asked for
	adapter.ExtraDecksBySet = map[string][][]cardset.Entry{}
	made := map[string]history.Made{"bot": {Engine: engine, BotName: "Rules bot"}} // what the history of finished games says of each bot
	for _, s := range specs {
		if len(only) > 0 && !slices.Contains(only, s.Name) {
			continue
		}
		if s.Belief == 0 {
			s.Belief = belief
		}
		s = s.Defaults()
		key := s // bots that differ only in these share an Env
		key.Name, key.Label, key.Sims = "", "", 0
		ar := arenas[key]
		if ar == nil {
			log.Printf("aline: loading %s (set %s)", s.Ckpt, s.Set)
			if s.GoNet == "" {
				log.Fatalf("aline: %s needs gonet=PATH", s.Name)
			}
			ac, err := s.Config(root)
			if err != nil {
				log.Fatal(err)
			}
			net, err := organic.LoadGoNet(ac.GoNet)
			if err != nil {
				log.Fatal(err)
			}
			ar, err = organic.NewArena(ac, &goEval{n: net})
			if err != nil {
				log.Fatal(err)
			}
			arenas[key] = ar
			// every table holds the closed list's cards, so the search can deal from it: per card set, so an FDN game's
			// table never holds MH3 cards (which would make the fdn table refuse them and leave a8 unsearched)
			if s.Set == "fdn" {
				adapter.ExtraDecks = ar.Belief()
				adapter.ExtraDecksBySet[s.Set] = ar.Belief()
			} else if _, done := adapter.ExtraDecksBySet[s.Set]; !done {
				adapter.ExtraDecksBySet[s.Set] = closedList(s.Set, ar.Belief())
			}
		}
		label := s.Label
		if label == "" {
			label = fmt.Sprintf("%s (%d sims)", s.Name, s.Sims)
		}
		desc := fmt.Sprintf("a-line model %s; %d search simulations per decision (0: raw policy), closed list of %d decks.",
			s.Ckpt, s.Sims, s.Belief)
		if s.Playout > 0 {
			desc = fmt.Sprintf("a-line model %s with play-out search: %d play-outs per candidate move, 2 turns deep, "+
				"the model playing both seats (exp 060); closed list of %d decks.", s.Ckpt, s.Playout, s.Belief)
			if s.StopZ > 0 {
				desc += fmt.Sprintf(" Cheap search (exp 126): %d is the cap; a move stops once its leader is clear by "+
					"z %g or its rivals are about equal (within %g).", s.Playout, s.StopZ, s.StopEq)
			}
			if s.LookTau > 0 {
				desc += fmt.Sprintf(" The imagined games are played by the look-ahead player (exp 202, tau %g).", s.LookTau)
			}
			if s.Bundle {
				desc += " Moves are judged after the combat or reply they lead to (exp 297)."
			}
			if s.OpenRule != "" {
				desc += " Mulligans and bottoming by exp 200's opening rules."
			}
		}
		aline.Register(s.Name, label, desc, ar, s.Sims, aline.Switches{AllOptions: s.AllOptions, KeepHand: s.KeepHand})
		m := history.Made{Engine: engine, Net: netName(s), BotName: s.Name}
		if inUse[s.Name] {
			m.BotName = s.Label
		}
		made[s.Name], byName[s.Name] = m, ar
		if s.GoNet != "" {
			ac, err := s.Config(root)
			if err != nil {
				log.Fatal(err)
			}
			lessons[s.Name] = func() (*organic.Arena, error) { return tutor.TeachArena(ac) }
		}
		log.Printf("aline: registered %s: %s", s.Name, label)
	}
	return made, lessons, byName
}

// goEval answers Battlesphere's one-row asks with the Go copy of the network (one at a time: Arena.Pick holds a lock).
type goEval struct {
	n  *organic.GoNet
	sc organic.GoScratch
}

func (g *goEval) Eval(r organic.Row, logits []float32) (float32, error) {
	return g.n.ForwardDeck(&g.sc, r.TokF, r.TokI, r.NTok, r.GloF, r.GloI, r.OptI, r.OptF, r.NOpt, r.DeckI, r.DeckN, logits), nil
}

// netName is a bot's network by the start of its file's sha256, as the web version names it (play/webapp/made.py).
func netName(s botlist.Spec) string {
	name := s.GoNet
	if name == "" {
		name = s.Ckpt
	}
	if !filepath.IsAbs(name) {
		name = filepath.Join(root, name)
	}
	f, err := os.Open(name)
	if err != nil {
		return ""
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return ""
	}
	return hex.EncodeToString(h.Sum(nil))[:12]
}

// closedList is the part of a set's closed list whose cards one table holds (dirac/adapter CompatibleDecks): MH3's
// whole train split is refused together by the matchup guards (a granted convoke or improvise beside an emerge card).
// About a minute to find; the chosen decks' indices are cached under play/data-aline.
func closedList(set string, bel [][]cardset.Entry) [][]cardset.Entry {
	cs, err := cardset.ByName(set)
	if err != nil {
		log.Fatal(err)
	}
	if _, _, err := cs.MatchupN(bel); err == nil {
		return bel
	}
	cache := filepath.Join("play/data-aline", fmt.Sprintf("closed-list-%s-%d.json", set, len(bel)))
	if root != "" {
		cache = filepath.Join(root, cache)
	}
	var idx []int
	if b, err := os.ReadFile(cache); err == nil && json.Unmarshal(b, &idx) == nil {
		out := make([][]cardset.Entry, 0, len(idx))
		for _, i := range idx {
			if i >= 0 && i < len(bel) {
				out = append(out, bel[i])
			}
		}
		if _, _, err := cs.MatchupN(out); err == nil {
			log.Printf("aline: %s closed list: %d of %d decks fit one table (cached %s)", set, len(out), len(bel), cache)
			return out
		}
	}
	log.Printf("aline: %s closed list: finding the decks that fit one table (about a minute)...", set)
	fit := adapter.CompatibleDecks(cs, nil, bel)
	at := make(map[*cardset.Entry]int, len(bel))
	for i, d := range bel {
		if len(d) > 0 {
			at[&d[0]] = i
		}
	}
	idx = idx[:0]
	for _, d := range fit {
		if len(d) > 0 {
			idx = append(idx, at[&d[0]])
		}
	}
	if b, err := json.Marshal(idx); err == nil {
		_ = os.WriteFile(cache, b, 0o644)
	}
	log.Printf("aline: %s closed list: %d of %d decks fit one table", set, len(fit), len(bel))
	return fit
}
