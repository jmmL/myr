//go:build js && wasm

// The second engine (organic/helper.go): this program again, in a worker of its own, started by the page with
// config.Helper set. The two talk over a message port that the page gives each worker.
package main

import (
	"log"
	"runtime"
	"syscall/js"

	"github.com/adams-shaun/gorge/organic"
)

// link is this program's end of the port. worker.js calls gorgeLinkIn with each message, and with null when the other
// end is gone.
func link() *organic.Link {
	l := organic.NewLink(func(b []byte) {
		u := js.Global().Get("Uint8Array").New(len(b))
		js.CopyBytesToJS(u, b)
		js.Global().Call("gorgeLinkOut", u)
	})
	js.Global().Set("gorgeLinkIn", js.FuncOf(func(_ js.Value, a []js.Value) any {
		if a[0].IsNull() {
			l.Close()
			return nil
		}
		b := make([]byte, a[0].Length())
		js.CopyBytesToGo(b, a[0])
		l.Receive(b)
		return nil
	}))
	return l
}

// useHelper lets ar's searches use the second engine once the page starts one, and tells the page when to end it.
func useHelper(ar *organic.Arena, build string) *organic.Helper {
	h := ar.UseHelper(link(), build)
	h.Dropped = func(why string) { js.Global().Call("gorgeSecondOff", why) }
	return h
}

// serveHelper plays the main engine's imagined games for as long as the page lives.
func serveHelper(ar *organic.Arena, build string) error {
	runtime.GC() // the loading's garbage: memory is what the phone is short of
	checkNetwork("second engine", checkRows, false)
	bad := len(checkBad) // a way found wrong by now is no longer used: only new faults count
	rested := make(chan struct{}, 1)
	js.Global().Set("gorgeRested", js.FuncOf(func(js.Value, []js.Value) any {
		rested <- struct{}{}
		return nil
	}))
	l := link()
	js.Global().Call("gorgeReady")
	var ms runtime.MemStats
	runtime.ReadMemStats(&ms)
	log.Printf("second engine: up, %d MB", ms.Sys>>20)
	return ar.ServeHelper(l, build, func() {
		js.Global().Call("gorgeRest") // answers gorgeRested as soon as the messages before it are in
		<-rested
	}, func() bool {
		moveCheck()
		return len(checkBad) == bad
	})
}
