---
id: 2026-12-05_032_managym-schedule-seed1
date: 2026-12-05
agent: Claude
lane: managym-pg
status: diagnostic
branch_or_commit: "manabot/ @ 9b7f9d32dff0d9b9d83ed45fe6de1fad8291fbdb (unmodified); managym-pilot/fdn_w64l2_seeds.py (training_jobs wrapper over fdn_w64l2.py); evaluator managym-pilot/eval_fdn.py"
seed: "run seed 1 (deck_seed 0); eval 29 (vs heuristic), 32 (head-to-head)"
budget_wall_h: 1.5
budget_cpu_h: ~2.4 (training ~1.8 est. + evals 0.58)
games: 8375 self-play + 1000 eval
records: 1219797 learner transitions
artifacts: ~/.etude/track/fdn-w64l2-seed1/{compressed@1,trophy@1}; runs/managym-spellbench/eval-032
---

# Seed replicate: compressed vs trophy-length rate schedule (exps 029 / 031) at run seed 1

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why:** 029 vs 031 is a single-seed comparison, so seed-to-seed variance in training is unmeasured.
- **Arms:** both at run seed 1 (same 256 decks), side by side.
  - `compressed`: 029's config.
  - `trophy`: 031's config, `schedule_steps=2000`.
- **Predicted:**
  - The seed-1 `trophy` i120 vs seed-1 `compressed` i120 head-to-head lands on the same side of 0.5 as 031 vs 029.
  - Each arm's i120 score against the managym heuristic is within ±0.06 of its seed-0 value.
- **Deviation from 029/031:** MLX caps are lower (cache 0.5 GiB, memory 3.5 GiB, against 1 / 5). 031 reached a
  5.3 GB footprint at the 5 GiB cap, and two such runs would break the one-eighth-free rule on this 16 GiB host. The
  caps bound memory and should not change the computation. Any speed change is reported.

- **Amendment (03:58 UTC, before any 032 checkpoint was evaluated):**
  - Both arms stop at u60 and are compared at i60. The predictions above apply at i60 against the seed-0 i60 values
    (029 0.19, 031 0.215 vs the heuristic).
  - Reason: running two arms at once took about 65 s per update each, so 120 updates would take about 2.2 h of
    training, over the 1.5 wall-h budget.
  - Both seed-0 runs had plateaued against the heuristic by u40–60.
  - Each run is stopped by SIGTERM after its 00000060 raw checkpoint is written. The compressed arm's schedule still
    spans 120 steps, so its i60 has the same lr and tau as 029's i60.

## 2. Setup & Reproducibility
- `runs/managym-spellbench/eval-032/launch.sh` runs the arms and evals:
  1. It waits for 031 to finish, then starts `compressed`.
  2. After the first update it checks `compressed`'s footprint, and starts `trophy` only if both runs together leave
     at least 2 GiB free. Otherwise `trophy` runs after `compressed`.
  3. Each arm's raw i40, i80 and i120 are evaluated against the managym heuristic, 100 pairs, seed 29.
  4. Finally, the two i120 checkpoints play each other: 100 pairs, seed 32.
- Training command for each job:
  ```bash
  cd manabot && uv run etude train ../managym-pilot/fdn_w64l2_seeds.py --job <compressed|trophy> --seed 1 --experiment fdn-w64l2-seed1
  ```
- **Hidden-information check:** PASS by configuration (closed decklists), as in 029.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 1.1 | 03:46–04:52 UTC including evals. Training 3,220 s (compressed) and 3,075 s (trophy), side by side |
| CPU time (h) | ~2.4 | Training not metered: about 1.8 estimated (as 029, per training second). Evals 0.58 (summed game seconds) |
| Games | 8,375 self-play (4,123 + 4,252); 1,000 eval | 0 dropped |
| Learner transitions | 1,219,797 (630,414 + 589,383) | |
| Throughput | about 5.7k (compressed) and 8.0k (trophy) games/h | Two arms shared the GPU, plus 034's arena arms and evals on CPU. Learning took 38 / 25 s per update |
| Peak footprint | 1.0 GB (compressed) at the first check | Under the lower cap. 69% of memory was free with both arms running |

Both arms reached update 61 before SIGTERM landed. The i60 raw checkpoints are evaluated.

## 4. Game-Play Evaluation Results
Raw checkpoints, sampled, 100 pairs each. Seed 29 against the heuristic: the same deals as 029 and 031.

| Arm | Run seed | i40 vs heuristic | i60 vs heuristic | i60 pair points 0 / ½ / 1 |
|---|---|---|---|---|
| compressed | 0 (029) | 0.190 ± 0.054 | 0.190 ± 0.050 | 63 / 36 / 1 |
| compressed | 1 (032) | 0.200 ± 0.056 | **0.205 ± 0.056** | 63 / 33 / 4 |
| trophy | 0 (031) | 0.155 ± 0.046 | 0.215 ± 0.051 | — |
| trophy | 1 (032) | 0.150 ± 0.047 | **0.225 ± 0.053** | 57 / 41 / 2 |

**Head-to-head, seed-1 trophy i60 vs seed-1 compressed i60** (seed 32, 100 pairs): **0.505 ± 0.049**. Pair points:
12 lost both, 75 split, 13 won both. Seed 0 at i120 (031 vs 029) was 0.515 ± 0.045.

## 5. Diagnostics & Mechanism Findings
- **Predictions:**
  - Same side of 0.5 as seed 0: nominally met (0.505 and 0.515), but both CIs cover 0.5 widely. The direction is not
    resolved at either seed.
  - Each arm within ±0.06 of its seed-0 value: met. The differences are +0.015 (compressed) and +0.010 (trophy) at
    i60, and +0.010 and −0.005 at i40.
- **Seed-to-seed training variance is small** at this scale, relative to the ±0.05 eval CI. Both arms trace the
  same curve at both seeds: trophy lags at i40 (0.15 vs 0.19–0.20), and both meet at 0.20–0.225 by i60.
- So 031's null holds at a second seed. The rate schedule does not move the heuristic score in 60–120 updates.
- **Health:** at u61, entropy 0.51 (compressed) and 0.61 (trophy), explained variance 0.89 for both, no non-finite
  values.
- **Footprint:** the lower MLX cap (0.5 / 3.5 GiB) kept two concurrent runs well inside memory. It did not visibly
  change the curve, but learning time per update rose with contention (38 s vs 029's 34 s).

## 6. Verdict & Follow-Up
- **Verdict:** `diagnostic`. A seed replicate confirming 031's `discard`:
  - At seed 1 the two schedules are equal head-to-head at i60 (0.505 ± 0.049).
  - Both arms reproduce their seed-0 heuristic scores within 0.015.
  - Across four runs and two schedules, the plateau at about 0.20 vs the managym heuristic is robust.
- **Next:** the schedule is closed. Exp 033 (auto mana payment) and a larger per-update batch are the remaining
  cheap levers.
