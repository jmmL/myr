---
id: 2026-12-03_001_dirac-bench-and-local-e1
date: 2026-12-03
agent: Claude/Neon
lane: bench+draftzero+gym-az
status: diagnostic
branch_or_commit: "gym @ 5e6b10b (smoke); draft-zero @ 3ee3049"
seed: 3131, 9001
budget_wall_h: 1.00
budget_cpu_h: -
games: 9225
records: 203736
artifacts: runs/dirac-bench; runs/local-e1; runs/gym/short-1h; runs/gym/calib-nonet-sbt
---

# Bootstrap Benchmarks, `local-e1`, `short-1h` Smoke, and `nonet` vs `sbt` Calibration

## 1. Pre-Stated Hypothesis & Expected Delta
- **Purpose:** Establish engine throughput (`gorge` vs `dirac`), verify DraftZero local async loop (`local-e1`), run the initial 1-hour `gym/` smoke test (`short-1h`), and recalibrate the `sbt` guardrail under `dirac`'s 100-sim closed-list gate settings.

## 2. Setup & Reproducibility
- **Dirac vs Gorge (`runs/dirac-bench`):** `tools/dirac_bench.sh` on FDN eval split (`100` pairs = `200` games, `100` sims, `cpuct=0.25`, `belief=28366`, `2` land mulligans, `8` workers, seed `3131`).
- **DraftZero `local-e1` (`runs/local-e1`):** Async local loop (`configs/local-e1.yml`, `1.0h` wall budget, 3 actor workers + 1 learner + 1 evaluator).
- **Gym `short-1h` (`runs/gym/short-1h`):** `GYM_BUDGET=3600 gym/run.sh runs/gym/short-1h` (before the `-belief` pair-table memory fix), gated via `gym/gate.sh` (seed `9001`).
- **Nonet vs `sbt` calibration (`runs/gym/calib-nonet-sbt`):** `500` seat-swapped pairs (`1,000` games) at `gate.sh` settings (`100` sims, `cpuct=0.5`, `RootLCB=true`, `belief=28366`).
- **Hidden-information check:** `PASS` for `gym/` (`dirac/feat` redacted view).

## 3. Compute Budget & Throughput
| Sub-run | Wall Time | Games | Records | Throughput / Cost | Stalls / Errors |
|---|---:|---:|---:|---|---|
| `dirac-bench` (`gorge az`) | `54.6 s` | `200` | — | `2.09 CPU-s/game` (`13,183 g/h`) | `0` / `0` |
| `dirac-bench` (`dirac az`) | `16.7 s` | `200` | — | `0.29 CPU-s/game` (`7.2x` cheaper) | `0` / `0` |
| `dirac-bench` (`gorge v4 gonet`) | `167.3 s` | `200` | — | `6.34 CPU-s/game` (`67%` net) | `0` / `0` |
| `dirac-bench` (`dirac v4 gonet`) | `88.2 / 76.8 s` | `200 / 200` | — | `3.19 CPU-s/game` (`91%` net) | `0` / `0` |
| `dirac-bench` (`dirac aznet` vs `sbt`) | `82.6 s` | `200` | — | `3.18 CPU-s/game` | `0` / `0` |
| `local-e1` (DraftZero async) | `1.00 h` | `820` | `65,495` | `~245 g/h/actor`, `v0004` exported | `0` / `0` |
| `short-1h` (`gym/` smoke) | `1.00 h` | `7,605` | `138,241` | `g000–g001` exported (`g002` stopped) | `0` / `0` |
| `calib-nonet-sbt` | `48.9 s` | `1,000` | — | `0.38 CPU-s/game` (`380.5 CPU-s`) | `0` / `0` |

## 4. Game-Play Evaluation Results
| Sub-run / Checkpoint | Opponent | Settings | Pairs | Paired Score (± 95% CI) | Raw Counts |
|---|---|---|---:|---|---|
| `dirac-bench` (`gorge az`) | `sbtactical` | `100` sims, `cpuct=0.25` | `100` | `0.605` (`0.536–0.670`) | `121 / 200` |
| `dirac-bench` (`dirac az`) | `sbtactical` | `100` sims, `cpuct=0.25` | `100` | `0.565` (`0.496–0.632`) | `113 / 200` |
| `dirac-bench` (`gorge v4`) | `sbtactical` | `100` sims, `cpuct=0.25`, `gonet` | `100` | `0.585` (`0.516–0.651`) | `117 / 200` |
| `dirac-bench` (`dirac v4`) | `sbtactical` | `100` sims, `cpuct=0.25`, `gonet` | `200` | `0.620` (`0.551–0.684` on `v4-first`) | `103/200` + `102/200` |
| `local-e1` (`v0002`) | `prev` / `nonet` | DraftZero eval (`50`p) | `50` | `0.610 ± 0.076` / `0.450 ± 0.042` | — |
| `short-1h` (`g000`) | `nonet` / `sbt` | `gate.sh` (`seed=9001`) | `1,000` / `250` | `0.5377 ± 0.0219` / `0.6420 ± 0.0420` | `0` stalls |
| `short-1h` (`g001`) | `nonet` / `sbt` | `gate.sh` (`seed=9001`) | `1,000` / `250` | `0.5550 ± 0.0218` / `0.6340 ± 0.0422` | `0` stalls |
| `calib-nonet-sbt` (`nonet`) | `sbt` | `gate.sh` (`100` sims, `cpuct=0.5`, `RootLCB`) | `500` | `0.5900 ± 0.0305` | `291/500` + `299/500` |

## 5. Diagnostics & Mechanism Findings
- `dirac` is `7.2x` faster than `gorge` without a network (`0.29` vs `2.09` CPU-s/game), but `v4`'s 128-wide `gonet` cost dominates (`91%` of `dirac` CPU). Switching to a 64-wide MLP on `netsimd` cut synthetic network game cost to `1.09` CPU-s/game (`SETUP.md`).
- Fixing `-belief` pair-table eviction and lock contention in `dplay` raised worker utilization from `1.3 -> 7.9` cores and cut memory from `6.9 GB -> 443 MB`.

## 6. Verdict & Follow-Up
- **Verdict:** `diagnostic` — Confirmed `dirac` + 64-wide `netsimd` gym pipeline, verified `g001` beats `nonet` (`0.5550 ± 0.0218`), and recalibrated the `sbt` guardrail to `>= 0.59` (matching `nonet`). Superseded as baseline by [2026-12-03_002_gym-baseline-3h.md](2026-12-03_002_gym-baseline-3h.md).
