// Repro for exp 090: is Accelerate's cblas_sgemm wrong (not just last-bit different) when Go goroutines call it
// concurrently? Fixed inputs, reference computed in plain Go (float64 accumulate), compare every call.
package main

/*
#cgo LDFLAGS: -framework Accelerate
#cgo CFLAGS: -DACCELERATE_NEW_LAPACK -O2
#include <Accelerate/Accelerate.h>
#include <pthread.h>
#include <math.h>
#include <signal.h>

static int masked;
static void gemm1(int m, int n, int k, const float* a, const float* b, float* c) {
	if (masked) {
		sigset_t all, old;
		sigfillset(&all);
		pthread_sigmask(SIG_BLOCK, &all, &old);
		cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, m, n, k, 1, a, k, b, k, 0, c, n);
		pthread_sigmask(SIG_SETMASK, &old, 0);
	} else {
		cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, m, n, k, 1, a, k, b, k, 0, c, n);
	}
}
static void setmasked(int v) { masked = v; }
static void sgemm(int m, int n, int k, const float* a, const float* b, float* c) { gemm1(m, n, k, a, b, c); }
// pure-C threaded variant: no Go runtime involved in the hot loop
typedef struct { int m, n, k, iters; const float *a, *b, *ref; float* c; double maxerr; long bad; } job;
static void* runjob(void* p) {
	job* j = (job*)p;
	for (int it = 0; it < j->iters; it++) {
		gemm1(j->m, j->n, j->k, j->a, j->b, j->c);
		double worst = 0;
		for (int i = 0; i < j->m * j->n; i++) { double e = fabs((double)j->c[i] - (double)j->ref[i]); if (e > worst) worst = e; }
		if (worst > 1e-3) j->bad++;
		if (worst > j->maxerr) j->maxerr = worst;
	}
	return 0;
}
#include <signal.h>
#include <unistd.h>
static volatile long nsig;
static void onsig(int s) { nsig++; }
static volatile int running;
static void* runjob2(void* p) { runjob(p); __sync_fetch_and_sub(&running, 1); return 0; }
// sigus > 0: the main thread sends SIGUSR1 (empty handler) to every worker every sigus microseconds
static long cthreads(int nt, job* jobs, int sigus) {
	pthread_t t[64];
	struct sigaction sa = {0};
	sa.sa_handler = onsig; sa.sa_flags = SA_RESTART; sigemptyset(&sa.sa_mask);
	sigaction(SIGUSR1, &sa, 0);
	running = nt;
	for (int i = 0; i < nt; i++) pthread_create(&t[i], 0, runjob2, &jobs[i]);
	while (sigus > 0 && running > 0) {
		for (int i = 0; i < nt; i++) pthread_kill(t[i], SIGUSR1);
		usleep(sigus);
	}
	for (int i = 0; i < nt; i++) pthread_join(t[i], 0);
	return nsig;
}
*/
import "C"

import (
	"flag"
	"fmt"
	"math"
	"math/rand"
	"runtime"
	"sync"
	"sync/atomic"
	"time"
	"unsafe"
)

type shape struct{ m, n, k int }

