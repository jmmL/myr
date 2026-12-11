---
id: 2026-12-05_029_managym-w64l2-fdn-train
date: 2026-12-05
agent: Claude
lane: managym-pg
status: diagnostic
branch_or_commit: "manabot/ @ 9b7f9d32dff0d9b9d83ed45fe6de1fad8291fbdb (unmodified); recipe managym-pilot/fdn_w64l2.py (exp 025 fields); evaluator managym-pilot/eval_fdn.py (new)"
seed: "train 0 (deck_seed 0); eval 29"
budget_wall_h: 1.5
budget_cpu_h: ~2.9 (training ~1.5 est. + evals 1.42)
games: 8370 self-play + 3000 eval
records: 1148850 learner transitions
artifacts: ~/.etude/track/fdn-w64l2-train-029; runs/managym-spellbench/train-029.log; runs/managym-spellbench/eval-029
---

# manabot w64l2 damped PG on DraftZero FDN decks, from scratch on the M4

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** manabot's w64l2 damped-policy-gradient baseline (hidden 64, 2 attention layers, tau_scale 0.1,
  default learner) learns FDN limited from scratch on DraftZero's 17lands decks in about 70 minutes on this M4. That
  is 64 MLX streams, cache-capped, at about 330 decisions/s per exp 025: about 1.3M decisions and 7k games.
- **Predicted:**
  - The final checkpoint beats managym's native heuristic at ≥ 0.55 and uniform random at ≥ 0.75. Both are sampled,
    paired over deals, with 100+ pairs each.
  - The score rises monotonically over checkpoints i20 to i120.
- **Null:** the heuristic score's CI covers 0.5 at i120.
- **Single variable:** none (first managym training run on FDN). Recipe defaults except decks (256 admitted
  DraftZero FDN decks, deck_seed 0, closed decklists) and the exp 025 memory caps.

## 2. Setup & Reproducibility
- **Training:**
  ```bash
  cd manabot && nohup uv run etude train ../managym-pilot/fdn_w64l2.py --seed 0 --experiment fdn-w64l2-train-029 \
    --config '{"updates":120,"device":"mps","backend":"mlx","streams":64,"threads":2,"mlx_cache_gib":1,"mlx_memory_gib":5,"checkpoint_every":20,"decks":256,"deck_seed":0}' \
    > ../runs/managym-spellbench/train-029.log 2>&1 &
  ```
  Started 2026-12-05 01:37 UTC. EMA checkpoints `out/policies/000000NN-ema.safetensors` every 20 updates.
