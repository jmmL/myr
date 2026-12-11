---
id: 2026-12-11_085_searchgen-box
date: 2026-12-11
agent: Claude
lane: policy-pg
status: planned
branch_or_commit: "gorge-organic organic-local (OpenBLAS matrix maths, per-candidate play-out records) + organic/searchgen.py, organic/cloud/*"
seed: 1
budget_wall_h: 1
budget_cpu_h: 4
games: 0
records: 0
artifacts: organic/runs/085-searchgen/
---

# Building the rented-box run: a self-play data writer for a4 + play-out search, and a speed test

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why (user, 2026-12-11):** "start building pre-reqs" of the $5 plan (FIVE_DOLLAR_PLAN_2026-12-08.md, option P),
  now for a4 (crowned 2026-12-09) instead of a3.
- **The case for it:** training on the bot's own search is the one lever the Mac can't feed. 074 arm B tried it
  inside training and lost (0.458 vs plain PPO), but B played only 4,602 games against plain PPO's 194,159, because
  searching a quarter of the moves made each game about 40x slower. The search changes a4's move on only a few
  percent of decisions, so the lesson needs many more searched games than the Mac can make.
- **What gets built** (no money, light CPU, `nice -n 19`; no CPU lock needed, AGENTS.md §2):
  1. `organic/searchgen.py`: self-play with play-out search on a share of moves, writing shards. Each searched
     decision keeps the deciding player's view (the redacted one), its options, a4's probabilities, each candidate's
     mean play-out score and play-out count, the move played, a4's value, and the game's result for that seat.
  2. The network can run in torch on `--device cuda|mps|cpu` (rows batched across games; GPU boxes) or in Go
     (`--go`, the Mac's Accelerate or OpenBLAS; CPU boxes).
  3. Go matrix maths through OpenBLAS (build tag `openblas`). Linux has only the plain-Go loop today, about 10x
     slower per position than Accelerate here (FIVE_DOLLAR_PLAN). With OpenBLAS a many-core CPU box becomes a
     candidate too.
  4. `organic/cloud/`: pack (code, a4, decks, cards), box setup, speed-test scripts.
- **Speed test (decides whether to spend):** the same `searchgen.py` command on a quiet Mac and on the rented box;
  metric = searched decisions per second.
- **Expected:** GPU box 3–5x the Mac; 64-core CPU box with OpenBLAS 3–6x. Go on to a data run only if a box
  reaches 3x **and** the user OKs the spend (paid cloud, AGENTS.md §3).
- **Deployment mode:** none here (no model trained). The data feeds a later registered training experiment.

## 2. Setup & Reproducibility
- **Code:** see branch_or_commit; commits recorded in the log below.
- **Hidden-information check:** shards hold only the deciding player's encoded view (the library's own redaction,
  `checkHidden` tests); no peek arrays are bound or written. The smoke checks shard keys and round-trips them.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Mac searched decisions/s (quiet) | | after 080 releases the machine |
| Box searched decisions/s | | |

## 4. Game-Play Evaluation Results
None (infra and speed only).

## 5. Diagnostics & Mechanism Findings
- Share of searched decisions where the search picks a different move from a4's top choice.

## 6. Verdict & Follow-Up
- **Verdict:** pending.

## Log
- 2026-12-11 11:55 UTC: registered; building started (080 arm A training on the machine; all of this at nice 19).
- 2026-12-11 12:35 UTC: **built, smoke-tested; speed test not yet run.**
  - gorge-organic `70a1696e19` (organic-local): `BindRecordQ` / `org_bind_record_q` (per-option log-probabilities,
    per-candidate play-out score and count); `TestRecordAct` checks they rebuild Target and RootQ exactly. OpenBLAS
    gemm behind `-tags openblas`.
  - **OpenBLAS speed (M4, loaded by 080, relative only):** a3's Go forward 126 µs/position with OpenBLAS, 128 with
    Accelerate, 1,078 with plain Go (8.5x slower). Parity with PyTorch 1.3e-5 (a3), 7.6e-6 (a4). So the $5 plan's
    reason to rule out CPU boxes (plain Go on Linux) is gone; x86 OpenBLAS is still unmeasured.
  - `organic/searchgen.py` (writer + `--check`), `organic/env.py` `bind_record_q` (guarded: older libraries still
    load), `organic/cloud/{pack,setup,speedtest}.sh` + README. Test library `organic/liborganic-085.dylib`
    (080 keeps `liborganic-078.dylib`).
  - **Smokes (tiny: 4 play-outs per candidate, 4 games in flight; speeds meaningless):** Go mode and torch-on-CPU mode
    each wrote shards that pass `--check` (keys, sizes, no peek arrays, z in {-1, 0, 1}, every searched row's target
    rebuilt from logpi + candq at target_tau within 1e-3, candq of the move played = rootq). The search chose a
    different move from a4's top choice on 4.4–6.2% of searched decisions (070's range: 1–12%).
  - **Tarball** (`pack.sh`, 102 MB): unpacked in a scratch folder, built there with `-tags openblas` (Homebrew's
    OpenBLAS standing in for Linux's), Go parity + record tests pass, Go-mode smoke passes. Two pack bugs fixed on the
    way (cards.lock is required; the Go tests need DraftZero's 80 sample decks).
  - **Found:** Homebrew's OpenBLAS (OpenMP build) and torch's OpenMP runtime in one process abort it. Torch mode
    never uses the Go network, so setup.sh builds a second library without OpenBLAS for it (`ORGANIC_LIB_TORCH`).
  - **Not tested:** setup.sh itself (apt, Go download, CUDA torch) needs a Linux box; `--device cuda` needs a GPU.
    The torch path is device-agnostic (`rollout.answer_search`), tested on CPU only.
  - First full Go test run under load: one failure, not reproduced; the rerun passed all 22 tests.
- **Next:** Mac speed test (`organic/cloud/speedtest.sh 10`) once 080 releases the machine; then the user decides
  on renting a box for the box half.
