# Accelerate sgemm + signals on Apple silicon (2026-12-12)

Repro for the bug behind exp 090's failed launch: on this Mac (Apple silicon, SME/SME2, macOS 27.2.1), a signal delivered
to a thread while it is inside Accelerate's `cblas_sgemm` sometimes makes that call return wrong numbers (errors of
order 1, not rounding). Accelerate runs sgemm on the Mac's SME matrix unit; the corruption is consistent with the
matrix state not surviving signal delivery and return.

Go's runtime sends such signals itself (asynchronous preemption, SIGURG), so Go programs calling Accelerate through
cgo hit it without any signal of their own: this is how gorge-organic's Go network (gonet_gemm_darwin.go) got a
visibly wrong value about once per few thousand game openings at 8 cores.

```sh
cd tools/accelerate-signal && go build -o /tmp/accelsignal . 
GOMAXPROCS=3 nice -n 19 /tmp/accelsignal -workers 3 -secs 10                 # Go callers: a few bad calls
GODEBUG=asyncpreemptoff=1 GOMAXPROCS=3 /tmp/accelsignal -workers 3 -secs 10  # 0 bad
/tmp/accelsignal -mode c -workers 3 -secs 10 -sigus 200                      # pure C + empty SIGUSR1: many bad
/tmp/accelsignal -mode c -workers 3 -secs 10 -sigus 200 -mask                # signals blocked around sgemm: 0 bad
```

Measured 2026-12-12 (10 s each, machine shared; error threshold 1e-3 against a float64 reference):

| Variant | Calls | Wrong | Worst error |
|---|---:|---:|---:|
| Go, 1 caller | 237,360 | 0 | 1.4e-6 |
| Go, 3 callers | 663,287 / 458,759 / 536,332 | 17 / 18 / 12 | 2.2 |
| Go, 2 callers + 2 busy goroutines | 239,809 | 6 | 1.2 |
| Go, 3 callers, `GODEBUG=asyncpreemptoff=1` | 598,531 / 470,802 | 0 / 0 | 1.4e-6 |
| Go, 2 callers + 2 busy, `asyncpreemptoff=1` | 220,757 | 0 | 1.4e-6 |
| Go, `LockOSThread` | 549,377 / 210,045 (+2 busy) | 0 / 2 | 1.4 |
| C pthreads, no signals | 600,000 | 0 | 1.4e-6 |
| C pthreads, empty SIGUSR1 every 200 µs (23,452 sent) | 600,000 | 2,980 | 3.4 |
| C, 1 thread, SIGUSR1 every 200 µs (7,886 sent) | 200,000 | 982 | 3.0 |
| C pthreads, SIGUSR1 every 200 µs, signals blocked around sgemm | 600,000 | 0 | 1.4e-6 |
| Go, 3 callers, signals blocked around sgemm | 527,468 | 0 | 1.4e-6 |

Conclusions: concurrency is not needed (one C thread fails); Go is not needed (pure C fails); the trigger is a
signal landing during the call. Fixes: block signals around each sgemm call (`pthread_sigmask`, ~2% slower here), or
`GODEBUG=asyncpreemptoff=1` (covers Go's own signals only), or the plain-Go gemm (exact but ~9x slower per game).
