---
id: 2026-12-05_036_managym-epochs2
date: 2026-12-05
agent: Claude
lane: managym-pg
status: discard
branch_or_commit: "manabot/ @ 9b7f9d32dff0d9b9d83ed45fe6de1fad8291fbdb (unmodified); managym-pilot/fdn_w64l2.py new field epochs (default 1 = 029-035 behaviour) passed to DampedPolicyLearning.epochs; job `epochs2` in managym-pilot/fdn_w64l2_seeds.py; evaluator managym-pilot/eval_fdn.py"
seed: "run seeds 0 and 1 (deck_seed 0); eval 29 (vs heuristic), 36 (head-to-head)"
budget_wall_h: 1.5
budget_cpu_h: ~2.2 (training ~1.8 est. + evals 0.42)
games: 5544 self-play + 1200 eval
records: 764350 learner transitions
artifacts: ~/.etude/track/fdn-w64l2-epochs2/epochs2@{0,1}; runs/managym-spellbench/eval-036
---

# manabot on FDN: two learner passes per rollout (epochs 2)

## 1. Pre-Stated Hypothesis & Expected Delta
- **Context:**
  - 029 and 031–033 plateau at about 0.20 against the managym heuristic.
  - 035 found that fewer, larger updates are worse. Against the heuristic: t256 0.11 and t128 0.145 vs t64
    0.19–0.205. Head-to-head against t64: 0.34 and 0.40. That suggests the amount of optimization per update, not
    data, binds at this scale.
  - manabot's damped PG defaults to one epoch. Its docstring allows more passes under the same collection-KL and
    clipping guards.
- **Hypothesis:** two passes over each admitted rollout extract more improvement per update at equal data and equal
  policy refreshes.
- **Predicted:**
  - epochs2 i40 scores ≥ 0.26 against the managym heuristic. epochs1 i40 scored 0.19 (029, seed 0) and 0.20 (032
    `compressed@1`, seed 1).
  - epochs2 i40 scores ≥ 0.57 head-to-head against the epochs1 run of the same seed at i40. 100 pairs each, seed 36.
- **Null:** within the plateau, with head-to-head CIs covering 0.5.
- **Single variable:** `epochs` 2 vs 1. Otherwise 029's config: t64, 64 streams, 256 decks, the compressed schedule
  over 120 steps, and 032's MLX caps.
  - Runs stop at u40 (`--until updates=40`), where epochs1 had already reached its plateau.
  - Learning time per update roughly doubles. This is compared at equal updates and data, not equal time, and the
    report states the time cost.

## 2. Setup & Reproducibility
```bash
cd manabot && uv run etude train ../managym-pilot/fdn_w64l2_seeds.py --job epochs2 --seed <0|1> \
  --experiment fdn-w64l2-epochs2 --until updates=40
```
- Orchestration: `runs/managym-spellbench/eval-036/run.sh`. It starts seed 0, checks the footprint, then starts
  seed 1.
- Evaluations: i20 and i40 against the heuristic (seed 29), then the i40 head-to-heads (seed 36).
- Smoke check (CPU torch, 1 update): `optimizer_exposures` = 2 × `retained` (282 = 2 × 141), so both passes ran.
- **Hidden-information check:** PASS by configuration (closed decklists), as in 029.

## 3. Compute Budget & Throughput
| Metric | epochs2@0 | epochs2@1 | epochs1 reference (032 `compressed@1`, u61) |
|---|---:|---:|---:|
| Updates | 40 | 40 | 61 |
| Training seconds | 3,133 | 3,180 | 3,220 (about 2,100 at u40) |
| Learning / collection per update (s) | 58.6 / 6.6 | 51.2 / 6.9 | 38.3 / 8.6 |
| Optimizer steps (cumulative) | 11,914 | 12,020 | 9,835 |
| Learner transitions | 380,537 | 383,813 | 438,285 at u40 |
| Games | 2,764 | 2,780 | 4,123 |
| Peak footprint | 2.0 GB at the first check | — | 1.0 GB |

