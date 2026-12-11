---
id: 2026-12-05_031_managym-trophy-schedule
date: 2026-12-05
agent: Claude
lane: managym-pg
status: discard
branch_or_commit: "manabot/ @ 9b7f9d32dff0d9b9d83ed45fe6de1fad8291fbdb (unmodified); recipe managym-pilot/fdn_w64l2.py with new schedule_steps field (default None = 029's behaviour); evaluator managym-pilot/eval_fdn.py"
seed: "train 0 (deck_seed 0, as 029); eval 29 (vs anchors), 31 (head-to-head)"
budget_wall_h: 1.5
budget_cpu_h: ~2.7 (training ~1.5 est. + evals 1.23)
games: 8415 self-play + 2600 eval
records: 1130998 learner transitions
artifacts: ~/.etude/track/fdn-w64l2-train-031; runs/managym-spellbench/train-031.log; runs/managym-spellbench/eval-031
---

# manabot on FDN: trophy-length rate schedule vs a schedule compressed into the run

## 1. Pre-Stated Hypothesis & Expected Delta
- **Context (exp 029):**
  - The recipe maps manabot's damped-PG rate schedule (`lr = clamp(0.5 / p^1.1, 5e-6, 1e-4)`,
    `tau = tau_scale / p^0.3`) over `IterationSchedule(steps=updates)`. The run's 120 updates sweep the whole
    10,000-step reference curve.
  - lr falls from 1e-4 after about update 27, to 4.3e-5 at u60 and 2e-5 at u120. tau falls from 0.1 to 0.0063.
  - Against managym's heuristic, 029's raw checkpoints rose 0.02 → 0.10 → 0.19 by u40, then stayed at 0.19 at u60.
- **Hypothesis:** manabot's own `tla_trophy.py` maps the curve over 2,000 updates. Doing the same here keeps lr at
  1e-4 and tau between 0.025 and 0.015 for all 120 updates, and learns more in the same updates.
- **Predicted:** 031's i120 raw checkpoint beats 029's i120 raw head-to-head at ≥ 0.55. It also scores at least 0.05
  above 029's i120 against the managym heuristic. 100 pairs each, sampled.
- **Single variable:** `schedule_steps` 2000 vs 120. Seed 0, decks, streams, threads, MLX caps and updates are as
  in 029.

## 2. Setup & Reproducibility
```bash
cd manabot && nohup uv run etude train ../managym-pilot/fdn_w64l2.py --seed 0 --experiment fdn-w64l2-train-031 \
  --config '{"updates":120,"device":"mps","backend":"mlx","streams":64,"threads":2,"mlx_cache_gib":1,"mlx_memory_gib":5,"checkpoint_every":20,"decks":256,"deck_seed":0,"schedule_steps":2000}' \
  > ../runs/managym-spellbench/train-031.log 2>&1 &
```
- Started 02:30 UTC while 029 trained its last ~50 updates on the same GPU. The comparison is at equal updates, so
  contention affects time only.
- Evaluation: `runs/managym-spellbench/eval-031/queue.sh`, the same evaluator and seeds as 029. Raw checkpoints
  are evaluated, since EMA is near init at this length (see 029).
- **Hidden-information check:** PASS by configuration (closed decklists), as in 029.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 1.45 | 02:30–03:52 UTC including evals; training 4,411 s (1.23 h) |
| CPU time (h) | ~2.7 | Training not metered: about 1.5 estimated. Evals 1.23 (summed game seconds) |
| Games | 8,415 self-play; 2,600 eval | 0 dropped |
| Learner transitions | 1,130,998 | |
| Throughput | 9,437 games/h, 353 decisions/s overall | Less contention than 029; its first 35 min overlapped 029's tail |

## 4. Game-Play Evaluation Results
Raw checkpoints, sampled, 100 pairs each. Seed 29 against the anchors, the same deals as 029. Seed 31 for the
head-to-head.

| Checkpoint | vs managym heuristic | 029 same update | vs uniform random | 029 same update |
|---|---|---|---|---|
| i20 | 0.060 ± 0.032 | 0.100 | 0.745 ± 0.058 | 0.755 |
| i40 | 0.155 ± 0.046 | 0.190 | 0.865 ± 0.046 | 0.890 |
| i60 | 0.215 ± 0.051 | 0.190 | 0.885 ± 0.041 | 0.910 |
| i80 | 0.250 ± 0.057 | 0.200 | 0.900 ± 0.042 | 0.935 |
| i100 | 0.195 ± 0.052 | 0.200 | 0.920 ± 0.036 | 0.935 |
| i120 | **0.195 ± 0.048** | 0.200 | **0.925 ± 0.035** | 0.935 |

**Head-to-head, 031 i120 vs 029 i120** (seed 31, 100 pairs): **0.515 ± 0.045**. Pair points: 9 lost both, 79 split,
12 won both. As the seat-0 player 031 scored 0.56; as seat 1, 0.47.

## 5. Diagnostics & Mechanism Findings
- **Both predictions refuted.** The head-to-head is 0.515 (predicted ≥ 0.55). Against the heuristic at i120, 031 is
  0.005 below 029 (predicted at least 0.05 above).
- The two curves track each other within CIs at every checkpoint. 031's i80 peak (0.25) is not significant against
  its own i60 or i100, nor against 029's 0.20.
- So the lr/tau decay in 029 does not explain its plateau. At this model size and data volume (w64l2, about 1.1M
  decisions), both schedules saturate at about 0.20 vs the heuristic and about 0.93 vs random.
- The bottleneck is elsewhere: capacity (w64l2 is manabot's smallest net), data (manabot's runs see 10–100× more
  decisions), or the flat FDN deck mix.
- **79 of 100 head-to-head pairs split.** With seat-swapped deals, the deck decides most games between two policies
  this close, so a head-to-head needs many pairs to resolve small differences.
- **Health:**
  - Entropy ended higher, 0.81 vs 029's 0.61, as expected with tau about 2.3× larger at the end.
  - Explained variance 0.87. Collection KL 0.006.
- **Throughput** was higher than 029 (9.4k vs 6.1k games/h), mostly from less CPU contention. Learning took 22 vs
  34 s per update.

## 6. Verdict & Follow-Up
- **Verdict:** `discard`. Over 120 updates, the trophy-length schedule neither beats the compressed one head-to-head
  (0.515 ± 0.045) nor raises the heuristic score (0.195 vs 0.200). The schedule is not the lever at this scale. Exp
  032 checks both arms at a second seed.
- **Next:**
  - To move the heuristic score, try capacity (w160l8 per manabot's tla-v1/v2, memory permitting) or more data
    (longer runs).
  - Measure with more pairs or anchors: the 0.20 ± 0.05 heuristic anchor saturates on split pairs.
