---
id: 2026-12-08_073_a3-neural-engine
date: 2026-12-08
agent: Claude
lane: bench
status: diagnostic
branch_or_commit: "mtg-rl main (organic/coreml_export.py, new)"
seed: 0
budget_wall_h: 2
budget_cpu_h: 2
used_wall_h: 1.0
used_cpu_h: ~0.5
games: 0
records: 0
artifacts: organic/runs/073-ane/
---

# a3 on the Neural Engine: how fast is a3's network through Core ML?

Asked by the user (2026-12-08), from [FIVE_DOLLAR_PLAN_2026-12-08.md](FIVE_DOLLAR_PLAN_2026-12-08.md), "Bigger
leaps" option 3. About 80% of a searched decision's time is a3's network (065: 878 of 1,090 ms at 144 play-outs per
candidate). If the M4's Neural Engine runs it far faster, the 1 s budget can buy more imagined games or a bigger
judge (072). Speed only, no games scored.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** a3 exported to Core ML (fixed padded shapes, card tables baked in as constants) runs on the Neural
  Engine at batch 128 at least 4x faster per position than the Go/Accelerate path the crowned bot uses, with the
  same choices.
- **Expected delta:** ANE batch 128 ~25 us per position vs Go/Accelerate ~150 us (6x) (INDEX `predicted`).
- **Measured:** us per position at batch 1, 16, 128 for Core ML compute units CPU_ONLY, CPU_AND_GPU, CPU_AND_NE;
  PyTorch CPU and MPS at the same batches; Go/Accelerate `BenchmarkGoNet` (one position at a time).
- **Parity:** 2,048 real positions (`organic/runs/069-speed/a3.parity.npz`): max |logit| and |value| difference vs
  PyTorch, and the share of positions whose top option changes (fp16 on the Neural Engine).
- **Decision rule:** ANE >= 4x faster per position than Go/Accelerate at a batch the search can supply, and top
  option unchanged on >= 99.5% of positions -> register the Go-to-Core-ML bridge and a 1 s strength test. Otherwise
  park.
- **Caveat:** timings run beside 070 and another session's Go tests (loaded machine). The Neural Engine is separate
  hardware, but feeding it uses the CPU; quiet re-timing before any bridge is built.

## 2. Setup & Reproducibility
- **Code:** `organic/coreml_export.py` (new). `Dense` is a3's forward pass rewritten with fixed shapes (batch, tokens
  T, options O = 32) and nothing that depends on the data: card tables baked in as constants, padding masked with
  -1e4, every shape a Python constant, integer clamps built from min/max. Two Core ML pitfalls found and fixed:
  - **`torch.clamp` on indices becomes Core ML's float-only `clip`.** In float16, index arithmetic is exact only up
    to 2,048, and the flattened indices here reach about 12,000. That gave wrong embedding rows: max logit error
    27.6, same top move on only 71% of positions.
  - **Shapes read from tensors** (`h.shape[1]`, `o.shape[1]`) trace to integer casts the converter rejects.
- **Venv:** `organic/.venv-coreml` (Python 3.12, coremltools 9.0, torch 2.7.0, the version coremltools tests; 2.15 is
  untested). Not committed (`.gitignore`).
