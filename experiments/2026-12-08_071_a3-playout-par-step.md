---
id: 2026-12-08_071_a3-playout-par-step
date: 2026-12-08
agent: Claude
lane: bench
status: keep
branch_or_commit: "gorge-organic organic-local 0d22ade510; library organic/liborganic-071.dylib; top repo fe58e1a (scripts)"
seed: 2034
budget_wall_h: 0.35
budget_cpu_h: 1.5
games: 22
records: 0
artifacts: organic/runs/071-par-step/
---

# a3-playout-par-step: step a3's imagined games on several goroutines

Infra + timing, speed only (no strength evals). Started from a side session of the a-line work, 2026-12-08.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** 065 (§5) timed a3 + play-out search at 144 play-outs per candidate as E + M / goroutines per
  searched decision, with E = 212 ms of serial engine work (dealing each imagined world, stepping it, encoding its
  positions) on the game's own goroutine and M = 878 ms of Go model work. The imagined games are independent, so
  stepping them on K worker goroutines (each with its own fork pool and dealer, each answering its own rows in Go)
  should cut E about K-fold and remove the wait between "step all rows" and "answer all rows".
- **Expected delta:** Go 8 goroutines ~130 ms per searched decision at 144/cand (065: 322 ms), about 2.8x Python's
  best (4 torch threads, ~370 ms).
- **Deployment mode:** a3 + play-out search, one game at a time (the arena's setting); speed only.
- **Single variable changed:** play-out rows stepped on K goroutines instead of one. Results per play-out must not
  depend on K (same deals, same random streams, sums taken in play-out order).
- **Decision rule:** K = 1 and K = 4 must give identical picks and stats (test) and the race detector must pass
  before any timing. Then: Go 8 at least 1.5x faster than Python 4 at 144/cand → parallel stepping becomes the
  default for Go play-out seats (arena, evals) and later play-out counts are sized against it.

## 2. Setup & Reproducibility
- **Code / Config:** `gorge-organic` branch `organic-local` @ `0d22ade510`, `organic/playout.go`:
  - A slot's `PlayoutRows` rows are split among `Config.PlayoutWorkers` workers (row r → worker r mod W; default
    `GoThreads`, at least 1, at most the row count). Each worker has its own `dirac.NewForkPool()` (a pool must stay
    on one goroutine), its own world dealer (`search.Searcher`: `DealWorld` writes the searcher's scratch, so it is
    not goroutine-safe; the closed-list belief it reads is shared and read-only) and its own counters, added to the
    slot's after each decision.
  - Jobs (candidate c, play-out k) are handed out from one atomic counter. Play-out k's world comes from
    `RedealSeed(ds, k)` and its policy samples from a stream seeded by (ds, k), so a job plays the same game on any
    worker or row. Each job's score goes to its own slot of an array and Q sums over jobs in job order, so even the
    float sums don't depend on finishing order.
  - With a Go network the workers answer their own rows as they ask (no round barrier, no waiting for the other
    workers); without one (Python answers), each round the workers step their rows in parallel and the slot parks
    once, as before. `goAnswerRows` (rows answered on `GoThreads` goroutines after a serial engine pass) is gone.
  - Test hook `Env.pickHook` (every choice and its Q sums); `gemmPlain` (tests: the plain-Go gemm on darwin).
- **Library:** `organic/liborganic-071.dylib` (`go build -buildmode=c-shared -o ../organic/liborganic-071.dylib
  ./organic/cmd/liborganic` from `gorge-organic`). `organic/liborganic.dylib` is untouched.
- **Scripts (top repo):** `organic/playout_eval.py --po-workers W` (0: library default); `organic/time_065.sh` takes
  `ORGANIC_LIB`, `OUT` and `PO_WORKERS` overrides (defaults unchanged).
- **Exact command** (quiet machine, lock `bench-playout-par` held, launched through `run_logged.sh ... timing`):
  `organic/runs/071-par-step/timing.sh`, i.e. `ORGANIC_LIB=organic/liborganic-071.dylib OUT=organic/runs/071-par-step
  organic/time_065.sh {go8 144 2 | py4 144 2 | go1/go4/go10 144 1}`, `PO_WORKERS=8 ... py4 144 1`, and the old
  library `organic/liborganic-065.dylib ... go8 144 1` as a same-session baseline. Then by hand: `KMP_BLOCKTIME=0
  OMP_WAIT_POLICY=PASSIVE PO_WORKERS={1,8} ... py4 144 1` (out `organic/runs/071-par-step/blocktime0`). Settings as
  the crowned bot: 128 rows, tau 0.02, turns 2, depth 40, cap 16; a3 + play-out search vs a3 raw, held-out deals of
  seed 2034, pairs 0-1, one game at a time.
- **Hidden-information check:** `PASS`: `TestPlayout`, `TestPlayoutVsRootPar`, `TestPlayoutBothSeats` and the new
  `TestPlayoutWorkers` (at 1 and 4 workers) check every position the play-outs encode.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 0.35 | 15:54-16:17 UTC timing, one process at a time; tests before (nice 19, beside 070) |
