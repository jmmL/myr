---
id: 2026-12-05_040_managym-vs-mheur-capacity
date: 2026-12-05
agent: Claude
lane: managym-pg
status: diagnostic
branch_or_commit: "manabot/ @ 9b7f9d32 (unmodified); managym-pilot/fdn_w64l2.py new field opponent (default self = 029-037 behaviour); managym-pilot/mheur_opponent.py (routes the non-learning seat to managym.Heuristic by replacing collection._opponent_actions in-process); job `vsmheur` in fdn_w64l2_seeds.py"
seed: "run seed 0 (deck_seed 0); eval_fdn seed 29 (vs heuristic = mheur), 40 (head-to-head); ladder seed 40"
budget_wall_h: 1.5
budget_cpu_h: "~3 expected"
games: 9533 training + 800 eval_fdn + 200 ladder
records: 0
artifacts: ~/.etude/track/fdn-w64l2-vsmheur/vsmheur@0; runs/managym-spellbench/eval-040; runs/ladder/
---

# Capacity test: can w64l2 beat managym's heuristic when trained directly against it?

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why (meta review §5.3):**
  - Every w64l2 self-play run (029–037) plateaus at about 0.20 against the heuristic in eval_fdn (the native mheur via manabot's adapter), whatever the
    knob.
  - Training directly against the fixed opponent separates two explanations:
    - **Capacity / representation bound:** it cannot beat mheur even when mheur is its only opponent.
    - **Self-play-dynamics bound:** it can, so the self-play signal is what limits it.
- **Arm:** `vsmheur@0` is 033's `autopay@0` config with one change: one learning seat, whose opponent is
  `managym.Heuristic` (mheur), instead of self-play.
  - Auto-pay, so the result can enter the ladder.
  - 64 streams, compressed 120-step schedule, stopped at u60 like 033.
  - One seed, per the screening rule.
- **Control:** 033's `autopay@0` i60 (self-play, same seed and config). It has existed since 033 and is not re-run.
- **Primary metric:**
  - Ladder, seed 40, 100 pairs each: `mpol-vsm0-i60` vs mheur, and the control `mpol-ap0-i60` vs mheur on the same
    deals.
  - D = vsm − control, paired by deal.
- **Predicted:**
  - vsm i60 vs mheur = 0.40, control = 0.25, D = +0.15.
  - vs the heuristic in eval_fdn (seed 29): vsm i60 0.30 (control 0.225).
- **Rule** (vsm i60's ladder score vs mheur):

  | Outcome | Reading |
  |---|---|
  | ≥ 0.50 | Capacity suffices; self-play is the bottleneck. Next: league / fixed-opponent mixing (§5.6) |
  | ≤ 0.35 and D's upper bound < +0.10 | Capacity or representation bound. Stop tuning w64l2; change the model |
  | Otherwise | `inconclusive`; flag whether its curve is still rising (`not plateaued`) |

- **Single variable:** the opponent (self vs mheur) and therefore the learning seat count (both vs one). That
  coupling is inherent: a fixed opponent cannot learn.
- **Deployment mode:** raw sampled policy, as in all manabot evals.

- **Amendment (10:47 UTC, before any 040 evaluation result was seen):**
  - The ladder cannot seat two engine-native players in one game (`mpol` vs `mheur`), so the pre-registered ladder
    primary cannot run.
  - It is also unnecessary. eval_fdn's `heuristic` is manabot's `HeuristicPlayer`, a thin adapter over the same
    native `managym.Heuristic` (`manabot/sim/heuristic.py`). The 029–037 "vs heuristic" numbers were already scores
    against mheur.
  - **Primary is now:** eval_fdn, vsm i60 vs heuristic, 100 pairs, seed 29: the same deals as 033's control
    `autopay@0` i60 (0.225 ± 0.056). D is paired by pair where the per-pair files allow, otherwise unpaired.
  - The prediction and rule carry over unchanged: 0.40 vs mheur, control 0.225, thresholds 0.50 / 0.35.
  - **Ladder secondary:** `mpol-vsm0-i60` vs `g011lg`, 100 pairs, seed 34: the deals of 034's D1, where the control
    `mpol-ap0-i60` scored 0.355.

## 2. Setup & Reproducibility
```bash
cd manabot && ../experiments/run_logged.sh 2026-12-05_040_managym-vs-mheur-capacity train -- \
  uv run etude train ../managym-pilot/fdn_w64l2_seeds.py --job vsmheur --seed 0 --experiment fdn-w64l2-vsmheur --until updates=60
```
- Pre-launch smoke: 2 updates, 4 streams, CPU/torch, run twice (`smoke-040`, `smoke-040b`), both finished.
  `learning_seats` was `one`, `mana_payment` `auto`, and mheur answered 692 opponent decisions over 9 games.
- Memory: 029–033's footprint at this size is 1.0–1.3 GB under the 0.5 / 3.5 GiB MLX caps; nothing else heavy runs.
- **Evals:** `runs/managym-spellbench/eval-040/evals.sh`.
  - Its two ladder lines (`mpol-*` vs `mheur`) failed at once: the ladder seats only one engine-native player per
    game. The amendment in §1 covers this.
  - The g011lg ladder arm ran separately:
    `python3 tools/ladder/ladder.py play mpol-vsm0-i60 g011lg --pairs 100 --seed 34`, via run_logged.
- **Hidden-information check:**
  - Learner: PASS by configuration (closed decklists), as in 029.
  - Opponent: mheur reads only the chooser's detached view (`VectorEnv.decision_observations`).

## 3. Compute Budget & Throughput
- **Training:**
  - 0.22 wall-h (10:29–10:43 UTC), about 0.45 CPU-h (2 threads plus MLX).
  - 60 updates and 9,533 games.
  - mheur answered 732,269 opponent decisions.
- **Evals:**
  - Three eval_fdn runs vs the heuristic, about 80 s wall each with 2 workers.
  - Head-to-head 264 s.
  - About 0.1 CPU-h together.
- **Ladder secondary:** 200 games, 1.15 wall-h at nice 10 under a load of about 20, 0.77 CPU-h.
- **Total:** 1.4 wall-h (10:29–11:55 UTC), about 1.3 CPU-h.

## 4. Game-Play Evaluation Results
**Primary: eval_fdn vs the heuristic (= native mheur), seed 29, 100 pairs.**
- These are the same 100 deals as 033's control `autopay@0` i60. Deals were verified identical by pair, deck
  names and deal seed.
- D is paired by pair: vsm − control.

| Checkpoint | Score ± 95% CI | Pair points [1 / ½ / 0] | Control ap0 i60 | D (paired) |
|---|---|---|---|---|
| vsm i20 | 0.015 ± 0.017 | 0 / 3 / 97 | 0.225 ± 0.056 | −0.210 ± 0.058 |
| vsm i40 | 0.000 ± 0.000 | 0 / 0 / 100 | 0.225 | −0.225 ± 0.056 |
| vsm i60 | 0.010 ± 0.014 | 0 / 2 / 98 | 0.225 | −0.215 ± 0.056 |

- Window mean (i20–i60): 0.008, against the control's 0.225.
- **Head-to-head** (eval_fdn, seed 40, 100 pairs):
  - vsm i60 vs control ap0 i60: 0.085 ± 0.037, pair points [0 / 17 / 83].
  - By seat: 0.09 on the play, 0.08 on the draw.
- **Ladder secondary:** `mpol-vsm0-i60` v `g011lg`, seed 34, 100 pairs, on 034 D1's deals (all 100 pairs have
  the same decks).

  | Player | Score vs g011lg ± 95% CI | Pair points [1 / ½ / 0] |
  |---|---|---|
  | vsm i60 | 0.075 ± 0.035 | 0 / 15 / 85 |
  | control ap0 i60 (034 D1) | 0.355 ± 0.071 | |
  | D, paired | −0.280 ± 0.079 | |

  - 200 games, 0 invalid.
  - 4,130 s wall (1.15 h at nice 10 under a load of about 20), 2,773 CPU-s.

## 5. Diagnostics & Mechanism Findings *(training metrics: diagnostic only)*
**From update 5, the learner lost almost every training game, so it had no learning signal.**

| Update | 0 | 1 | 2 | 5 | 10 | 20 | 40 | 60 |
|---|---|---|---|---|---|---|---|---|
| value target mean (vsm) | −0.07 | −0.52 | −0.71 | −0.94 | −0.98 | −0.98 | −0.99 | −0.99 |
| value target mean (control) | 0.07 | 0.10 | 0.09 | −0.03 | 0.02 | −0.02 | 0.13 | 0.14 |
| fresh-row retention (vsm) | 0.25 | 0.25 | 0.25 | 0.25 | 0.12 | 0.22 | 0.019 | 0.013 |
| \|advantage\| mean (vsm) | 0.070 | 0.100 | 0.045 | 0.017 | 0.007 | 0.010 | 0.007 | 0.006 |
| \|advantage\| mean (control) | 0.034 | 0.039 | 0.036 | 0.062 | 0.090 | 0.125 | 0.110 | 0.105 |
| value explained variance (vsm / control) | 0.03 / 0.00 | | | −0.02 / 0.54 | −0.02 / 0.80 | 0.00 / 0.86 | 0.01 / 0.86 | 0.01 / 0.87 |

- **The mechanism.**
  - An untrained policy almost never beats mheur. The ladder puts `uniform` at −574 Elo vs mheur, about a 3.5%
    win rate.
  - The value head learns "−1 everywhere" and the advantages collapse to about 0.006.
  - manabot's source selection (threshold 0.01) then drops almost every row: 71 of 5,383 actor rows were kept at
    u60.
  - Self-play is a curriculum: each seat wins about half its games, so the advantages carry signal from the start.
- **The policy also got slightly worse than its start.** Scores went from about 3% (the uniform-like init) to
  0–1.5%. There was no signal to learn from and no wins to reinforce.
- **Not a plumbing bug.**
  - Opponent rows are stream indices (`collector.opponent_mode == "random"` uses the same convention).
  - eval_fdn uses the same native heuristic through `HeuristicPlayer.act` → `select_action(obs)`.
  - The smoke runs had mheur answering every opponent decision with game resets at each new generation.
  - The h2h vs the control (0.085) agrees with the eval_fdn scores.
- Correction recorded in §1's amendment and in 034 §5: eval_fdn's heuristic and the ladder's mheur are the same
  native selector.

## 6. Verdict & Follow-Up
- **Verdict: `diagnostic`.** The pre-registered rule reads "≤ 0.35 and D's upper bound < +0.10 → capacity-bound"
  (D = −0.215 ± 0.056). That reading would be wrong.
  - The run never had a usable reward. It measured a sparse-reward cold start, not the net's capacity.
  - The capacity question stays open.
- **Prediction:** vsm i60 0.40 vs mheur. Observed 0.010. The miss is total: the cold-start reward collapse was not
  anticipated.
- **Lesson for the protocol:** the pre-launch smoke printed the arithmetic (seats, opponent decisions) but not the
  learning signal.
  - For any run with a fixed or stronger opponent, the smoke should also print the value-target mean and the
    retention rate.
  - −0.5 by update 1 was visible in 040's own update-1 metrics.
- **Follow-up: 2026-12-05_041** runs the same capacity test, warm-started from the control's i60 (0.225 vs
  heuristic), with a matched self-play continuation as control.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-05 10:29 UTC: arm train started (pid 58068): uv run etude train ../managym-pilot/fdn_w64l2_seeds.py --job vsmheur --seed 0 --experiment fdn-w64l2-vsmheur --until updates=60
