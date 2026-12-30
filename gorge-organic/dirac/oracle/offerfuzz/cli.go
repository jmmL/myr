package offerfuzz

import (
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"slices"
	"sort"
	"strings"
)

// Main is the command (dirac/oracle/cmd/offerfuzz); it returns the exit code.
func Main() int {
	cards := flag.String("cards", "", "card list files (one name a line), comma separated")
	enablers := flag.String("enablers", "", "cards dealt far more often than the rest")
	cardsDir := flag.String("cards-dir", ".cards", "the compiled corpus")
	cfg := flag.String("cfg", "", "play every board on this one setting (all, person)")
	seed := flag.Uint64("seed", 1, "seed")
	groups := flag.Int("groups", 10, "card mixes")
	boards := flag.Int("boards", 200, "boards per card mix")
	out := flag.String("out", "", "write the failures here, one JSON line each")
	replay := flag.String("replay", "", "replay the failures of this file")
	shrinkTo := flag.String("shrink", "", "with -replay: write smaller boards here")
	only := flag.String("only", "", "with -replay: the one saved fault of this name")
	flag.Parse()

	if *cfg != "" {
		config(*cfg) // refuses an unknown name
		configs = []string{*cfg}
	}
	if *replay != "" {
		return replayFile(*replay, *cardsDir, *shrinkTo, *only)
	}
	all, err := readFiles(*cards)
	if err != nil {
		fmt.Println(err)
		return 2
	}
	var en []string
	if *enablers != "" {
		if en, err = readFiles(*enablers); err != nil {
			fmt.Println(err)
			return 2
		}
	}
	r := fuzz(all, en, *cardsDir, *seed, *groups, *boards)
	fmt.Printf("groups %d (refused %d), boards %d, decisions %d, options tried %d, failures %d, distinct %d, cards dealt %d, cards offered as a play %d\n",
		r.n.Groups, r.n.Refused, r.n.Boards, r.n.Decisions, r.n.Tried, r.n.Failures, len(r.fails), len(r.dealt), len(r.played))
	keys := sortedKeys(r.fails)
	for _, k := range keys {
		fmt.Printf("%6d  %s\n", r.fails[k].Count, k)
	}
	for k, n := range r.n.why {
		fmt.Printf("  note %d: %s\n", n, k)
	}
	if *out != "" {
		h, err := os.Create(*out)
		if err != nil {
			fmt.Println(err)
			return 2
		}
		defer h.Close()
		e := json.NewEncoder(h)
		for _, k := range keys {
			e.Encode(r.fails[k])
		}
	}
	if len(keys) > 0 {
		return 1
	}
	return 0
}

func sortedKeys(m map[string]*Fail) (keys []string) {
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

func readFiles(files string) (names []string, err error) {
	for _, f := range strings.Split(files, ",") {
		h, err := os.Open(f)
		if err != nil {
			return nil, err
		}
		b, err := io.ReadAll(h)
		h.Close()
		if err != nil {
			return nil, err
		}
		names = Names(string(b), names)
	}
	return slices.Clip(names), nil
}
