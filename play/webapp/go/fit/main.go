//go:build !js

// Command fit works out, once at build time, which of MH3's closed-list decks fit one card table (play/aline's
// closedList does it at start-up and takes about a minute), and writes their indices for the web app to read.
//
//	cd <engine tree> && fit play/battlesphere.json ROOT out.json
package main

import (
	"encoding/json"
	"fmt"
	"log"
	"os"
	"slices"

	"battlesphere/botlist"

	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/organic"
)

const set = "fdnblbmh3"

type noEval struct{}

func (noEval) Eval(organic.Row, []float32) (float32, error) { return 0, nil }

func main() {
	list, root, out := os.Args[1], os.Args[2], os.Args[3]
	_, bots, err := botlist.Read(list)
	if err != nil {
		log.Fatal(err)
	}
	at := slices.IndexFunc(bots, func(s botlist.Spec) bool { return s.Set == set })
	if at < 0 {
		log.Fatalf("no %s bot in %s", set, list)
	}
	ac, err := bots[at].Config(root)
	if err != nil {
		log.Fatal(err)
	}
	ac.CardsDir, ac.GoThreads = ".cards", 1
	ar, err := organic.NewArena(ac, noEval{})
	if err != nil {
		log.Fatal(err)
	}
	cs, err := cardset.ByName(set)
	if err != nil {
		log.Fatal(err)
	}
	bel := ar.Belief()
	fitted := adapter.CompatibleDecks(cs, nil, bel)
	index := map[*cardset.Entry]int{}
	for i, d := range bel {
		if len(d) > 0 {
			index[&d[0]] = i
		}
	}
	var idx []int
	for _, d := range fitted {
		if len(d) > 0 {
			idx = append(idx, index[&d[0]])
		}
	}
	b, _ := json.Marshal(idx)
	if err := os.WriteFile(out, b, 0o644); err != nil {
		log.Fatal(err)
	}
	fmt.Printf("%d of %d decks fit one table\n", len(idx), len(bel))
}