func main() {
	workers := flag.Int("workers", 3, "concurrent callers")
	secs := flag.Float64("secs", 20, "seconds")
	mode := flag.String("mode", "go", "go | lock (LockOSThread) | c (pthreads, no Go in the loop)")
	busy := flag.Int("busy", 0, "extra goroutines doing pure-Go work (more preemption pressure)")
	mask := flag.Bool("mask", false, "block all signals around each sgemm call")
	sigus := flag.Int("sigus", 0, "mode c: send SIGUSR1 to the workers every this many microseconds (0: none)")
	flag.Parse()
	if *mask {
		C.setmasked(1)
	}
	// a5-like shapes: tokens x (d=64) times weights (out x 64): qkv 192, ff 128, d 64, and a tall one
	shapes := []shape{{40, 192, 64}, {40, 128, 64}, {40, 64, 128}, {96, 64, 64}, {12, 64, 64}}
	r := rand.New(rand.NewSource(1))
	type mats struct {
		s      shape
		a, b   []float32
		ref    []float32
	}
	var ms []mats
	for _, s := range shapes {
		a := make([]float32, s.m*s.k)
		b := make([]float32, s.n*s.k)
		for i := range a {
			a[i] = float32(r.NormFloat64())
		}
		for i := range b {
			b[i] = float32(r.NormFloat64() * 0.1)
		}
		ref := make([]float32, s.m*s.n)
		for i := 0; i < s.m; i++ {
			for j := 0; j < s.n; j++ {
				var acc float64
				for l := 0; l < s.k; l++ {
					acc += float64(a[i*s.k+l]) * float64(b[j*s.k+l])
				}
				ref[i*s.n+j] = float32(acc)
			}
		}
		ms = append(ms, mats{s, a, b, ref})
	}
	if *mode == "c" {
		iters := int(*secs * 20000)
		jobs := make([]C.job, *workers)
		cs := make([][]float32, *workers)
		for w := range jobs {
			m := ms[w%len(ms)]
			cs[w] = make([]float32, m.s.m*m.s.n)
			// C memory copies so nothing Go-owned is touched from pthreads
			ca := C.malloc(C.size_t(4 * len(m.a)))
			cb := C.malloc(C.size_t(4 * len(m.b)))
			cr := C.malloc(C.size_t(4 * len(m.ref)))
			cc := C.malloc(C.size_t(4 * len(m.ref)))
			copy(unsafe.Slice((*float32)(ca), len(m.a)), m.a)
			copy(unsafe.Slice((*float32)(cb), len(m.b)), m.b)
			copy(unsafe.Slice((*float32)(cr), len(m.ref)), m.ref)
			jobs[w] = C.job{m: C.int(m.s.m), n: C.int(m.s.n), k: C.int(m.s.k), iters: C.int(iters),
				a: (*C.float)(ca), b: (*C.float)(cb), ref: (*C.float)(cr), c: (*C.float)(cc)}
		}
		t0 := time.Now()
		ns := C.cthreads(C.int(*workers), &jobs[0], C.int(*sigus))
		var bad int64
		worst := 0.0
		for _, j := range jobs {
			bad += int64(j.bad)
			worst = math.Max(worst, float64(j.maxerr))
		}
		fmt.Printf("mode=c workers=%d sigus=%d signals=%d calls=%d bad=%d maxerr=%.3g wall=%.1fs\n", *workers, *sigus, int64(ns), *workers*iters, bad, worst, time.Since(t0).Seconds())
		return
	}
	var calls, bad atomic.Int64
	var worstBits atomic.Uint64
	stop := make(chan struct{})
	var wg sync.WaitGroup
	for b := 0; b < *busy; b++ {
		go func() {
			x := 1.0
			for {
				select {
				case <-stop:
					return
				default:
				}
				for i := 0; i < 1e5; i++ {
					x = x*1.0000001 + 1e-9
				}
			}
		}()
	}
	for w := 0; w < *workers; w++ {
		wg.Add(1)
		go func(w int) {
			defer wg.Done()
			if *mode == "lock" {
				runtime.LockOSThread()
			}
			c := make([]float32, 96*192)
			for it := 0; ; it++ {
				select {
				case <-stop:
					return
				default:
				}
				m := ms[(w+it)%len(ms)]
				out := c[:m.s.m*m.s.n]
				C.sgemm(C.int(m.s.m), C.int(m.s.n), C.int(m.s.k), (*C.float)(unsafe.Pointer(&m.a[0])),
					(*C.float)(unsafe.Pointer(&m.b[0])), (*C.float)(unsafe.Pointer(&out[0])))
				worst := 0.0
				for i, v := range out {
					worst = math.Max(worst, math.Abs(float64(v)-float64(m.ref[i])))
				}
				calls.Add(1)
				if worst > 1e-3 {
					if bad.Add(1) <= 3 {
						fmt.Printf("  bad call: shape %v maxerr %.4g\n", m.s, worst)
					}
				}
				for {
					old := worstBits.Load()
					if worst <= math.Float64frombits(old) || worstBits.CompareAndSwap(old, math.Float64bits(worst)) {
						break
					}
				}
			}
		}(w)
	}
	time.Sleep(time.Duration(*secs * float64(time.Second)))
	close(stop)
	wg.Wait()
	fmt.Printf("mode=%s workers=%d busy=%d calls=%d bad=%d (%.2g%%) maxerr=%.3g\n", *mode, *workers, *busy, calls.Load(),
		bad.Load(), 100*float64(bad.Load())/float64(max(calls.Load(), 1)), math.Float64frombits(worstBits.Load()))
}
