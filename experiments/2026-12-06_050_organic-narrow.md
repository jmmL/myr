---
id: 2026-12-06_050_organic-narrow
date: 2026-12-06
agent: Claude
lane: policy-pg
status: keep
branch_or_commit: "gorge-organic organic-local @ 8d9a5873bc (+ uncommitted cards_dir/ability-clamp fix, committed before launch); organic/*.py"
seed: 1
budget_wall_h: 8
budget_cpu_h: 60
games: 221587
records: 21517041
artifacts: organic/runs/050-narrow
---

# Organic bot, first run: every decision its own, self-play from wins and losses, 8 decks

## 1. Pre-Stated Hypothesis & Expected Delta
- **Plan:** [ORGANIC_PLAN_2026-12-06.md](ORGANIC_PLAN_2026-12-06.md).
- **Hypothesis:** a model that makes every dirac decision itself, reads cards through their compiled rules programs
  and trains by self-play PPO on game results alone:
  - beats random play almost always;
  - overtakes the heuristic bot (`hbot`) on a narrow set of 8 decks within 8 hours;
  - learns to make its land drops without being told to.
- **Expected delta (INDEX `predicted`):**
  - vs random ≥ 0.95;
  - vs hbot 0.60 (0.45–0.75);
  - land drops ≥ 97% of the turns where one is possible.
- **Deployment mode:** raw sampled policy (no search exists for this bot yet). A final greedy-policy score is
  reported beside it.
