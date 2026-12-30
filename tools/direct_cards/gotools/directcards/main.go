// Command directcards plays card tests on dirac alone, in the bot's settings (oracle.RunDirect), one JSON result a line.
//
//	directcards [-log] [-only NAME] [-workers N] [-trample-ask] LABEL=DIR...
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"strings"
	"sync"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/dirac/oracle/scensuite"
)

func main() {
	log := flag.Bool("log", false, "print what was asked and answered")
	only := flag.String("only", "", "play the tests whose name contains this")
	workers := flag.Int("workers", 4, "tests played at once")
	breaks := flag.String("break", "", "break the engine on purpose: one of its Debug switches, or a bot setting to leave off (PlanFees, KeepHand, OfferAll)")
	ask := flag.Bool("trample-ask", false, "ask how trample damage is divided, which the bot is not")
	flag.Parse()
	fail := func(err error) {
		if err != nil {
			fmt.Fprintln(os.Stderr, "directcards:", err)
			os.Exit(2)
		}
	}
	var srcs []scensuite.Source
	for _, a := range flag.Args() {
		label, dir, ok := strings.Cut(a, "=")
		if !ok {
			fail(fmt.Errorf("want LABEL=DIR, not %q", a))
		}
		srcs = append(srcs, scensuite.Source{Label: label, Root: dir})
	}
	cases, err := scensuite.Load(srcs, nil)
	fail(err)
	dir, err := cardset.CorpusDir()
	fail(err)
	c, err := oracle.OpenCorpus(dir, "")
	fail(err)
	tables := scensuite.NewTables(dir)
	if *breaks != "" {
		if sw, ok := oracle.DirectBreaks[*breaks]; ok {
			*sw = true
		} else if *breaks != "PlanFees" && *breaks != "KeepHand" && *breaks != "OfferAll" {
			fail(fmt.Errorf("no switch %q", *breaks))
		}
	}
	alter := func(c *dirac.Config) {
		c.AutoTrample = c.AutoTrample && !*ask
		c.PlanFees = c.PlanFees && *breaks != "PlanFees"
		if *breaks == "KeepHand" {
			c.KeepHand = 0
		}
		if *breaks == "OfferAll" {
			c.OfferAll = 0
		}
	}
	res := make([]*oracle.DirectResult, len(cases))
	next := make(chan int)
	var wg sync.WaitGroup
	for range max(1, *workers) {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := range next {
				r := c.RunDirect(&cases[i], tables.Set, alter)
				if !*log {
					r.Log = nil
				}
				res[i] = &r
			}
		}()
	}
	for i := range cases {
		if strings.Contains(cases[i].ID(), *only) {
			next <- i
		}
	}
	close(next)
	wg.Wait()
	enc := json.NewEncoder(os.Stdout)
	enc.SetEscapeHTML(false)
	for _, r := range res {
		if r != nil {
			fail(enc.Encode(r))
		}
	}
}
