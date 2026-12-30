//go:build darwin && cgo && !openblas

package organic

import (
	"math"
	"math/rand"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// TestGemmUnderPreemption (exp 090): Accelerate's sgemm interrupted by a signal can return wrong numbers on the Mac;
// gemmNT/gemmNN block signals for the call. Several goroutines multiply fixed a5-sized matrices while busy goroutines
// force Go's preemption signals; every result must match the plain-Go gemm. Before the fix this found ~2 wrong calls
// per second at 3 callers.
func TestGemmUnderPreemption(t *testing.T) {
	if testing.Short() {
		t.Skip("timed stress test")
	}
	type mats struct {
		m, n, k   int
		a, b, ref []float32
	}
	r := rand.New(rand.NewSource(1))
	var ms []mats
	for _, s := range [][3]int{{40, 192, 64}, {40, 128, 64}, {40, 64, 128}, {96, 64, 64}} {
		m, n, k := s[0], s[1], s[2]
		a, b, ref := make([]float32, m*k), make([]float32, n*k), make([]float32, m*n)
		for i := range a {
			a[i] = float32(r.NormFloat64())
		}
		for i := range b {
			b[i] = float32(r.NormFloat64() * 0.1)
		}
		plainGemmNT(m, n, k, a, k, b, k, 0, ref, n)
		ms = append(ms, mats{m, n, k, a, b, ref})
	}
	stop := make(chan struct{})
	var wg sync.WaitGroup
	var calls, bad atomic.Int64
	for w := 0; w < 4; w++ {
		wg.Add(2)
		go func() { // busy: keeps the scheduler preempting
			defer wg.Done()
			x := 1.0
			for {
				select {
				case <-stop:
					_ = x
					return
				default:
				}
				for i := 0; i < 100000; i++ {
					x = x*1.0000001 + 1e-9
				}
			}
		}()
		go func(w int) {
			defer wg.Done()
			c := make([]float32, 96*192)
			for it := 0; ; it++ {
				select {
				case <-stop:
					return
				default:
				}
				m := ms[(w+it)%len(ms)]
				out := c[:m.m*m.n]
				gemmNT(m.m, m.n, m.k, m.a, m.k, m.b, m.k, 0, out, m.n)
				calls.Add(1)
				for i, v := range out {
					if math.Abs(float64(v-m.ref[i])) > 1e-3 {
						bad.Add(1)
						break
					}
				}
			}
		}(w)
	}
	time.Sleep(4 * time.Second)
	close(stop)
	wg.Wait()
	t.Logf("%d calls, %d wrong", calls.Load(), bad.Load())
	if bad.Load() > 0 {
		t.Fatalf("%d of %d sgemm calls returned wrong results", bad.Load(), calls.Load())
	}
}
