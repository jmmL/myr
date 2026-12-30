//go:build js && wasm

// The check that this bot is the one that was measured (play/botlist/parity), for the browser tests.
package main

import (
	"encoding/json"
	"syscall/js"
	"time"

	"battlesphere/botlist"
	"battlesphere/botlist/parity"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/organic"
)

// offerParity: gorgeParity(json) plays the parts of a file of play/parity and reports a line for each.
func offerParity(ar *organic.Arena, bot botlist.Spec) {
	js.Global().Set("gorgeParity", js.FuncOf(func(_ js.Value, a []js.Value) any {
		file := []byte(a[0].String())
		go func() {
			defer js.Global().Call("gorgeBenchLine", js.Null())
			defer func(limit time.Duration) { organic.WebTimeLimit = limit }(organic.WebTimeLimit)
			organic.WebTimeLimit = 0
			var f parity.File
			err := json.Unmarshal(file, &f)
			var lines []string
			if err == nil {
				var reg *cards.Registry
				if reg, err = cards.SharedCorpus("/cards"); err == nil {
					b := parity.Bot{Name: bot.Name, Arena: ar, Sims: bot.Sims, Cards: reg, Decks: "/decks"}
					lines, err = b.Check(&f)
				}
			}
			for _, l := range lines {
				benchLine("RESULT %s", l)
			}
			if err != nil {
				benchLine("parity failed: %v", err)
				return
			}
			benchLine("parity holds")
		}()
		return nil
	}))
}
