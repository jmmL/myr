---
id: 2026-12-09_076_trainer-full-machine
date: 2026-12-09
agent: Claude
lane: policy-pg
status: keep
branch_or_commit: "top repo: organic/train_a4.py (update split into _part_loss, CpuTwin, EvalWorker, hunter mode), organic/model.py (host option positions), organic/rollout.py, organic/bench_train.py"
seed: 0
budget_wall_h: 1.5
budget_cpu_h: 6
games: 15000
records: 0
artifacts: organic/runs/076-trainer/
---

# Why plain training used about one core, and the fix (infra + benchmark)

## 1. Pre-Stated Hypothesis & Expected Delta
- **Question (user, 2026-12-09):** "Why does training on a5 only use one core? Fix that to give it max resources when
  we do train." 074's arm A (plain PPO from a3) used 8.1 CPU-h in 6.5 wall-h, about 1.3 cores, at ~30,000 games/h.
- **Hypothesis:** the bottleneck is the training step, not the games. Fixing it should make plain training several
  times faster.
- **Expected delta:** ≥ 2x games per hour for the plain recipe. Speed only: no strength claim.
- **Deployment mode:** N/A (infra). The losses printed by the benchmark only check that variants compute the same
  update.

## 2. Setup & Reproducibility
- **Benchmark:** `organic/bench_train.py collect` captures one update's games (1,000 a4 self-play games, 138,293
  rows; `organic/runs/076-trainer/batch1000.npz`). `bench_train.py time` runs `train_a4.update()` on them with a fresh
  a4 each time.
- **Machine:** quiet Mac (M4: 4 fast + 6 efficiency cores, 8-core GPU). The 066 queue was held behind a lock
  during the measurements.
- **Pipeline check:** `train_a4.py` for 5 full updates in each mode, alone on the machine.

## 3. Compute Budget & Throughput
About 1 wall-h and ~3 CPU-h of benchmarks; ~15,000 games in all.

## 4. Results
**Where the time went.** Games are cheap: 1,000 games took 17 s on 2 cores. The training step took 140 s per
update in 074 and is the bottleneck. The game workers already play during the training step, so they never limit
throughput.

| Training step on the same 138k rows (2 passes) | Wall s | Note |
|---|---:|---|
| GPU, as 074 (4 length chunks) | 38.6 | Alone. In 074, ~140 s: arm A shared the GPU with arm C while B loaded the CPU |
| GPU, breakdown | 38.2 | Data prep 2.3, card encoder 0.4, optimizer 3.2; forward + backward ~32 |
| CPU, 4 / 10 threads | 45.9 / 48.4 | 10 threads no faster than 4 |
| GPU, bf16 / fp16 autocast | 40.4 / 40.3 | No gain |
| GPU, 8 / 16 length chunks | 34.9 / 41.3 | **8 chunks: −10%** (less padding) |
| GPU + CPU copy splitting each minibatch (35%, 4 threads) | 33.4 → 31.7 | ~4%; losses identical |
| No per-chunk device syncs (stats read once per minibatch; option positions from the host) | 33.0 | No gain |
| `torch.compile` (forward + backward, 1,024 rows) | GPU 122 ms vs 78 eager; CPU 153 vs 111 | Slower |

**Why more cores don't help.** Forward + backward time grows in proportion to rows on both devices: 64 → 4,096
rows takes 14 → 277 ms on the GPU. So it is real work, not launch overhead. Yet it runs about 30x below the GPU's
arithmetic peak (~17 GFLOP per 4,096 rows).

The model is tiny (273k weights, width 64, ~29 tokens per position), so it is limited by memory traffic: many
small element-by-element steps. On this Mac the GPU and CPU share one memory system, so giving the CPU part of the
work only moves traffic around. That is why the GPU+CPU split, extra CPU threads, half precision and compilation
gave nothing.

**Full pipeline, alone on the machine** (5 updates each, the trainer with this experiment's changes):

| Mode | Seconds per update | Games per hour | Cores used |
|---|---:|---:|---:|
| 074 arm A (shared GPU) | ~120 | ~30,000 | ~1.3 |
| Plain (a5's recipe: 1,000 games, 256 slots, 2 Go threads, GOMAXPROCS 6) | ~42 | **~86,000 (2.9x)** | ~1.7 |
| Hunter (077: 2,000 games vs frozen a4, 512 slots, 4 Go threads, GOMAXPROCS 8) | ~46 | **~156,000** | ~2.9 |

## 5. Changes kept (all in `organic/train_a4.py` unless noted)
- `--len-chunks` default 4 → 8.
- In-run checks against the init model run on a background CPU thread (`EvalWorker`, `--eval-threads`), so
  300-pair checks no longer pause training. Results log as they finish, tagged with their update.
- `--cpu-share/--cpu-threads` (`CpuTwin`): optional, off by default, since it gave only ~4%.
- Per-chunk statistics stay on the device. `model.py` takes real-option positions computed on the host when given
  (`Batch.tensors` gives them). Same values; kept because they are harmless.
- Hunter mode for 077: `--pool-share 1 --snap-every 0` plays every game against `--init-go`, frozen. This fixed a
  deadlock when there are no self-play games.

## 6. Verdict & Follow-Up
- **Verdict: `keep`** (infra). The prediction was ≥ 2x; observed 2.9x for the plain recipe. Most of the gain is
  from running one trainer alone on the GPU, plus 8 length chunks.
- **Rule for later runs:** one trainer per GPU at a time. Two side by side each run at less than half speed, so
  "arms side by side" costs wall time on this Mac. Run training arms one after another, or run CPU-only evals beside
  them.
- **The remaining limit is the GPU's memory traffic for a tiny network.** Real gains from here need either fewer
  passes over the data or a model shape with more arithmetic per memory access (wider, fewer tokens). Both change
  the recipe and would need their own tests.
