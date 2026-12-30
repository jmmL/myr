// Cutreplay plays the recorded training games that ended without a winner again, move by move, with this tree's engine.
//
//	go run ./organic/cmd/cutreplay [-cause rule] [-line N] FILE.jsonl[.gz] ...
//
// One line a game: SAME if it ends as recorded, FIXED if it now goes past that point or has a winner, CHANGED if it ends in
// another way or a recorded move is no longer offered, NOCRASH for a crash that the moves alone don't repeat: it is fixed, or
// it was outside the rules (the network's input, a look ahead). The card tables come from GORGE_CARDS or .cards. The records are
// organic/cutgames.go's.
package main

import (
	"bufio"
	"compress/gzip"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"strings"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/organic"
)

func main() {
	cause := flag.String("cause", "", "only games with this cause: decisions, draw, limit, rule, panic, refused")
	only := flag.Int("line", 0, "only this line of the file")
	flag.Parse()
	n := map[string]int{}
	for _, file := range flag.Args() {
		if err := replay(file, *cause, *only, n); err != nil {
			fmt.Fprintf(os.Stderr, "cutreplay: %s: %v\n", file, err)
			os.Exit(1)
		}
	}
	fmt.Printf("%d same, %d fixed, %d changed, %d crashes not repeated\n", n["SAME"], n["FIXED"], n["CHANGED"], n["NOCRASH"])
}

func replay(file, cause string, only int, n map[string]int) error {
	f, err := os.Open(file)
	if err != nil {
		return err
	}
	defer f.Close()
	var r io.Reader = f
	if strings.HasSuffix(file, ".gz") {
		if r, err = gzip.NewReader(f); err != nil {
			return err
		}
	}
	sc := bufio.NewScanner(r)
	sc.Buffer(nil, 64<<20)
	for line := 1; sc.Scan(); line++ {
		if only != 0 && line != only {
			continue
		}
		var g organic.CutGame
		if err := json.Unmarshal(sc.Bytes(), &g); err != nil {
			return fmt.Errorf("line %d: %w", line, err)
		}
		if cause != "" && g.Cause != cause {
			continue
		}
		if _, err := cardset.ByName(g.Set); err != nil { // no card tables here: nothing about the game
			return err
		}
		now, why, end, err := organic.ReplayCut(&g)
		verdict := "CHANGED"
		switch {
		case err != nil:
			now, why = "can't replay", err.Error()
		case now == g.Cause && why == g.Why && end == g.End:
			verdict = "SAME"
		case g.Cause == "panic" && now == "ongoing":
			verdict = "NOCRASH"
		case now == "won" || now == "ongoing":
			verdict = "FIXED"
		}
		n[verdict]++
		fmt.Printf("%-7s %4d  %s v %s, %d moves, turn %d, life %d-%d: %s %s", verdict, line, g.Decks[0].Name, g.Decks[1].Name,
			g.End.Moves, g.End.Turn, g.End.Life[0], g.End.Life[1], g.Cause, g.Why)
		if verdict != "SAME" {
			fmt.Printf(" -> %s %s", now, why)
		}
		fmt.Println()
	}
	return sc.Err()
}
