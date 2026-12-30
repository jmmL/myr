// Command offerprobe asks, from untapped lands and an empty mana pool, whether
// each play a probe file names is on the priority menu (dirac/oracle/offerprobe.go).
//
//	go run ./dirac/oracle/cmd/offerprobe [-v] <dir or file.json>...
//
// It prints each mismatch, and with -v every menu line about the asked cards.
// Exit status: 1 on any mismatch or error.
package main

import (
	"flag"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"strings"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/dirac/oracle/scensuite"
)

func main() {
	verbose := flag.Bool("v", false, "print the menu lines of every probe")
	flag.Parse()
	var files []string
	for _, a := range flag.Args() {
		_ = filepath.WalkDir(a, func(p string, d fs.DirEntry, err error) error {
			if err == nil && !d.IsDir() && strings.HasSuffix(p, ".json") {
				files = append(files, p)
			}
			return nil
		})
	}
	dir, err := cardset.CorpusDir()
	check(err)
	c, err := oracle.OpenCorpus(dir, "")
	check(err)
	tables := scensuite.NewTables(dir)
	n, bad := 0, 0
	for _, p := range files {
		f, err := oracle.LoadOfferFile(p)
		check(err)
		for i := range f.Probes {
			pr := &f.Probes[i]
			res := c.ProbeOffers(f, pr, tables.Set)
			n++
			if res.Err != nil || len(res.Fails) > 0 {
				bad++
			}
			id := filepath.Base(p) + "#" + pr.Name
			if res.Err != nil {
				fmt.Printf("ERROR %s: %v\n", id, res.Err)
			}
			for _, l := range res.Fails {
				fmt.Printf("FAIL  %s: %s\n", id, l)
			}
			if *verbose || len(res.Fails) > 0 {
				for _, s := range oracle.OfferSides {
					fmt.Printf("      %s %s: %v\n", id, s, res.Menus[s])
				}
			}
		}
	}
	fmt.Printf("offerprobe: %d probes, %d not as the card says\n", n, bad)
	if bad > 0 {
		os.Exit(1)
	}
}

func check(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, "offerprobe:", err)
		os.Exit(2)
	}
}