- **Pre-launch smoke** (`organic/runs/smoke0`, 4 decks, 7 updates of 200 games, nice 19 under 048's load):
  - about 23,000 rows per 200 games;
  - mean return target ≈ 0, mean |advantage| ≈ 0.30;
  - value explained variance −0.07 → 0.55;
  - land drops 84% → 95%;
  - vs random 0.65 → 0.80 and vs hbot 0.05 → 0.23 (20 pairs, wide intervals).

  So the learning signal is present.
- **Single variable:** none. This is the first run of a new bot, against fixed anchors (random, hbot).

## 2. Setup & Reproducibility
- **Decks:** sample decks 0, 1, 5, 6, 8, 9, 10 and 12, one per common colour pair: UG, UR, WU, WG, WR, BG, WB and BR.
  Training draws from all 64 ordered pairings, mirrors included.
- **Evaluation:** 100 held-out seat-swapped deal pairs (eval seed 777) of the same pairings, against random and
  against hbot, every 10 updates.
- **Model:** width 64, 2 attention layers, 4 heads, feed-forward 128, card-identity vectors on; 273k parameters.
- **PPO:** 1,000 finished games per update, 512 games in flight, 2 epochs, minibatch 4,096, lr 3e-4, clip 0.2,
  GAE λ 0.95, entropy 0.01, target KL 0.03. Acting on the CPU, training on the GPU (MPS).
- **Stops:**
  - plateau: 6 evaluations (60 updates) without a gain of more than 0.02 against hbot;
  - wall cap: 8 h;
  - CPU cap: 60 CPU-h.
- **Hidden-information check:** `PASS`. The Go test (`gorge-organic/organic/env_test.go`, `checkHidden`) asserts
  that every token of sampled positions is visible to the decider: their own hand, battlefields, graveyards,
  face-up exile, the stack, or a card an option itself offers. It also asserts that an opponent's face-down card is
  never named.
- **Command:** launched by `organic/launch_050.sh` once 048 frees the CPU. It runs
  `experiments/run_logged.sh 2026-12-06_050_organic-narrow main -- draft-zero/.venv/bin/python organic/train.py --run organic/runs/050-narrow --decks 0,1,5,6,8,9,10,12 --batch 512 --games 1000 --train-device mps --threads 8 --hours 8 --cpu-hours 60`.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 4.30 | Plus 0.37 h for the first launch, which crashed (GPU out of memory at update 10; `organic/runs/050-narrow-crash1`). |
| CPU time (h) | 2.69 | Process CPU (Go game threads + torch); GPU time not counted. The machine was otherwise idle. |
| Games | 221,587 | 221 updates of ~1,000 self-play games. |
| Decisions / records | 21,517,041 | About 97 decisions per game, both seats. |
| Throughput | 51,500 games/h | Per update about 11 s of play and 50-95 s of training (GPU). Training is ~85% of wall time. |
| Stalls / errors | 0 unfinished of 221,587 | |

## 4. Game-Play Evaluation Results
Raw sampled policy unless noted. In-run evals: 100 pairs, eval seed 777. Final window: 300 fresh pairs, seed 2026
(`organic/evalckpt.py`, `organic/runs/050-narrow/eval_window_s2026.json`).

| Checkpoint | Opponent | Mode | Split & Seed | Pairs | Paired score (± 95% CI) |
|---|---|---|---|---:|---|
| u0 (1k games) | hbot | sampled | 8 decks, s777 | 100 | 0.135 ± 0.044 |
| u0 | random | sampled | 8 decks, s777 | 100 | 0.575 ± 0.064 |
| u50 (51k) | hbot | sampled | s777 | 100 | 0.485 ± 0.053 |
| u100 (101k) | hbot | sampled | s777 | 100 | 0.585 ± 0.052 |
| u180-u220 window (5 ckpts) | hbot | sampled | s2026 | 300 each | **0.643** (each ±0.03: 0.610, 0.655, 0.635, 0.658, 0.655) |
| u180-u220 window | random | sampled | s2026 | 300 each | **0.957** |
| u220 (final) | hbot | greedy | s2026 | 300 | 0.688 ± 0.030 |

Head-to-head against an earlier checkpoint isn't measured yet: the library's built-in opponents are random and hbot
only.

## 5. Diagnostics & Mechanism Findings
- **Land drops** (turns with a land in hand where it played one): 0.86 at u0, 0.98 by u10, 0.995 from u80 on. It
  learned this from wins and losses alone.
- **Games got faster:** average game length fell from 24.6 to 16.2 turns, as both seats learned to apply pressure.
- **Value head:** explained variance −0.07 → 0.81.
- **Policy:** entropy fell from 1.10 to 0.34 nats per decision, and the KL stayed under 0.01 per update.
- **Seat balance:** seat-0 win rate stayed 0.49-0.52.
- **The stop rule fired on noise.** It compared single 100-pair evals (CI ±0.05) against the best one plus 0.02.
  The best was 0.63 at u160; then came 0.555, 0.59, 0.62, 0.58, 0.645 and 0.65. The 5-eval window rose from 0.572
  (u130-170) to 0.617 (u180-220), so the run stopped while still improving. Fixed in `train.py`: the rule now uses a
  5-eval window mean, stopping after 8 evals without a gain of 0.01. 051 continues the run.
- **Behaviour checks** (added after the run; `organic/behave.py`, 100 pairs vs hbot, seed 2028, u0 → u220). These
  are measurement only and use no card knowledge in training:
  - **Removal aim:** when a removal effect picks among the opponent's creatures, it hits the most powerful one
    0.68 → **0.83** of the time, against a random-pick rate of 0.61 → 0.50 (22 → 46 choices). Learned.
  - **Curve:** of its own turns with a castable spell in hand, it casts at least one on 0.88 → **0.96**. Learned.
  - **Holding an enters-the-battlefield removal creature** (Bigfin Bouncer, Gorehorn Raider, Meteor Golem,
    Reclamation Sage; Ambush Wolf is a false positive, since its trigger targets a graveyard card): per chance to
    cast one, it does so 0.42 when the opponent has a creature and 0.41 when not (u0: 0.52 / 0.33). Originally marked "not learned";
    corrected 2026-12-07 (user): holding is not right in general (deploying a body can be better depending on board
    and matchup), so this is a descriptive rate, not a pass or fail. The sample with no target is small (27 chances).
  - **Head-to-head:** u220 vs u0 scores 0.92 ± 0.07 (30 pairs, `organic/h2h.py`). The final model against itself
    scores 0.47 ± 0.08, as a check.

## 6. Verdict & Follow-Up
- **Verdict:** `keep` as the first baseline of the organic bot. Every prediction was met:
  - vs random 0.957, predicted ≥ 0.95;
  - vs hbot 0.643 (window), predicted 0.60 (0.45-0.75);
  - land drops 0.995, predicted ≥ 0.97.

  It is the first model in this project to beat the heuristic bot with no search and no heuristic help: it makes
  every decision itself, on these 8 decks. It hasn't been compared with g011 yet, and the 8 decks are its training
  decks (held-out deals, not held-out decks).
- **Next:**
  - 051: continue under the window rule.
  - Speed: training is 85% of wall time (overlap play with training, a cheaper update).
  - Practise against past versions of itself.
  - Behaviour skill tests.
  - A head-to-head evaluator (model vs model).
  - A comparison with g011 at the 1 s budget.
  - Wider decks.

## Auto run log
- 2026-12-06 05:34 UTC: arm main started (pid 80812): nice -n 5 draft-zero/.venv/bin/python organic/train.py --run organic/runs/050-narrow --decks 0,1,5,6,8,9,10,12 --batch 512 --games 1000 --minibatch 4096 --train-device mps --threads 8 --hours 8 --cpu-hours 60
- 2026-12-06 05:57 UTC: arm main exited 1 after 0.37 wall-h
- 2026-12-06 05:57 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-06 11:16 UTC: first launch crashed at update 10 (MPS out of memory, 10,013 games; organic/runs/050-narrow-crash1). Fix: minibatch 2048, padding to fixed buckets, empty the GPU cache each update; lock helper fixed for Python 3.9; watchdog added. Relaunched as the same pre-registered run.
- 2026-12-06 11:17 UTC: arm main started (pid 83418): nice -n 5 draft-zero/.venv/bin/python organic/train.py --run organic/runs/050-narrow --decks 0,1,5,6,8,9,10,12 --batch 512 --games 1000 --minibatch 2048 --train-device mps --threads 8 --hours 8 --cpu-hours 60
- 2026-12-06 15:35 UTC: arm main exited 0 after 4.30 wall-h
- 2026-12-06 15:35 UTC: last arm exited: INDEX status set to needs-writeup
