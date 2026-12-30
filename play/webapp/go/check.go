//go:build js && wasm

// The network check: known positions (/model/check.json, answers from the plain Go forward) through every way of
// computing the network, at start-up, again after the program's memory has grown, and after each of the bot's moves.
// A way that answers wrongly is logged and no longer used.
package main

import (
	"encoding/json"
	"fmt"
	"log"
	"math"
	"os"
	"runtime"
	"strings"

	"github.com/adams-shaun/gorge/organic"
)

type checkRow struct {
	Row  organic.Row
	Want []float32 // value, then the option scores
}

var (
	checkNet  *organic.GoNet
	checkRows []checkRow
	recording []checkRow
	checkBad  = map[string]bool{}
)

var ways = []string{organic.CheckC, organic.CheckBatch, organic.CheckGo}

// worst is the largest difference from want, and the answer there. Option scores are large numbers, so theirs is
// taken relative to their size.
func worst(got, want []float32) (d float64, g, w float32) {
	for i := range want {
		x := math.Abs(float64(got[i]-want[i])) / math.Max(1, math.Abs(float64(want[i])))
		if x > d || x != x {
			d, g, w = x, got[i], want[i]
		}
		if x != x {
			break
		}
	}
	return
}

// checkNetwork runs rows through every way and reports; a wrong way is switched off.
func checkNetwork(when string, rows []checkRow, quiet bool) {
	var said []string
	failed := false
	for _, way := range ways {
		var d float64
		var g, w float32
		for _, c := range rows {
			if x, gx, wx := worst(organic.NetAnswers(checkNet, way, c.Row), c.Want); x > d || x != x {
				d, g, w = x, gx, wx
			}
		}
		if d <= 2e-3 {
			said = append(said, fmt.Sprintf("%s ok (%.1g)", way, d))
			continue
		}
		said = append(said, fmt.Sprintf("%s WRONG (%v, should be %v)", way, g, w))
		failed = failed || !checkBad[way]
		checkBad[way] = true
	}
	if quiet && !failed {
		return
	}
	var ms runtime.MemStats
	runtime.ReadMemStats(&ms)
	log.Printf("network check, %s, %d MB: %s", when, ms.Sys>>20, strings.Join(said, "; "))
	switch {
	case checkBad[organic.CheckGo]:
		log.Print("network check: even plain Go is wrong: the bot's moves cannot be trusted on this device")
	case checkBad[organic.CheckC] || checkBad[organic.CheckBatch]:
		organic.UseGoForward()
		log.Print("network check: now computing in plain Go (several times slower)")
	}
}

var grown []byte

// startCheck loads the known positions and checks them, with grow before and after the memory grows.
func startCheck(n *organic.GoNet, grow bool) {
	checkNet = n
	b, err := os.ReadFile("/model/check.json")
	if err == nil {
		err = json.Unmarshal(b, &checkRows)
	}
	if err != nil {
		log.Printf("network check: no known positions: %v", err)
		return
	}
	checkNetwork("start", checkRows, false)
	if !grow {
		return
	}
	grown = make([]byte, 96<<20) // the memory grows here; the rest of loading then uses the room
	grown[len(grown)-1] = 1
	grown = nil
	checkNetwork("after the memory grew", checkRows, false)
}

// moveCheck is the short check after one of the bot's moves.
func moveCheck() {
	if len(checkRows) > 0 {
		checkNetwork("after a move", checkRows[:1], true)
	}
}

// record keeps a few of the positions the bot asks about, to make check.json from (CHECK_RECORD=1).
var asks int

func record(r organic.Row) {
	asks++
	if asks != 1 && asks != 3 && asks != 60 && asks != 400 {
		return
	}
	c := checkRow{Row: organic.Row{NTok: r.NTok, NOpt: r.NOpt, TokF: append([]float32{}, r.TokF...),
		TokI: append([]int32{}, r.TokI...), GloF: append([]float32{}, r.GloF...), GloI: append([]int32{}, r.GloI...),
		OptI: append([]int32{}, r.OptI...), OptF: append([]float32{}, r.OptF...), DeckI: append([]int32{}, r.DeckI...),
		DeckN: append([]float32{}, r.DeckN...)}}
	c.Want = organic.NetAnswers(checkNet, organic.CheckGo, c.Row)
	b, err := json.Marshal(c)
	if err != nil {
		log.Print(err)
		return
	}
	log.Print("CHECKROW " + string(b))
}