- Wall time 1.0 h (06:26–07:26 UTC including evals). The two seeds trained side by side with nothing else running.
- CPU: training about 1.8 h, estimated as in 029. Evals 0.42 h (summed game seconds, 1,200 games).
- **Cost:** epochs 2 took about 1.5× the training time per update of epochs 1.
- **Guards:** the collection-KL and clipping guards rejected no steps and skipped none. The second pass ran in full.
  Final collection KL was 0.002–0.005, against 0.014 for epochs1.

## 4. Game-Play Evaluation Results
Raw checkpoints, sampled, 100 pairs each.

| Checkpoint | epochs2 seed 0 | epochs1 seed 0 (029) | epochs2 seed 1 | epochs1 seed 1 (032) |
|---|---|---|---|---|
| i20 vs heuristic | 0.120 ± 0.042 | 0.100 | 0.145 ± 0.047 | — |
| i40 vs heuristic | **0.145 ± 0.047** | 0.190 | **0.205 ± 0.052** | 0.200 |

Against the heuristic, seed 29 (the deals of 029–035). Pair points at i40: seed 0 72 / 27 / 1; seed 1 61 / 37 / 2.

**Head-to-head at i40, epochs2 vs epochs1, same run seed** (seed 36, 100 pairs each):

| Matchup | Score (epochs2's) | Pair points 0 / ½ / 1 |
|---|---|---|
| epochs2@0 i40 vs 029 i40 | **0.520 ± 0.059** | 16 / 64 / 20 |
| epochs2@1 i40 vs compressed@1 i40 | **0.540 ± 0.053** | 11 / 70 / 19 |
| Pooled (200 pairs) | about 0.530 ± 0.040 | |

## 5. Diagnostics & Mechanism Findings
- **Both predictions refuted:**
  - vs the heuristic at i40: 0.145 and 0.205, predicted ≥ 0.26. The mean is 0.175 vs epochs1's 0.195.
  - Head-to-head: 0.52 and 0.54, predicted ≥ 0.57. The pooled CI (about 0.49–0.57) covers 0.5.
- **Doubling optimizer work per update gives at most a small edge.** The head-to-heads lean positive at both seeds
  (+0.02, +0.04), but neither is significant and the heuristic score does not move. At equal training time, epochs1
  reaches about u60 in the time epochs2 reaches u40. epochs1 at u60 is no stronger than at u40, so the comparison
  at equal time is also null.
- **Read with 035:**
  - Fewer, larger updates hurt (035).
  - More passes on the same updates do not help (036).
  - So the binding quantity is not optimizer steps per transition. It is more likely policy refreshes (fresh
    on-policy data), or something that none of these knobs reach.
- **Entropy** fell faster: 0.32–0.34 at u40, against 0.51 for epochs1 at u61. The second pass sharpens the policy
  without making it stronger against the heuristic.

## 6. Verdict & Follow-Up
- **Verdict:** `discard`. Epochs 2 adds about 50% training time per update for a head-to-head edge within noise
  (pooled about 0.53 ± 0.04) and no gain against the heuristic.
- **Lane summary (029–036):** the w64l2 manabot recipe on this laptop plateaus at about 0.20 against the managym
  heuristic within about 40 updates. None of these moved it:
  - schedule (031/032), run seed (032), payment mode (033);
  - larger batches (035, which made it worse);
  - extra epochs (036).
  - On a common engine, the policy is weaker than gorge's tactical bot and greedy g011 (034).
- **Next** (needs more than this budget or the user's OK):
  - More streams, i.e. more fresh data per update at the same refresh rate. Memory permitting.
  - A larger model over several hours, per manabot's own scaling reports.
  - Or treat managym's native heuristic as a fixed anchor for the gym lane and stop investing here.
