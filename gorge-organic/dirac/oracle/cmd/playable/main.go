// Command playable asks dirac to accept every deck that can be built from a list of cards. It builds the table a game would
// start with and plays nothing.
//
//	go run ./dirac/oracle/cmd/playable -cards FILE.tsv [-set fdnblbmh3] [-unverified]
//
// FILE holds one card a line, the name first and a tab after it; a first line that starts with "card" is a header. The run tries
//   - each card alone, in one deck against basic lands and in both decks;
//   - each pair of cards in one deck, and one against the other with each of the two going first;
//   - all the cards that pass, at once, in both decks: if that is accepted, no deck of theirs is too large for a table. If it
//     isn't, random pairs of decks of 45 different cards each, all that a draft gives a player.
//     A pair refused above leaves only one of its cards here.
//
// It prints each refusal with its reason. -unverified lets the cards play that have no recorded comparison games yet.
// Exit status: 1 when anything is refused, 2 when the run could not be made, else 0.
package main

import (
	"flag"
	"fmt"
	"io"
	"math/rand/v2"
	"os"
	"runtime"
	"slices"
	"strings"
	"sync"
	"sync/atomic"

	_ "github.com/adams-shaun/gorge/dirac" // sets kop.PairGuard, the refusal of two cards together
	"github.com/adams-shaun/gorge/dirac/cardset"
)

func main() {
	list := flag.String("cards", "", "the cards, one a line")
	name := flag.String("set", "fdnblbmh3", "the card set the bots play")
	unverified := flag.Bool("unverified", false, "also play cards without evidence")
	flag.Parse()
	cards, err := readCards(*list)
	if err != nil {
		fmt.Fprintln(os.Stderr, "playable:", err)
		os.Exit(2)
	}
	set, err := cardset.ByName(*name)
	if err == nil && *unverified {
		set = cardset.AllowUnverified(set)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "playable:", err)
		os.Exit(2)
	}
	if sweep(os.Stdout, cards, func(a, b []string) error {
		_, _, _, err := set.Matchup(deck(a), deck(b))
		return err
	}) > 0 {
		os.Exit(1)
	}
}

// drafted is the most cards a player takes in a draft: three packs of 15.
const drafted = 45

func readCards(path string) ([]string, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var out []string
	for i, l := range strings.Split(string(b), "\n") {
		c, _, _ := strings.Cut(strings.TrimSuffix(l, "\r"), "\t")
		if c == "" || i == 0 && c == "card" {
			continue
		}
		if slices.Contains(out, c) {
			return nil, fmt.Errorf("%s names %s twice", path, c)
		}
		out = append(out, c)
	}
	if len(out) == 0 {
		return nil, fmt.Errorf("%s names no card", path)
	}
	return out, nil
}

// deck is one copy of each card beside basic lands.
func deck(cards []string) []cardset.Entry {
	out := []cardset.Entry{}
	for _, b := range cardset.SynthBasics {
		out = append(out, cardset.Entry{Name: b, Count: 8})
	}
	for _, c := range cards {
		if !slices.Contains(cardset.SynthBasics[:], c) {
			out = append(out, cardset.Entry{Name: c, Count: 1})
		}
	}
	return out
}

// sweep tries every card and pair with refuses, which says why two decks can't meet, and returns how many it names as refused.
func sweep(w io.Writer, cards []string, refuses func(a, b []string) error) int {
	type try struct {
		what string
		a, b []string
		x, y int // the cards, by index
	}
	run := func(ts []try) []error {
		out := make([]error, len(ts))
		var next atomic.Int64
		var wg sync.WaitGroup
		for range runtime.GOMAXPROCS(0) {
			wg.Add(1)
			go func() {
				defer wg.Done()
				for i := int(next.Add(1)) - 1; i < len(ts); i = int(next.Add(1)) - 1 {
					out[i] = refuses(ts[i].a, ts[i].b)
				}
			}()
		}
		wg.Wait()
		return out
	}
	bad := 0
	tell := func(what string, err error) { bad++; fmt.Fprintf(w, "REFUSED %s: %v\n", what, err) }

	var ts []try
	for i, c := range cards {
		one := []string{c}
		ts = append(ts, try{c, one, nil, i, i}, try{c + " in both decks", one, one, i, i})
	}
	out := map[int]bool{} // a card refused by itself: its pairs say nothing new
	for i, err := range run(ts) {
		if err != nil && !out[ts[i].x] {
			out[ts[i].x] = true
			tell(ts[i].what, err)
		}
	}
	alone := bad

	ts = nil
	for i, a := range cards {
		for j := i + 1; j < len(cards); j++ {
			if out[i] || out[j] {
				continue
			}
			b := cards[j]
			ts = append(ts, try{a + " + " + b + " in one deck", []string{a, b}, nil, i, j},
				try{a + " against " + b, []string{a}, []string{b}, i, j}, try{b + " against " + a, []string{b}, []string{a}, i, j})
		}
	}
	tried := len(ts) / 3
	apart := map[int]bool{}
	pairs := map[[2]int]bool{}
	for i, err := range run(ts) {
		if err != nil {
			tell(ts[i].what, err)
			pairs[[2]int{ts[i].x, ts[i].y}] = true
			if !apart[ts[i].x] {
				apart[ts[i].y] = true
			}
		}
	}

	var all []string
	for i, c := range cards {
		if !out[i] && !apart[i] {
			all = append(all, c)
		}
	}
	large := fmt.Sprintf("%d cards at once in both decks: accepted", len(all))
	if err := run([]try{{a: all, b: all}})[0]; err != nil {
		fmt.Fprintf(w, "too many for one table, all %d cards: %v\n", len(all), err)
		r := rand.New(rand.NewPCG(1, 1))
		draw := func() []string {
			var d []string
			for _, i := range r.Perm(len(all))[:min(drafted, len(all))] {
				d = append(d, all[i])
			}
			return d
		}
		ts = nil
		for range 20000 {
			ts = append(ts, try{a: draw(), b: draw()})
		}
		n := 0
		for i, err := range run(ts) {
			if err != nil {
				if n++; n <= 5 {
					tell(fmt.Sprintf("a draft's worth of cards, %s against %s", strings.Join(ts[i].a, "; "), strings.Join(ts[i].b, "; ")), err)
				}
			}
		}
		large = fmt.Sprintf("%d of %d random match-ups of %d different cards each refused", n, len(ts), drafted)
	}
	fmt.Fprintf(w, "%d cards: %d refused by themselves, %d of %d pairs refused; %s\n",
		len(cards), alone, len(pairs), tried, large)
	return bad
}