- **Commands:**
  ```bash
  nice -n 10 draft-zero/.venv/bin/python organic/coreml_export.py dump        # 2,048 positions, eval-split decks, seed 7301
  for t in 32 64 96; do nice -n 10 organic/.venv-coreml/bin/python organic/coreml_export.py convert --tokens $t; done
  # Go/Accelerate on 512 random positions from the same dump (mean 23.8 tokens, like the full dump):
  ORGW=organic/runs/073-ane/a3.orgw go test ./organic -run XXX -bench GoNet -benchtime 5s -count 3   # in gorge-organic/
  ```
  Judge-sized network (072's arm B shape, d 128, 4 layers, ff 512; weights from 072's aborted first launch, which
  doesn't matter for speed): exported the same way, plus `organic/export_go.py` for Go
  (`organic/runs/073-ane/judgeB/`).
- **Hidden-information check:** N/A (same inputs as a3).
- **Load:** everything was timed beside 070 (2 processes, ~180% CPU each), 072 and another session's Go tests. All
  numbers are loaded-machine numbers.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | ~1.0 | including two conversion-bug fixes |
| CPU time (h) | ~0.5 | timing runs and conversions, nice 10 |
| Games | ~130 | a3 self-play to collect 2,048 positions (no scores) |


## 4. Game-Play Evaluation Results
None by design (speed only).

## 5. Diagnostics & Mechanism Findings
Positions: 2,048 real a3 decisions on held-out decks (mean 23.8 tokens, max 51; 86% have at most 32 tokens; mean 3.1
options, max 16).

**Parity (Core ML float16 vs PyTorch float32, all positions that fit):**

| Export | Max logit diff | Max value diff | Same top move (ties count as same) |
|---|---:|---:|---:|
| T 32, Neural Engine | 0.096 | 0.020 | 99.94% (1,768 positions with a choice) |
| T 64, Neural Engine | 0.096 | 0.020 | 99.95% (2,048) |
| T 96, Neural Engine | 0.094 | 0.014 | 99.95% (2,048) |
| Dense PyTorch float32 (the rewrite itself) | 9e-6 | 1.5e-6 | 100% |

**Speed, microseconds per position (loaded machine):**

| Network | Engine | Batch 1 | Batch 16 | Batch 128 |
|---|---|---:|---:|---:|
| a3 | Go/Accelerate, one core, real lengths (no padding) | 320–400 | | |
| a3 | Neural Engine, T 32 | 788 | 111 | **60** |
| a3 | Neural Engine, T 64 | 1,570 | 196 | **118** |
| a3 | Neural Engine, T 96 | 1,786 | 285 | 148–204 |
| a3 | Core ML GPU, T 64 | 965 | 804 | 85 |
| a3 | PyTorch CPU (4 threads) / MPS, real lengths | 2,400–6,300 / 27,000–45,000 | 250–330 / 2,200–2,900 | 260–400 / 290–400 |
| judge (B shape) | Go/Accelerate, one core | 806–819 | | |
| judge (B shape) | Neural Engine, T 32 / T 64 | | | **86 / 160** |
| judge (B shape) | Core ML GPU, T 32 / T 64 | | | 128 / 157 |

- **Per position, the Neural Engine is about 5× one CPU core for a3.** Routing positions with at most 32 tokens to
  the T 32 export and the rest to T 64 averages about 68 µs, against about 320 µs. For the judge it is about 8×
  (about 96 µs against 810 µs).
- **But the deployed bot already runs Go on 8 cores.** 065's fit: 878 ms of model work per searched decision, about
  110 ms of wall time on 8 goroutines. So Go on 8 cores is about 40 µs of wall time per position. The Neural Engine
  alone (about 68 µs) is about 1.7× *slower* for one game. As an extra worker beside the CPU cores it would add
  roughly 50–60% model throughput. That needs a Go-to-Core-ML bridge and batching of play-out rows, which the Go path
  doesn't do today.
- **The Neural Engine runs the 12×-compute judge at nearly a3's cost** (about 96 µs against about 68 µs). On Go the
  judge costs 2.5× a3 per position, not 12×: Accelerate is more efficient at width 128.
  - So a judge called once per imagined game adds about 11% to each imagined game on Go: 13 a3 moves + 2.5 instead
    of 14 units, against the 1.6× estimated in the $5 plan.
  - The judge doesn't need the Neural Engine to be affordable.
- Batch 1 on the Neural Engine is slow (0.8–1.8 ms per call). The search would have to send whole batches of
  play-out positions; per-row calls from goroutines can't use it.

## 6. Verdict & Follow-Up
- **Verdict: `diagnostic`.** Parity passes: the same top move on 99.95% of positions, value within 0.02.
- **The decision rule as written passes** (about 4.7× per position against Go on one core, at batch 128 with
  32/64-token routing). **Its intent doesn't:** more imagined games per second at 1 s per move. The bot runs Go on 8
  cores, and the Neural Engine alone matches that only at about 0.6×. I wrote the rule against the wrong baseline.
  No bridge is registered now.
- **Revisit as an extra worker beside the CPU cores** (about +50% model throughput) only if both hold:
  - 070 shows more imagined games win;
  - 071's parallel engine stepping removes the 212 ms serial engine cost, which caps any model speed-up today
    (065: E = 212 ms of 322 ms per decision on 8 goroutines).
- **For the judge (072):** a bigger judge is cheap even on Go (about +11% per imagined game). The Neural Engine is
  not a prerequisite for the judge's game test.
- **Re-time quietly** before any bridge work; every number above is from a loaded machine.

## Log
- 12:47 UTC: done; written up (diagnostic).
