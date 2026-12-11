---
id: 2026-12-06_051_organic-narrow-continue
date: 2026-12-06
agent: Claude
lane: policy-pg
status: keep
branch_or_commit: "gorge-organic organic-local @ b0c3b0e743; organic/*.py (window plateau rule, optimizer resume)"
seed: 2
budget_wall_h: 4
budget_cpu_h: 30
games: 152332
records: 0
artifacts: organic/runs/051-narrow-continue
---

# Organic bot: continue 050 under a window-mean stop rule

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** 050's stop rule fired on noise; its score vs hbot was still rising (0.55 at u70-150, 0.62 at u180-220).
  Continuing on the same settings raises the hbot window further.
- **Expected delta:** window mean of the last 5 checkpoints vs hbot 0.70 (0.66-0.75) at 300 pairs, against 050's 0.643.
- **Deployment mode:** raw sampled policy; greedy reported beside it.
- **Single variable:** more training (and fresh Adam moments); the stop rule changed from a single eval to a 5-eval window.

## 2. Setup & Reproducibility
- Same decks, model and PPO settings as [050](2026-12-06_050_organic-narrow.md); `--init organic/runs/050-narrow/final.pt --seed 2`.
- Stops: 8 evals without the 5-eval window mean gaining 0.01; 4 h wall; 30 CPU-h.
- Launched with `organic/launch.sh` (lock, heartbeat, 15-min hang watchdog), run in the background so its exit wakes Claude.
- Hidden-information check: `PASS` (same encoder as 050).

## 3. Compute Budget & Throughput
- 4.03 wall-h, 2.56 CPU-h; 152 updates, 152,332 games, 17.3M learner decisions (~38k games/h; training on MPS is
  most of the wall time). Stopped by the 4 h budget, not the plateau rule (the window was still rising).
- Write-up evals: ~0.03 CPU-h.

## 4. Game-Play Evaluation Results
Window of the last 5 checkpoints (u110–u150), 300 seat-swapped pairs each, seed 2026, the 8 training decks:

| Checkpoint | vs hbot | vs random |
|---|---|---|
| u110 | 0.698 ±0.029 | 0.958 |
| u120 | 0.712 ±0.029 | 0.970 |
| u130 | 0.708 ±0.030 | 0.973 |
| u140 | 0.703 ±0.030 | 0.977 |
| u150 | 0.710 ±0.031 (greedy 0.732 ±0.030) | 0.968 |
| **window** | **0.706** (050: 0.643) | 0.969 |

**Head to head (primary, parent on common deals):** 051 final vs 050 final, 300 pairs, seed 2027: **0.542 ±0.025**
(sweep 43 / split 239 / loss 18).

Calibration: predicted window 0.70 (0.66–0.75): hit (0.706).

## 5. Diagnostics
- Land drops 0.99 in self-play; explained variance 0.81; games ~17 turns.
- The in-run 100-pair window rose from 0.672 to 0.691 over the last 2 h; no plateau.
- 051 final vs g011 (053 used 050) not yet measured; 054 step A used 051 (search added on top: see 054).

## 6. Verdict & Follow-Up
- **Verdict:** `keep`. Beats its parent head to head (0.542 ±0.025, CI above 0.5) and raises the hbot window by +0.063.
- **Next:** 055 continues 051 on the gym's 28k decks overnight (held-out evaluation); 051 is 054's base model.

## Auto run log
- 2026-12-06 15:37 UTC: arm main started (pid 88462): nice -n 5 draft-zero/.venv/bin/python organic/train.py --run organic/runs/051-narrow-continue --decks 0,1,5,6,8,9,10,12 --batch 512 --games 1000 --minibatch 2048 --train-device mps --threads 8 --seed 2 --init organic/runs/050-narrow/final.pt --hours 4 --cpu-hours 30
- 2026-12-06 19:38 UTC: arm main exited 0 after 4.02 wall-h
- 2026-12-06 19:38 UTC: last arm exited: INDEX status set to needs-writeup
