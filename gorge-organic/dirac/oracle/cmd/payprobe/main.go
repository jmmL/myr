// Command payprobe reads positions (a JSON list of oracle.PayProbe) and writes,
// one JSON line each, every play dirac offers a trained bot there and every way
// to make it (dirac/oracle/payprobe.go). dirac/support/paycheck judges them.
//
//	go run ./dirac/oracle/cmd/payprobe probes.json > out.jsonl
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/dirac/oracle/scensuite"
)

func main() {
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "usage: payprobe probes.json")
		os.Exit(2)
	}
	raw, err := os.ReadFile(os.Args[1])
	check(err)
	var probes []oracle.PayProbe
	check(json.Unmarshal(raw, &probes))
	dir, err := cardset.CorpusDir()
	check(err)
	c, err := oracle.OpenCorpus(dir, "")
	check(err)
	tables := scensuite.NewTables(dir)
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	e := json.NewEncoder(w)
	for i := range probes {
		check(e.Encode(c.ProbePayments(&probes[i], tables.Set)))
	}
}

func check(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, "payprobe:", err)
		os.Exit(2)
	}
}
