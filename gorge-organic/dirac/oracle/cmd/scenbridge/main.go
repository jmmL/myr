// Command scenbridge replays gorge's oracle scenarios on dirac (the scenario
// bridge, dirac/oracle/scenbridge.go; the suite, dirac/oracle/scensuite) and
// reports each one's outcome: pass, shared-fail, start-fail, diverges,
// refuses or harness.
//
//	go run ./dirac/oracle/cmd/scenbridge [-suite] [-compliance <gorge-compliance>] \
//	    [-oracle <dir>] [-xmageport <dir>] [-set MH3,FDN] [-out report.tsv] \
//	    [-json results.jsonl] [-baseline file] [-write-baseline file] [-autopay] [-bot-menu] [-workers N]
//
// -suite plays dirac/oracle/testdata/scenbridge/scenarios (the suite's own
// scenarios). -compliance plays a gorge-compliance checkout's
// scenarios/oracle (audit mode) and scenarios/xmageport (fixture mode);
// -oracle and -xmageport name one such directory each. -set keeps the
// scenarios naming a card of those set lists (basics aside). -baseline holds
// the run to a stored baseline and fails on a regression (scensuite.Compare);
// -write-baseline stores this run.
//
// Exit status: 1 when a scenario diverges (no -baseline) or regresses (with
// -baseline), 2 on a usage error, else 0.
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"strings"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/dirac/oracle/scensuite"
)

func main() { os.Exit(run()) }

func run() int {
	suite := flag.Bool("suite", false, "play the suite's own scenarios (dirac/oracle/testdata/scenbridge/scenarios)")
	compliance := flag.String("compliance", "", "a gorge-compliance checkout: play its scenarios/oracle and scenarios/xmageport")
	oracleDir := flag.String("oracle", "", "a hand Oracle scenario directory (audit mode)")
	portDir := flag.String("xmageport", "", "an XMage-port scenario directory (fixture mode)")
	sets := flag.String("set", "", "keep scenarios naming a card of these sets (dirac/cardset/setlists), comma-separated")
	setlists := flag.String("setlists", "dirac/cardset/setlists", "the set lists directory")
	cardsDir := flag.String("cards", "", "the card corpus (default: cardset.CorpusDir)")
	out := flag.String("out", "", "write the TSV report here (default stdout)")
	jsonOut := flag.String("json", "", "write one JSON result per line here")
	baseline := flag.String("baseline", "", "hold the run to this baseline; a regression fails")
	writeBaseline := flag.String("write-baseline", "", "store this run as a baseline here")
	autopay := flag.Bool("autopay", false, "play the kernel's autopay surface (default: the full surface)")
	botMenu := flag.Bool("bot-menu", false, "also hold the bots' menu against gorge at every priority (oracle.BotMenuCheck)")
	workers := flag.Int("workers", 4, "scenarios played at once")
	seed := flag.Uint64("seed", 1, "run seed")
	flag.Parse()

	var srcs []scensuite.Source
	if *suite {
		srcs = append(srcs, scensuite.Source{Label: "suite", Root: "dirac/oracle/testdata/scenbridge/scenarios"})
	}
	if *compliance != "" {
		srcs = append(srcs, scensuite.Compliance(*compliance)...)
	}
	if *oracleDir != "" {
		srcs = append(srcs, scensuite.Source{Label: "oracle", Root: *oracleDir})
	}
	if *portDir != "" {
		srcs = append(srcs, scensuite.Source{Label: "xmageport", Root: *portDir, Fixture: true})
	}
	if len(srcs) == 0 {
		fmt.Fprintln(os.Stderr, "scenbridge: give -suite, -compliance, -oracle or -xmageport")
		return 2
	}
	var err error
	if *cardsDir == "" {
		if *cardsDir, err = cardset.CorpusDir(); err != nil {
			fmt.Fprintln(os.Stderr, "scenbridge:", err)
			return 2
		}
	}
	var keep map[string]bool
	if *sets != "" {
		if keep, err = scensuite.SetFilter(*setlists, strings.Split(*sets, ",")); err != nil {
			fmt.Fprintln(os.Stderr, "scenbridge:", err)
			return 2
		}
	}
	cases, err := scensuite.Load(srcs, keep)
	if err != nil {
		fmt.Fprintln(os.Stderr, "scenbridge:", err)
		return 1
	}
	c, err := oracle.OpenCorpus(*cardsDir, "")
	if err != nil {
		fmt.Fprintln(os.Stderr, "scenbridge:", err)
		return 1
	}
	bcfg := oracle.BridgeConfig{Autopay: *autopay, Seed: *seed}
	var menuStats oracle.BotMenuStats
	if *botMenu {
		bcfg.Arm = func(rc oracle.RunConfig, seed uint64) oracle.RunConfig {
			return oracle.BotMenuCheck(rc, seed, &menuStats)
		}
	}
	res := scensuite.Run(c, cases, scensuite.NewTables(*cardsDir), bcfg, *workers)
	if *botMenu {
		menuStats.Print(os.Stderr)
	}
	report := scensuite.TSV(cases, res)
	if *out != "" {
		err = os.WriteFile(*out, report, 0o644)
	} else {
		_, err = os.Stdout.Write(report)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "scenbridge:", err)
		return 1
	}
	if *jsonOut != "" {
		f, err := os.Create(*jsonOut)
		if err != nil {
			fmt.Fprintln(os.Stderr, "scenbridge:", err)
			return 1
		}
		enc := json.NewEncoder(f)
		for _, r := range res {
			_ = enc.Encode(r)
		}
		f.Close()
	}
	if *writeBaseline != "" {
		if err := os.WriteFile(*writeBaseline, scensuite.BaselineTSV(res), 0o644); err != nil {
			fmt.Fprintln(os.Stderr, "scenbridge:", err)
			return 1
		}
	}
	fmt.Fprintln(os.Stderr, "scenbridge:", scensuite.Summary(res))
	if *baseline != "" {
		base, err := scensuite.ReadBaseline(*baseline)
		if err != nil {
			fmt.Fprintln(os.Stderr, "scenbridge:", err)
			return 2
		}
		regs, rises := scensuite.Compare(base, res)
		for _, r := range rises {
			fmt.Fprintln(os.Stderr, "scenbridge: rise:", r)
		}
		for _, r := range regs {
			fmt.Fprintln(os.Stderr, "scenbridge: REGRESSION:", r)
		}
		if len(regs) > 0 {
			return 1
		}
		return 0
	}
	for i := range res {
		if res[i].Verdict == oracle.BridgeDiverges {
			return 1
		}
	}
	return 0
}
