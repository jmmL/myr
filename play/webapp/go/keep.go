//go:build js && wasm

package main

import (
	"encoding/json"
	"strconv"
	"syscall/js"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/server/host"
)

// keepGames hands the answered decisions of a game to the page as they are made, and takes them back when the page
// remakes the same game after the phone closed it. A table seed goes as text: it does not fit a JavaScript number.
func keepGames() {
	host.SaveIntents = func(seed uint64, ins []decision.Intent) {
		var b []byte
		if ins != nil {
			var err error
			if b, err = json.Marshal(ins); err != nil {
				return
			}
		}
		js.Global().Call("gorgeSave", strconv.FormatUint(seed, 10), string(b))
	}
	host.ResumeIntents = func(seed uint64) (ins []decision.Intent) {
		s := js.Global().Call("gorgeResume", strconv.FormatUint(seed, 10)).String()
		if s != "" && json.Unmarshal([]byte(s), &ins) != nil {
			return nil
		}
		return ins
	}
}
