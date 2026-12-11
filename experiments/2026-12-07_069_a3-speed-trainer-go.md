---
id: 2026-12-07_069_a3-speed-trainer-go
date: 2026-12-07
agent: Claude
lane: bench
status: keep
branch_or_commit: "top repo (organic/model.py, train.py, prof_train.py, export_go.py, time_gonet.py); gorge-organic organic-local (organic/gonet*.go + GoNet hooks in env.go, search.go, playout.go, rootpar.go)"
seed: 0
budget_wall_h: 3.00
budget_cpu_h: 3.00
games: "0 scored (1,000-game profile batch; 4 timing games)"
records: 123313
artifacts: organic/runs/069-speed/ (a3.orgw, a3.parity.npz); organic/liborganic-069.dylib
---

# a3 speed: trainer profile and fixes, a3 inference in Go

Asked by the user on 2026-12-07 ("profile and Go first"), after the research-ideas review: (A) 055 spent most of its
wall time in the training step, not in self-play; (B) a3 + search pays a Go–Python round trip per simulation
(~1.25 ms/sim against g011's ~0.14 ms).

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** (A) the PPO update is slow because of padding, and can be made faster without changing the math.
  (B) a pure Go forward pass of a3 removes the round trip and multiplies a3 + search's simulations per second.
- **Expected delta (INDEX `predicted`):** (A) update 2.5× faster; (B) Go sims/s 6× the bridge at 1 thread.
- **Deployment mode:** none: no strength claim. Strength at equal time follows in 065-style evals.
- **Single variable changed:** implementation only. Every change is checked to give the same outputs (below).

## 2. Setup & Reproducibility
- **Machine state:** every timing so far ran at `nice 19` while 060 stage 2 and 3 held all 10 cores (load average
  12–19). Before/after pairs were interleaved so both sides saw the same load; absolute numbers are not
  quiet-machine numbers.
- **Trainer profile:** `organic/prof_train.py --collect` (a3 self-play, 1,000 games, 123,313 rows, seed 11), then
  `organic/prof_train.py --batch B --device mps --epochs 1 [--old]`. `--old` runs the model code from 6abe26c and
  the single padded pass train.py used before this change.
- **Go export:** `python organic/export_go.py organic/runs/055-wide/final.pt organic/runs/069-speed/a3.orgw`
  (also writes 64 recorded positions with PyTorch's outputs for the parity test).
- **Go parity and speed:** `ORGW=.../a3.orgw go test ./organic -run 'GoNetParity|Erf32' -bench GoNet` in
  gorge-organic.
- **End-to-end timing:** `ORGANIC_LIB=organic/liborganic-069.dylib python organic/time_gonet.py organic/runs/055-wide
  --orgw organic/runs/069-speed/a3.orgw --sims 100 --pairs 1` and `--playout 16 --playout-rows 64 --modes py go4 go8`.
- **Hidden-information check:** N/A for (A). (B) reads exactly the encoded rows the Python bridge reads (the same
  redacted view), so nothing new reaches the model.

## 3. What was found and changed

### A. Trainer
Where one epoch's time went (MPS, a3, 61 minibatches of 2,048 rows):

| Part | Before |
|---|---:|
| building padded tensors + copy | 12.5 s |
| card encoder | 1.6 s |
| forward | 26.3 s |
| backward | 31.9 s |
| optimiser step | 1.5 s |

- Padding: only 36% of token slots and **5%** of option slots hold real data (rows average 3.1 options, but a
  minibatch pads to its longest list, on average 56).
- On MPS the cost is kernel time at these shapes, not dispatch: a big matmul runs at 1.46 TFLOP/s and a tiny op costs
  13 µs, but this model's minibatch reaches ~150 GFLOP/s.
- Two lookups were very slow with backward on MPS: `torch.gather` on an index expanded to the width (38.6 ms vs
  6.5 ms as a flat row lookup) and `table[idx]` (9 ms vs 3 ms for `F.embedding`).

Changes (all same outputs):
1. `model.py`: score only real options (scatter into a −inf row afterwards); pointer lookups and card/ability lookups
   via `F.embedding`; a written-out encoder (`Model.encode`, same weights, plain matrix attention with a broadcast
   mask) used in training mode only. Acting and search keep `self.trunk`.
2. `train.py`: `forward_rows` sorts each minibatch by token count and runs it in `--len-chunks` pieces (default 4),
   each padded to its own longest row, with one card-encoder pass shared by the pieces.

Parity (2,048 real positions, a3 weights, old model code vs new, training mode): logits and values identical on MPS
(max diff 0.0), ≤1.05e-5 on CPU; gradient relative difference ≤3.5e-6.

| One epoch, MPS, same batch, interleaved | forward | backward | step | total |
|---|---:|---:|---:|---:|
| before (6abe26c model, single padded pass) | 37.5 s | 34.6 s | 1.9 s | 74.0 s (74.6, 73.5) |
| after | 24.1 s | 22.4 s | 0.9 s | **47.5 s** (49.0, 46.0) |

**1.56× faster** under load (predicted 2.5×). A two-update training smoke from a3 behaves like 055 (KL 0.005–0.006,
clip 0.04, explained variance 0.75–0.78, entropy 0.28–0.30, land drops 0.97–0.98).

### B. a3 inference in Go
- `organic/export_go.py` writes the weights after the card encoder (card [311, 64] and card-ability [2,488, 64]
  tables are computed once in Python: they depend only on the weights).
- `gorge-organic/organic/gonet.go`: the forward pass for one encoded position at its real token count (no padding),
  matrix products on Accelerate (`cblas_sgemm`, darwin; plain Go elsewhere), GELU with a float32 erf (max error
  2.6e-7).
- `Config.GoNet` (per model id: an .orgw path) answers that model's rows in Go wherever the bridge used to park: tree
  search leaves, priors and bot picks (`pyEval.ask`), raw picks, and play-out rounds (`playout.goAnswerRows`, on
  `Config.GoThreads` goroutines). Python's loop is unchanged; it just sees fewer active rows.

Parity: 64 recorded positions, max |logit diff| 1.5e-5, max |value diff| 9.8e-7 (`TestGoNetParity`).

| Measurement (machine fully loaded, nice 19) | Python bridge | Go |
|---|---:|---:|
| one position, Go benchmark | — | 143 µs |
| a3 + tree search 100 sims, one game pair (216 searched decisions) | 111.1 s | **34.2 s (3.2×)** |
| a3 + play-out search 16/cand, 64 rows, one game pair (229 decisions) | 69.9 s | 74.9 s (1 goroutine), 47.6 s (4), **40.4 s (8)** |

Same games: in both timing runs the Go and Python modes played identical games (same decision counts, same searched
decisions, same results).

### B2. Go vs the Python bridge in eval conditions (many games side by side; asked by the user, 2026-12-08)
Evals don't play one game at a time: `check1s.py` plays a chunk of deals side by side and Python scores every waiting
position in one batch, which is the bridge's best case. `organic/time_gonet.py --lockstep N --rounds 2` plays N pairs at
once, Python then Go and the reverse order, and records process CPU time (Go's threads included). Machine loaded by 060
(load 17-29), nice 19, torch threads as the eval scripts use them.

| Same deals, 2 rounds | Python | Go | Go vs Python |
|---|---:|---:|---:|
| a3 + tree search 100 sims, 16 games: wall | 707.6 s | 120.7 s | **5.9x faster** |
| same: CPU time | 468.7 s | 228.5 s | **2.1x less** |
| same: simulations per second | 305 | 1,680 | 5.5x |
| a3 + play-out search 48/cand, 128 rows, 8 games: wall | 1,257 s | 511 s | **2.5x faster** |
| same: CPU per unit of play-out work | 0.40 ms | 0.41 ms | about equal |

- Tree search: faster and cheaper. Each search asks one position at a time, so Python waits on the slowest game every
  step; in Go each game's goroutine runs on its own.
- Play-out search: faster per process because games run in parallel, but no CPU saved: Python already scored 128 rows
  per call. On a machine already full of eval processes (060 ran three), total throughput would barely change.
- Game results differ between rounds in both modes (evaluation order isn't fixed with many games side by side), so
  game identity is no check here; correctness rests on the per-position parity test.
- Weight export for search training: 10-18 ms per export. Go loads the network when the Env is created, so a training
  loop that keeps one Env needs a reload call first.

### B3. Go wired into the tree-search evals and search training (asked by the user, 2026-12-08)
- `check1s.py`, `searcheval.py` and `train_search.py` now export the checkpoint (`export_go.export`, ~15 ms; next to
  the checkpoint, or `RUN/go/` in training) and answer our model in Go by default; `--no-go` goes back to the Python
  bridge. Libraries built before this change lack the call, so the scripts fall back to the bridge on their own.
  check1s with `--root-par` stays on the bridge (root-parallel trees with Go are untested).
- Search training re-exports the actor after every update and swaps it in with the new `Env.set_go_net` (gorge-organic
  `Env.SetGoNet`, `org_set_go_net`), which also clears cached answers.
- `playout_eval.py` is unchanged: B2 found no CPU saving there.
- Reload check (one game at a time, a3 + search at 32 sims, 4 games): Go loaded with an early checkpoint (u00000)
  and swapped to a3 plays the same games as the Python bridge on a3 (same decisions, searched decisions, results);
  without the swap, 3 of 4 games differ.
- Smoke runs, quiet machine apart from the arena, nice 19:

| Run | Python bridge | Go |
|---|---:|---:|
| searcheval, 32 sims, 16 pairs vs raw: wall / CPU | 18.6 s / 35.5 s | **7.2 s** / 40.7 s |
| same vs g011 at 100 sims: wall / CPU | 38.1 s / 55.3 s | **10.9 s** / 75.8 s |
| train_search from a3, 16 sims, 48 games per update, 3 updates: self-play per update | 29.2, 19.9, 18.1 s | **9.8, 8.8, 8.6 s** |
| same: head-to-head eval (16 pairs) | 17.8, 19.9 s | **9.3, 9.4 s** |
| same: CPU hours, 3 updates | 0.061 | 0.059 |
| same: policy loss / agreement with the search, updates 0-2 | 0.740, 0.689, 0.672 / 0.918, 0.908, 0.895 | 0.748, 0.693, 0.674 / 0.923, 0.910, 0.899 |

- Go answers every position in both scripts (0 through Python) and training learns the same way.
- On the quiet machine Go used 15-35% more CPU time in searcheval, while B2 (loaded machine) found 2.1x less. The
  likely reason is that 32 goroutines spread onto the slower efficiency cores when they are free, so CPU seconds there
  overstate the work. Wall time is 2.6-3.5x better in both cases; if many evals have to share a full machine, B2's
  numbers are the ones that apply.

## 4. Game-Play Evaluation Results
None (speed only).

## 5. Diagnostics & open points
- The play-out search already batched 64 rows per Python call, so Go only wins there by running rows in parallel;
  engine stepping stays serial on the slot's goroutine.
- Tree search: ~2.3 model evaluations per simulation (bot picks inside simulations as well as leaves), all now in Go.
- RootPar with GoNet is untested (062 discarded root parallelism).
- **Acting (eval mode, CPU, old vs new model code, interleaved under load):** faster at self-play batch sizes
  (batch 64: 0.66x the old time at 1 thread; batch 512: 0.74x at 1 thread, 0.88x at 4). At batch 1 (the Python search
  bridge and the arena) timings were too noisy to separate (new/old 0.86-1.35 across runs); by operator count the new
  code does 901 calls per forward against 835 (+8%), so at worst a few percent slower there. That path is superseded by
  GoNet (3.2x) wherever speed matters.
- **Quiet-machine timings: not run (user, 2026-12-08).** The user chose not to wait for a quiet window to measure the
  training gain precisely: the changes are verified to give the same outputs, training behaves normally, nothing
  regressed at the batch sizes training uses, the architecture is unchanged, and the loaded-machine evidence shows
  ~1.5x. Still worth doing as a few minutes at the start of the next training run (not a separate quiet window):
  MPS vs CPU with all cores for the update step, and, before any 1 s/move comparison, the Go search's sims per second
  to set equal-time budgets. `organic/quiet_069.py` holds the full list.

## 6. Verdict & Follow-Up
- **Verdict:** `keep`. Same outputs as before (training: MPS 0.0, CPU 1e-5; Go: 1.5e-5), training smoke normal,
  PPO update 1.56x faster (one epoch 74.0 s -> 47.5 s, loaded machine), a3 + tree search 3.2x faster per game in Go,
  play-out search 1.7x with 8 Go threads.
- **Next:** use the faster update in the next training run (time MPS vs CPU in its first minutes); before any
  1 s/move comparison, measure Go sims/s to set the budget; then a3 + tree search at its new 1 s simulation count vs a3 at 560 (065's question, with
  Go instead of batched leaves), and the play-out search at its new 1 s setting.