| CPU time (h) | ~1.5 | estimate: ~20 min of 4-8 busy cores |
| Games | 22 | 11 seat-swapped pairs, one game at a time |
| Decisions / records | 2,707 searched decisions timed | no records |
| Stalls / errors | none | |

## 4. Game-Play Evaluation Results
None: speed only. Picks don't depend on the worker count (test), so strength is unchanged at a given play-out count.

## 5. Diagnostics & Mechanism Findings
Milliseconds per searched decision, a3 + play-out search at 144 per candidate, one game at a time, quiet machine
(this Mac: 4 performance cores + 6 efficiency cores):

| Setting | Pair 0 (271 dec.) | Pair 1 (148) | Weighted |
|---|---:|---:|---:|
| Python, 4 torch threads (071 library, 1 worker) | 390.2 | 348.9 | **375.6** |
| Python, 4 torch threads, 8 stepping workers | 382.6 | | |
| Go, 1 goroutine (071) | 1,098.2 | | |
| Go, 4 goroutines (071) | 337.8 | | |
| **Go, 8 goroutines (071)** | **224.2** | **200.0** | **215.7** |
| Go, 10 goroutines (071) | 240.0 | | |
| Go, 8 goroutines, old library (065), same session | 359.5 | | |
| (065's table, old library: Go 1 / 4 / 8) | 1,089.2 / 432.6 / 321.7 | | |

- **Speed: Go 8 is 1.74x Python 4** (215.7 vs 375.6 ms, weighted over both pairs), up from 065's 1.20x; 1.60x
  faster than the old library's Go 8 in the same session (224 vs 360 ms on pair 0). Clears the 1.5x rule.
- **Model work hits the machine's limit, not the code's.** a3's Go forward pass alone, N goroutines in parallel on
  the parity positions: 15.5k evaluations/s at 1, 59.5k at 4 (3.8x: the 4 performance cores), 83.4k at 8 (5.4x),
  93.2k at 10 (6.0x). The 6 efficiency cores add about half a performance core each. Go 1 at 1,098 ms divided by
  5.4 is 203 ms, so Go 8 at 224 ms is ~90% of what 8 goroutines can give. Go 10 is slower than Go 8 (240 ms): the
  game's own goroutine and the OS need a core.
- **Correction to 065's reading.** 065 fit Go time as E + M / goroutines and read E = 212 ms as serial engine work
  (dealing, stepping, encoding). With Python answering, 8 stepping workers save only ~8-18 ms per decision (390 →
  383; 394 → 377 with torch's thread spinning off), so stepping the imagined games is a small share. Most of 065's
  "E" was the old Go path's waiting: each round, rows were split evenly across goroutines and the round waited for
  the slowest, which on this Mac is a goroutine on an efficiency core (about half speed), plus the serial step pass
  in between. Workers that take play-outs from a shared queue and answer their own rows without a round barrier
  let fast cores do more of the work. (This split is inferred from the timings above, not profiled.)
- **Python is bounded by its round trips**, not by the engine: parallel stepping doesn't help it (kept as an option,
  `--po-workers`, default 1 there).
- **What it means for the budget.** At 144 per candidate the crowned bot now thinks ~0.22 s per searched decision
  with Go on 8 goroutines (quiet machine). Not timed at the arena's 5 goroutines. 070 found that 340 per candidate
  instead of 144 changed little (51% over 50 pairs), so this buys time more than strength for now.
- **Apple Accelerate is not bit-reproducible under concurrent calls.** With several goroutines calling `cblas_sgemm`
  at once, a3's logits and value differ in the last bits (~1e-6) from run to run, also with Accelerate's own
  threading switched off (`BLASSetThreading`); one caller at a time is reproducible, on fast or slow cores alike.
  This already applies to every multi-goroutine Go run (069, 070's many game slots). It changes nothing in strength,
  but exact-repeat checks of Go-answered runs must use the plain-Go gemm (`gemmPlain`, tests). Switching Accelerate
  to single-threaded process-wide was tried and dropped: PyTorch links Accelerate too.

## 6. Verdict & Follow-Up
- **Verdict:** `keep` (infra). Parallel stepping is the default for Go play-out seats (`PlayoutWorkers` follows
  `GoThreads`); same picks at any worker count; Go 8 is 1.74x Python 4 at 144 per candidate (rule: 1.5x).
- **Not done here:** the arena (`play/play-aline.sh`) and `organic/liborganic.dylib` still run the old code; whoever
  manages them can rebuild from `0d22ade510` (same moves, faster). The arena's 5-goroutine setting was not retimed.
- **Next:** if more play-outs per move are wanted, the limit is now the cores (4 fast + 6 slow): batching several
  rows per forward pass, or the Neural Engine (073), would cut model time further.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-08 15:54 UTC: arm timing started (pid 45468): organic/runs/071-par-step/timing.sh
- 2026-12-08 16:09 UTC: arm timing exited 0 after 0.25 wall-h
- 2026-12-08 16:09 UTC: last arm exited: INDEX status set to needs-writeup