- 2026-12-05 10:43 UTC: arm train exited 0 after 0.22 wall-h
- 2026-12-05 10:43 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 10:44 UTC: arm fdn-i20 started (pid 58872): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-040/vsm-i20-v-heuristic --checkpoint ~/.etude/track/fdn-w64l2-vsmheur/vsmheur@0/out/policies/00000020-raw.safetensors --opponent heuristic --pairs 100 --workers 2
- 2026-12-05 10:44 UTC: arm ladder-ctl started (pid 58870): python3 tools/ladder/ladder.py play mpol-ap0-i60 mheur --pairs 100 --seed 40
- 2026-12-05 10:44 UTC: arm ladder-vsm started (pid 58869): python3 tools/ladder/ladder.py play mpol-vsm0-i60 mheur --pairs 100 --seed 40
- 2026-12-05 10:44 UTC: arm ladder-ctl exited 1 after 0.00 wall-h
- 2026-12-05 10:44 UTC: arm ladder-vsm exited 1 after 0.00 wall-h
- 2026-12-05 10:46 UTC: arm fdn-i20 exited 0 after 0.02 wall-h
- 2026-12-05 10:46 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 10:46 UTC: arm fdn-i40 started (pid 59005): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-040/vsm-i40-v-heuristic --checkpoint ~/.etude/track/fdn-w64l2-vsmheur/vsmheur@0/out/policies/00000040-raw.safetensors --opponent heuristic --pairs 100 --workers 2
- 2026-12-05 10:46 UTC: arm ladder-vsm-g011lg started (pid 59028): python3 tools/ladder/ladder.py play mpol-vsm0-i60 g011lg --pairs 100 --seed 34
- 2026-12-05 10:47 UTC: arm fdn-i40 exited 0 after 0.02 wall-h
- 2026-12-05 10:47 UTC: arm fdn-i60 started (pid 59132): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-040/vsm-i60-v-heuristic --checkpoint ~/.etude/track/fdn-w64l2-vsmheur/vsmheur@0/out/policies/00000060-raw.safetensors --opponent heuristic --pairs 100 --workers 2
- 2026-12-05 10:49 UTC: arm fdn-i60 exited 0 after 0.02 wall-h
- 2026-12-05 10:49 UTC: arm h2h started (pid 59409): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-040/vsm-i60-v-ap0-i60 --checkpoint ~/.etude/track/fdn-w64l2-vsmheur/vsmheur@0/out/policies/00000060-raw.safetensors --opponent ~/.etude/track/fdn-w64l2-autopay/autopay@0/out/policies/00000060-raw.safetensors --pairs 100 --seed 40 --workers 2
- 2026-12-05 10:53 UTC: arm h2h exited 0 after 0.07 wall-h
- 2026-12-05 10:54 UTC: observed: vsm i60 0.010 vs heuristic (ctl 0.225, D -0.215+-0.056); cold-start reward collapse -> diagnostic, follow-up 041
- 2026-12-05 11:55 UTC: arm ladder-vsm-g011lg exited 0 after 1.14 wall-h
- 2026-12-05 11:55 UTC: last arm exited: INDEX status set to needs-writeup
