//go:build wasm && kern

package organic

import (
	"os"
	"time"
)

// The browser runs one thread: a long search would leave the page's requests unanswered, so every so often the
// network's products sleep for a moment, which hands the thread back to the worker's event loop.
var (
	yieldAt    time.Time
	yieldCount int
	noYield    = os.Getenv("WEB_NOYIELD") == "1"
)

func webYield() {
	if yieldCount++; yieldCount%64 == 0 {
		webYieldNow()
	}
}

// webYieldNow is webYield for work that takes milliseconds at a time, where asking for the time costs nothing.
func webYieldNow() {
	if !noYield && time.Since(yieldAt) > 150*time.Millisecond {
		time.Sleep(time.Millisecond)
		yieldAt = time.Now()
	}
}

// The Go forward's products are Go's own. kern.wasm's products gave wrong answers on an iPhone once the program's
// memory had grown (iOS 27.2, 24 Dec 2026), though its whole forward, which search uses, stayed right. Only the
// opening rule reads the Go forward in this build, a few times a game, so its speed hardly matters.

func gemmNT(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	if m == 0 || n == 0 {
		return
	}
	webYield()
	plainGemmNT(m, n, k, a, lda, b, ldb, beta, c, ldc)
}

func gemmNN(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	if m == 0 || n == 0 {
		return
	}
	plainGemmNN(m, n, k, a, lda, b, ldb, beta, c, ldc)
}

func attnSegs(qkv, out, att []float32, segs []int32, H, d int) { attnSegsGo(qkv, out, att, segs, H, d) }
