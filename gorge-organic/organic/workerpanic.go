package organic

// Panics on a search's own goroutines (24 Dec engine review, finding 8). runSlot recovers an engine panic so that a
// rare rules-kernel bug ends one game (recoverSlot), but recover only sees its own goroutine: with several play-out
// workers, or root-parallel trees, a panic inside an imagined game killed the whole process. Those goroutines now
// keep the first panic, and the goroutine that waits for them raises it again, where the caller can recover it.

import (
	"fmt"
	"runtime/debug"
	"sync"
)

// workerPanic is a panic carried from a search goroutine to the one that waits for it, with the stack it came from.
type workerPanic struct {
	val   any
	stack []byte
}

// String is the message a panic on the caller's own goroutine would have had.
func (p *workerPanic) String() string { return fmt.Sprint(p.val) }

// workerPanics holds the first panic of one group of goroutines. The zero value is ready.
type workerPanics struct {
	once  sync.Once
	first *workerPanic
}

// catch is deferred on each goroutine, so that it runs before the goroutine reports that it is done. onPanic (may be
// nil) runs when there was a panic.
func (w *workerPanics) catch(onPanic func()) {
	r := recover()
	if r == nil {
		return
	}
	st := debug.Stack()
	w.once.Do(func() {
		p, ok := r.(*workerPanic) // raised by a search inside this one: keep the first stack
		if !ok {
			p = &workerPanic{r, st}
		}
		w.first = p
	})
	if onPanic != nil {
		onPanic()
	}
}

// raise panics with the first panic caught, if any. The goroutines must be done.
func (w *workerPanics) raise() {
	if w.first != nil {
		panic(w.first)
	}
}

// panicStack is the stack of the panic r: a search goroutine's own, or the current one.
func panicStack(r any) []byte {
	if p, ok := r.(*workerPanic); ok {
		return p.stack
	}
	return debug.Stack()
}
