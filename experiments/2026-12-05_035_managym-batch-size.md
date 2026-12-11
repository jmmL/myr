---
id: 2026-12-05_035_managym-batch-size
date: 2026-12-05
agent: Claude
lane: managym-pg
status: discard
branch_or_commit: "manabot/ @ 9b7f9d32dff0d9b9d83ed45fe6de1fad8291fbdb (unmodified); recipe managym-pilot/fdn_w64l2.py (existing `transitions` field, no code change); evaluator managym-pilot/eval_fdn.py"
seed: "run seed 0 (deck_seed 0, as 029); eval 29 (vs heuristic), 35 (head-to-head)"
budget_wall_h: 1.5
budget_cpu_h: ~2.05 (training ~1.25 est. + evals 0.80)
games: 4682 self-play + 2200 eval
records: 768849 learner transitions
artifacts: ~/.etude/track/fdn-w64l2-t128-035; ~/.etude/track/fdn-w64l2-t256-035; runs/managym-spellbench/eval-035
---

# manabot on FDN: larger per-update batches at equal data and equal schedule position

## 1. Pre-Stated Hypothesis & Expected Delta
- **Context:**
  - Exps 029 and 031–033 plateau at 0.19–0.225 against the managym heuristic from about u40. Neither schedule
    (031/032), run seed (032) nor payment mode (033) moved it.
  - The recipe collects `transitions=64` per stream per update. With 64 streams and both seats learning, that is
    about 7.8k rows per update. The learner keeps the top 25% of rows by advantage (advantage_quantile 0.75), about
    2k rows.
  - manabot's own default is `transitions=256`. Its w64 trophy run sees about 48k transitions per update and reaches
    60% against its heuristic by u100.
- **Hypothesis:** small per-update batches make the per-update advantage threshold and value targets noisy. Larger
  batches at the same total data learn a stronger policy.
- **Arms** (all run seed 0, manual payment, 64 streams, 256 decks, MLX caps 0.5 / 3.5 GiB):

  | Arm | transitions | Schedule horizon (`updates`) | Stop (`--until`) | Data ≈ |
  |---|---|---|---|---|
  | t64 (exists: 029) | 64 | 120 | i60 | 029's u60 |
  | t128 | 128 | 60 | i30 | same |
  | t256 | 256 | 30 | i15 | same |

  - Each arm stops at half its schedule horizon, as 029's i60 sits at half of 120. So lr and tau are at the same point
    of manabot's reference curve, and total data is about equal.
- **Predicted:**
  - t256 i15 scores ≥ 0.27 against the managym heuristic (029 i60: 0.19; 032 compressed i60: 0.205).
  - t256 i15 scores ≥ 0.58 head-to-head against 029 i60.
  - t128 falls between t64 and t256 (dose-response).
- **Null:** both arms stay within the 0.19–0.225 plateau and their head-to-head CIs cover 0.5.
- **Single variable:** transitions per update, with updates scaled to hold data and schedule position. The number
  of policy refreshes falls with it: 60 → 30 → 15. That is inherent to the comparison.

## 2. Setup & Reproducibility
```bash
cd manabot && uv run etude train ../managym-pilot/fdn_w64l2.py --seed 0 --experiment fdn-w64l2-t256-035 --until updates=15 \
  --config '{"updates":30,"transitions":256,"device":"mps","backend":"mlx","streams":64,"threads":2,"mlx_cache_gib":0.5,"mlx_memory_gib":3.5,"checkpoint_every":5,"decks":256,"deck_seed":0}'
# t128: "updates":60,"transitions":128,"checkpoint_every":10, --until updates=30, experiment fdn-w64l2-t128-035
```
- Orchestration: `runs/managym-spellbench/eval-035/run.sh`.
  1. It starts t256 and measures its footprint after the first update.
  2. It starts t128 only if the 1/8-free rule holds with both arms running.
- Evaluation: raw checkpoints, sampled, 100 pairs, seed 29 against the heuristic. Head-to-head of each final vs 029
  i60, seed 35.
  - Secondary: greedy (`greedy:` prefix) vs the heuristic for each final and for 029 i120.
- **Hidden-information check:** PASS by configuration (closed decklists), as in 029.

## 3. Compute Budget & Throughput
| Metric | t256 | t128 | t64 reference (032 `compressed@1`) |
|---|---:|---:|---:|
| Updates | 15 | 30 | 61 |
| Training seconds | 2,029 | 2,357 | 3,220 |
| Learner transitions | 340,038 | 428,811 | 630,414 |
| Rows per update | 22,669 | 14,294 | 10,335 |
| Learning / collection per update (s) | 108.5 / 22.0 | 31.0 / 7.3 | 38.3 / 8.6 |
| Games | 2,030 | 2,652 | 4,123 |
| Peak footprint | about 1.6 GB | about 1.2 GB | about 1.0 GB |

- Wall time 0.8 h (05:36–06:24 UTC including evals). The two arms trained side by side alongside 034's D arena
  arms.