- **Evaluation** (`managym-pilot/eval_fdn.py`):
  - Pairs: each draws two distinct decks from the same 256-deck training population, plus a deal seed. It plays the
    deal twice with the policies swapped between seats, so each policy plays each deck once and is on the play once.
  - Decklists are closed. The checkpoint samples from its policy (manabot's evaluator default), on CPU torch, float32.
  - Opponents:
    - `heuristic`: managym's native `Heuristic`.
    - `random`: uniform over the legal actions. Under manabot's manual mana payment that includes payment steps, so it
      is far weaker than Spellbench's `uniform`.
  - 100 pairs per matchup, seed 29. Run by `runs/managym-spellbench/eval-029/queue.sh` as checkpoints appear.
  - Score: the candidate's mean points per pair. CI: 1.96 sd / √pairs.
- **Hidden-information check:** PASS by configuration. Training and evaluation use `decklists: closed`. manabot's
  observation is managym's per-viewer view, with no opponent hand or library.
- **Machine:** shared with exp 030 arena runs at nice 10 (CPU only). Training at nice 0.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 1.55 | 01:37–03:10 UTC including the last evals; training 5,232 s (1.45 h) |
| CPU time (h) | ~2.9 | Training not metered: about 1.5 estimated from 2 collector threads plus the learner host. Evals 1.42 (summed game seconds) |
| GPU | MLX on M4, capped | 1 GiB cache, 5 GiB memory, about 2.7 GB peak (exp 025) |
| Games | 8,370 self-play; 3,000 eval | 0 dropped, 0 incomplete |
| Learner transitions | 1,148,850 | about 133 optimizer steps per update at the end |
| Throughput | 6,118 games/h, 205 decisions/s overall | Halved during 01:45–02:25 by concurrent CPU work (exp 030 arenas, evals); 8.1k games/h once that eased |
| Decisions per game | 198 at the start, 120 at the end | Games shorten as the policy learns |

## 4. Game-Play Evaluation Results
Raw (learner) checkpoints, sampled, 100 pairs each, seed 29, training deck population, closed lists, CPU float32.
The score is the checkpoint's. Pair points: 0 = lost both, 0.5 = split, 1 = won both.

| Checkpoint | vs managym heuristic | pair points 0 / ½ / 1 | vs uniform random | pair points 0 / ½ / 1 |
|---|---|---|---|---|
| i0 (init) | 0.020 ± 0.019 | 96 / 4 / 0 | 0.477 ± 0.062 | 22 / 59 / 18 (+1 at ¼) |
| i20 | 0.100 ± 0.042 | 81 / 18 / 1 | 0.755 ± 0.063 | 8 / 33 / 59 |
| i40 | 0.190 ± 0.054 | 65 / 32 / 3 | 0.890 ± 0.043 | 1 / 20 / 79 |
| i60 | 0.190 ± 0.050 | 63 / 36 / 1 | 0.910 ± 0.038 | 0 / 18 / 82 |
| i80 | 0.200 ± 0.054 | 63 / 34 / 3 | 0.935 ± 0.033 | 0 / 13 / 87 |
| i100 | 0.200 ± 0.054 | 63 / 34 / 3 | 0.935 ± 0.036 | 1 / 11 / 88 |
| i120 | **0.200 ± 0.052** | 62 / 36 / 2 | **0.935 ± 0.033** | 0 / 13 / 87 |

Reference: managym heuristic vs uniform random 0.980 ± 0.019 (100 pairs, same seed).
- Failures: one game, at i0/i20 vs random, exceeded observation capacity (486 permanents > 256) and was scored as a
  draw.
- **EMA checkpoints were evaluated first by mistake.** EMA i20 scored exactly as i0 (0.02 vs the heuristic), because
  manabot's EMA rate is 0.999 per update. At u120 the EMA still holds 0.999^120 ≈ 89% of the initial weights.
  Those runs are kept in `eval-029/ema/` and are not used.

## 5. Diagnostics & Mechanism Findings
- **Predictions:**
  - vs uniform random ≥ 0.75: met (0.935).
  - vs the heuristic ≥ 0.55: refuted (0.20).
  - Monotonic rise: only to i40, then a plateau at 0.19–0.20 for 80 updates.
- **Calibration of the target:** manabot's own far larger runs (w160l8 to w384l8, 256 streams, 400–2,000 updates on
  an L4) score about 43–55% against their native heuristic (`manabot/recipes/tla_trophy.md`). 0.55 for a w64l2 net
  after 120 updates was an over-reach.
- **Schedule.** `IterationSchedule(steps=updates)` sweeps manabot's whole 10k-step reference curve within the 120
  updates:
  - lr is at 1e-4 until about update 27, 4.3e-5 at u60 and 2e-5 at u120.
  - tau falls 0.1 → 0.0063.
  - The plateau starts as lr decays. Exp 031 tests this with the trophy recipe's 2,000-step horizon.
- **Health:** explained variance 0.81 → 0.91, collection KL 0.004, reference KL 0.57, no non-finite values and no
  dropped games. Entropy fell to 0.44 by u41 and ended at 0.61.
- The policy wins most games against random but almost never sweeps the heuristic. It splits about a third of pairs,
  so it wins some games from a strong deck or on the play.

## 6. Verdict & Follow-Up
- **Verdict:** `diagnostic`. manabot's w64l2 damped PG learns FDN limited from scratch on this laptop in under
  1.5 h: 0.48 → 0.94 vs random, 0.02 → 0.20 vs the managym heuristic. With the run-compressed schedule it plateaus
  after about 40 updates (about 2,800 games).
- **Next:**
  1. Exp 031: the trophy-length rate schedule, single variable.
  2. Evaluate raw weights for any manabot run shorter than about 2,000 updates; EMA 0.999 per update is near init.
  3. Before entering a manabot bot into any Spellbench panel, audit `x_managym_v1` for hidden information (exp 026).
