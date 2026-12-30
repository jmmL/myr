//go:build js && wasm

// The speed test: the bot plays both seats of fixed games until it has made `counted` choices, and reports each
// move's time and where the time went. The games are fixed; browser engines round differently (Chromium and WebKit
// gave different moves), so compare runs from the same device.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"hash/fnv"
	"os"
	"path"
	"runtime"
	"runtime/metrics"
	"slices"
	"syscall/js"
	"time"

	"github.com/adams-shaun/gorge/bots"
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/organic"
)

// counted is the number of moves with a choice the test plays. It is a count, never a time: a rule that counted only
// moves slower than 50 ms played further on a faster phone, so its "moves played" differed from a slower machine's
// and looked like wrong arithmetic (24 Dec 2026).
const usualMoves = 120

var counted = usualMoves // ?moves=N for a longer test, whose moves have a hash of their own

func benchLine(format string, a ...any) {
	js.Global().Call("gorgeBenchLine", fmt.Sprintf(format, a...))
	time.Sleep(time.Millisecond) // let the worker deliver it
}

func gcCPU() float64 {
	s := []metrics.Sample{{Name: "/cpu/classes/gc/total:cpu-seconds"}}
	metrics.Read(s)
	if s[0].Value.Kind() != metrics.KindFloat64 {
		return 0
	}
	return s[0].Value.Float64()
}

func offerBench(bot, set string) {
	running := false
	js.Global().Set("gorgeBench", js.FuncOf(func(js.Value, []js.Value) any {
		if running {
			return nil
		}
		running = true
		go func() {
			defer func() { running = false; js.Global().Call("gorgeBenchLine", js.Null()) }()
			defer func() {
				if x := recover(); x != nil {
					benchLine("speed test failed: %v", x)
				}
			}()
			if err := bench(bot, set); err != nil {
				benchLine("speed test failed: %v", err)
			}
		}()
		return nil
	}))
}

func bench(bot, set string) error {
	limit := organic.WebTimeLimit
	organic.WebTimeLimit = 0
	defer func() { organic.WebTimeLimit = limit }()
	reg, err := cards.SharedCorpus("/cards")
	if err != nil {
		return err
	}
	e, err := adapter.New([]string{set}, reg, dirac.SurfaceAutopay)
	if err != nil {
		return err
	}
	files, err := os.ReadDir("/decks")
	if err != nil || len(files) < 2 {
		return fmt.Errorf("decks: %v", err)
	}
	var decks [][]*cards.Card
	for _, f := range files[:2] {
		_, d, err := deck.Load(reg, path.Join("/decks", f.Name()))
		if err != nil {
			return err
		}
		decks = append(decks, d)
	}
	entry, ok := bots.Lookup(bot)
	if !ok {
		return fmt.Errorf("no bot %s", bot)
	}
	checkNetwork("speed test", checkRows, false)
	benchLine("speed test: %s, decks %s and %s, %d moves with a choice", bot, files[0].Name(), files[1].Name(), counted)

	n0, c0, r0, o0 := organic.Split()
	h0 := helper.St
	gc0 := gcCPU()
	var ms0, ms runtime.MemStats
	runtime.ReadMemStats(&ms0)
	picks := fnv.New64a()
	var times []float64
	var total float64
	for gi := 0; len(times) < counted && gi < 40; gi++ {
		gm, err := e.New(game.Config{Seed: uint64(245 + gi), Names: []string{"p0", "p1"}, Decks: decks, Mulligans: 2, AutoTrample: true, OfferAll: 3, KeepHand: 3}) // both seats are c1, with its two switches
		if err != nil {
			return err
		}
		g := gm.(*adapter.Game)
		var seats [2]interface {
			DecideGame(context.Context, game.Game, decision.Decision) (decision.Intent, error)
		}
		for p := range seats {
			s, err := entry.New(bots.Options{Seed: uint64(1 + p + 10*gi)})
			if err != nil {
				return err
			}
			seats[p] = s.(interface {
				DecideGame(context.Context, game.Game, decision.Decision) (decision.Intent, error)
			})
		}
		for n := 0; g.Pending() != nil && n < 3000 && len(times) < counted; n++ {
			d := g.Pending().Clone()
			began := time.Now()
			in, err := seats[d.Player].DecideGame(context.Background(), g.Fork(), *d)
			if err != nil {
				return err
			}
			t := time.Since(began).Seconds()
			if err := g.Submit(in); err != nil {
				return err
			}
			b, _ := json.Marshal(in)
			picks.Write(b)
			if len(d.Options) > 1 {
				times = append(times, t)
				total += t
				benchLine("move %d of %d: %.2f s (%s, %d options)", len(times), counted, t, d.Kind, len(d.Options))
			}
		}
	}
	if len(times) == 0 {
		return fmt.Errorf("no moves")
	}
	n1, c1, r1, o1 := organic.Split()
	gc := gcCPU() - gc0
	runtime.ReadMemStats(&ms)
	slices.Sort(times)
	share := func(ns int64) float64 { return float64(ns) / 1e9 / total * 100 }
	rest := total - float64(n1-n0+c1-c0+r1-r0+o1-o0)/1e9
	benchLine("RESULT %d moves in %.1f s: mean %.2f s, median %.2f s, slowest %.2f s", len(times), total, total/float64(len(times)), times[len(times)/2], times[len(times)-1])
	// Reporting only: instant moves would drown the searched ones, and which moves are over 50 ms depends on the
	// device, so this line never changes which moves are played.
	if i, _ := slices.BinarySearch(times, 0.05); i < len(times) {
		s := times[i:]
		var sum float64
		for _, t := range s {
			sum += t
		}
		benchLine("RESULT searched moves (over 50 ms): %d, mean %.2f s, median %.2f s", len(s), sum/float64(len(s)), s[len(s)/2])
	}
	benchLine("RESULT split: network %.0f%%, rules %.0f%%, listing options %.0f%%, copying and dealing %.0f%%, rest %.0f%%",
		share(n1-n0), share(r1-r0), share(o1-o0), share(c1-c0), rest/total*100)
	benchLine("RESULT memory clean-up %.1f s (%.0f%%, overlaps the split), %d rounds, %d MB allocated; Go holds %d MB",
		gc, gc/total*100, ms.NumGC-ms0.NumGC, (ms.TotalAlloc-ms0.TotalAlloc)>>20, ms.Sys>>20)
	if h := helper.St; h.Helped > h0.Helped {
		benchLine("RESULT second engine: in %d of %d searches, played %.0f%% of their imagined games, waited for %.2f s, late %d times",
			h.Helped-h0.Helped, h.Searches-h0.Searches, 100*float64(h.Remote-h0.Remote)/float64(max(h.Jobs-h0.Jobs, 1)),
			(h.Wait - h0.Wait).Seconds(), h.Lates-h0.Lates)
	} else {
		benchLine("RESULT second engine: not used %s", helper.State())
	}
	benchLine("RESULT moves played: %x", picks.Sum64())
	if s := organic.CheckSummary(); s != "" {
		benchLine("RESULT %s", s)
	}
	return nil
}