- CPU: training about 1.25 h, estimated as in 029. Evals 0.80 h (summed game seconds, 2,200 games).
- **Design error: data was not equal.** Rows per update are not proportional to `transitions`. They fit
  rows ≈ 6.2k + 64 × transitions. The constant is the `complete-games` batch closure, which finishes the games in
  progress at each update.
  - So t256 saw 54% and t128 68% of the t64 run's data at its i60.
  - The pre-registered comparison (vs 029 i60) is at equal schedule position and about equal training time, not
    equal data. Matched-data readings follow in §4.
  - `etude --until learner_transitions=N` is not honoured (a smoke run ignored it), so stopping by data needs
    per-update arithmetic.

## 4. Game-Play Evaluation Results
Raw checkpoints, 100 pairs each. Against the managym heuristic, seed 29 (029's deals). Head-to-head, seed 35.

| Checkpoint | Transitions | vs heuristic (sampled) | Pair points 0 / ½ / 1 |
|---|---:|---|---|
| t256 i5 | about 113k | 0.030 ± 0.023 | 94 / 6 / 0 |
| t256 i10 | about 227k | 0.085 ± 0.037 | 83 / 17 / 0 |
| t256 i15 | 340k | **0.110 ± 0.041** | 78 / 22 / 0 |
| t128 i10 | about 143k | 0.035 ± 0.025 | 93 / 7 / 0 |
| t128 i20 | about 286k | 0.100 ± 0.039 | 80 / 20 / 0 |
| t128 i30 | 429k | **0.145 ± 0.047** | 72 / 27 / 1 |
| t64 i20 (029 / 032) | about 245k | 0.100 / — | |
| t64 i40 (029 / 032) | about 438k | 0.190 / 0.200 | |
| t64 i60 (029 / 032) | about 620k | 0.190 / 0.205 | |

**Head-to-head against 029 i60** (t64, about 620k transitions):

| Matchup | Score | Pair points 0 / ½ / 1 |
|---|---|---|
| t256 i15 vs 029 i60 | **0.340 ± 0.061** | 40 / 52 / 8 |
| t128 i30 vs 029 i60 | **0.400 ± 0.057** | 29 / 62 / 9 |

**Greedy (argmax) vs the heuristic, secondary:**

| Checkpoint | Greedy | Sampled |
|---|---|---|
| 029 i120 | 0.215 ± 0.053 | 0.200 |
| t128 i30 | 0.120 ± 0.042 | 0.145 |
| t256 i15 | **0.000** (200/200 lost; games about 100 steps) | 0.110 |

## 5. Diagnostics & Mechanism Findings
- **Predictions refuted, in the opposite direction:**
  - t256 i15 scored 0.11 against the heuristic (predicted ≥ 0.27) and 0.34 against 029 i60 (predicted ≥ 0.58).
  - The ordering holds as a dose-response, but reversed: t64 > t128 > t256 at the same schedule position and similar
    training time (about 2,000–2,350 s; t64 reached i40 at about 2,100 s). Both head-to-head CIs exclude 0.5.
- **At matched data** the gap is smaller but in the same direction:
  - At about 430k transitions, t128 i30 scores 0.145 vs t64 i40's 0.19–0.20 (CIs about ±0.05).
  - At about 230–290k, all three batch sizes score about 0.09–0.10.
  - The schedule is not matched here: at equal data, the larger-batch arm sits later on its lr/tau curve. So the
    matched-data reading is suggestive only.
- **Mechanism (consistent, not proven):** the policy improves per update rather than per transition at this scale.
  Fewer, larger updates make fewer policy refreshes and fewer optimizer steps on fresher data.
  - manabot's 48k-transitions-per-update runs work because they run for hundreds of updates on an L4. Matching their
    batch without their update count costs refreshes.
- **Greedy collapse at t256 i15:** the argmax policy lost all 200 games in about 100 steps. Its sampled play won 22.
  An early policy's mode can be a degenerate line, such as passing, that sampling escapes.
  - Greedy only helps the well-trained 029 i120, by +0.015, inside the CI. Together with 034's D1/D2, greedy play
    gives manabot policies no reliable gain, unlike the gym lane's g011 (+0.09).
- **Health:** entropy 0.61 for both arms, explained variance 0.89–0.90, no non-finite values, nothing dropped.

## 6. Verdict & Follow-Up
- **Verdict:** `discard`. Larger per-update batches are worse at equal schedule position and similar training time:
  - Against the heuristic: 0.11 (t256) and 0.145 (t128) vs 0.19–0.205 (t64).
  - Head-to-head against t64: 0.34 ± 0.061 and 0.40 ± 0.057.
  - At matched data they are also behind, but that comparison is confounded by the schedule.
- **Lessons:**
  - Rows per update ≈ 6.2k + 64 × transitions under `complete-games` closure with 64 streams. Smaller `transitions`
    barely shrinks the batch (t32 ≈ 8.2k rows), so the batch-size lever below t64 is not reachable without fewer
    streams.
  - `--until learner_transitions` is not honoured. Stop by updates.
- **Next:** if updates, not data, are the binding constraint, more optimizer work per collected batch (epochs 2) is
  the cheap test (exp 036).
