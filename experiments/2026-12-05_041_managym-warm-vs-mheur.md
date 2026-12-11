---
id: 2026-12-05_041_managym-warm-vs-mheur
date: 2026-12-05
agent: Claude
lane: managym-pg
status: discard
branch_or_commit: "manabot/ @ 9b7f9d32 (unmodified); managym-pilot/fdn_w64l2.py new field `pretrained` (SelfPlay.pretrained); jobs `warmvsm`, `warmsp` in fdn_w64l2_seeds.py; mheur_opponent.py as in 040"
seed: "run seed 0 (deck_seed 0); eval_fdn seed 29 (vs heuristic = mheur), 41 (head-to-head)"
budget_wall_h: 1.5
budget_cpu_h: "~2.5 expected"
games: 12436 training + 700 eval_fdn
records: 0
artifacts: ~/.etude/track/fdn-w64l2-warm041-vsm/warmvsm@0; ~/.etude/track/fdn-w64l2-warm041-sp/warmsp@0; runs/managym-spellbench/eval-041
---

# Warm-started capacity test: self-play i60 → train against managym's heuristic

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why:** 040 asked whether w64l2 can beat mheur when mheur is its only opponent. From scratch, it could not even
  start learning:
  - From update 5, the learner lost about 99% of its games. Value target mean fell from −0.94 to −0.99.
  - With almost no wins the advantages vanished: the mean fell to 0.006, and only 1.3% of rows were retained
    (25% in self-play).
  - Its checkpoints score 0.00–0.015 against the heuristic.
  - So 040 measured a sparse-reward start, not capacity.
- **Fix:** start from 033's `autopay@0` i60, which already wins 22.5% against the heuristic, so the reward has
  signal from update 0.
- **Arms:** both arms start from the same i60 weights (verified bit-identical in the smoke run). Each uses a fresh
  rate schedule (BASE: 120-step compressed curve) and stops at u60.
  - `warmvsm`: one learning seat against `managym.Heuristic`.
  - `warmsp`: self-play (both seats), the matched control. It separates "more training" from "training against
    mheur".
- **Matched by updates (≈ equal games and similar CPU), not learner rows.**
  - Smoke arithmetic: warmvsm collects about 5.8k learner rows per update (one seat). Self-play collects about
    10k (both seats; 033's rows).
  - So warmsp sees about 1.8× the learner transitions. The comparison is at equal games, which is the cost that
    matters for deployment.
- **Primary metric:** eval_fdn vs heuristic, seed 29, 100 pairs: the same deals as 033 and 040.
  - Compare warmvsm i60 with warmsp i60, paired by deal.
  - Secondary: the window mean over i40–i60 checkpoints (i40, i60), and warmvsm i60 vs warmsp i60 head-to-head
    (seed 41).
- **Predicted:**
  - warmvsm i60 = 0.33 and warmsp i60 = 0.24 vs the heuristic, D = +0.09.
  - INDEX gives the same numbers.
- **Rule:**

  | Outcome (warmvsm i60 vs heuristic) | Reading |
  |---|---|
  | ≥ 0.40 | Capacity suffices for well above the self-play plateau; self-play dynamics bind → league / mixed-opponent training (§5.6) |
  | ≤ 0.28 and D's upper bound < +0.10 | Little headroom even with mheur as the only opponent → capacity or representation bound; change the model before tuning more |
  | Otherwise | `inconclusive`; report the curve |

- **Deployment mode:** raw sampled policy (all manabot evals). This lane deploys no search.
- **Note (11:25 UTC, before any result):** the user made `gym/` the only training lane, so this is managym's last
  training experiment.
  - The rule's "league" branch would become a gym rung (R7) or need the user's OK.
  - Its "capacity-bound" branch informs gym rung R4 (trunk width).

## 2. Setup & Reproducibility
```bash
cd manabot
../experiments/run_logged.sh 2026-12-05_041_managym-warm-vs-mheur warmvsm -- nice -n 10 uv run etude train \
  ../managym-pilot/fdn_w64l2_seeds.py --job warmvsm --seed 0 --experiment fdn-w64l2-warm041-vsm --until updates=60
../experiments/run_logged.sh 2026-12-05_041_managym-warm-vs-mheur warmsp -- nice -n 10 uv run etude train \
  ../managym-pilot/fdn_w64l2_seeds.py --job warmsp --seed 0 --experiment fdn-w64l2-warm041-sp --until updates=60
```
- **Pre-launch smoke** (`smoke-041-warmvsm`, 2 updates, full config):
  - Step-0 weights equal autopay@0 i60: max |Δ| = 0, against 0.28 for autopay i0.
  - Learning rate 1e-4.
  - Retention 25% (040: 25% → 1.3% by u40).
  - Value target −0.15 → −0.27.
  - 5.8k rows per update.
  - mheur answered 24,562 decisions over 281 games.
- **Memory:** 1.0–1.3 GB per run at this size (029–033). The two arms run side by side once 040's evals exit.
- **Source note:** `fdn_w64l2.py` and `mheur_opponent.py` gained a `mheur_share` option (league-lite mix) at
  about 11:00 UTC, while the arms were running.
  - The running processes had already imported the earlier files.
  - The default (1.0) leaves the code path identical to what they run.
- **Hidden-information check:** as 040. Closed decklists for the learner; mheur reads only the chooser's view.

## 3. Compute Budget & Throughput
- **Training:** both arms side by side at nice 10, 10:54–12:05 UTC, while 039's DraftZero JVMs and 040's ladder arm
  also ran (load about 20 on 10 cores).
  - warmvsm: 1.05 wall-h, 7,906 games (one learning seat; mheur opponents are cheap).
  - warmsp: 1.18 wall-h, 4,530 games (both seats learn).
  - About 2.5 CPU-h (2 threads plus MLX each).
- **Evals:** six eval_fdn runs (116–218 s wall each) and the head-to-head (165 s). About 0.25 CPU-h.
- **Total:** 1.33 wall-h (10:54–12:14 UTC), about 2.8 CPU-h, inside the 1.5 h budget.

## 4. Game-Play Evaluation Results
**Primary: eval_fdn vs the heuristic (= mheur), seed 29, 100 pairs.**
- These are the same deals as 033's start checkpoint (0.225 ± 0.056) and 040.
- D is paired by pair.

| Checkpoint | warmvsm | warmsp (matched control) | D vsm − sp (paired) |
|---|---|---|---|
| i20 | 0.190 ± 0.050 | 0.205 ± 0.052 | −0.015 ± 0.060 |
| i40 | 0.195 ± 0.052 | 0.230 ± 0.053 | −0.035 ± 0.056 |
| i60 | **0.230 ± 0.055** | **0.225 ± 0.060** | **+0.005 ± 0.070** |
| window i40–i60 | 0.212 ± 0.044 | 0.228 ± 0.049 | −0.015 ± 0.048 |

- **Against the shared start** (ap0 i60 = 0.225, paired): warmvsm i60 +0.005 ± 0.062, warmsp i60 +0.000 ± 0.054.
  Sixty more updates moved neither arm.
- **Head-to-head** (seed 41, 100 pairs): warmvsm i60 vs warmsp i60 = 0.385 ± 0.052, pair points [5 / 67 / 28].
  - By seat: 0.35 on the play, 0.42 on the draw.
  - The mheur-trained net loses to the self-play net on common deals.

## 5. Diagnostics & Mechanism Findings *(training metrics: diagnostic only)*
- **The warm start fixed 040's starvation.** Retention stayed at 0.25 for all 60 updates, and |advantage| stayed at
  0.04–0.11 (040: 0.006).
- **But the training value target never rose.**
  - warmvsm: −0.15 at u0, −0.66 at u5, −0.57 at u20, −0.39 at u30, −0.61 at u40, −0.70 at u59. That is roughly 15–30%
    wins against mheur throughout, with no trend.
  - warmsp: around 0 to +0.16, as expected for self-play.
- **Reading:**
  - With a live learning signal and mheur as the only opponent, the w64l2 net does not improve against mheur.
  - The self-play arm doesn't either.
  - Specialising on mheur also cost general strength (head-to-head 0.385).
  - So the ~0.22 plateau of 029–041 is not a self-play-dynamics artefact. At this model size, data scale (about 6k
    learner rows per update) and recipe, it is a ceiling.
- **Caveats:**
  - One seed (σ_seed 0.004–0.015 for this recipe, well below the CI).
  - 60 updates with a restarted 120-step schedule.
  - "Capacity" here cannot be separated from representation or data scale per update. manabot's reference recipe
    uses about 8× more transitions per update.

## 6. Verdict & Follow-Up
- **Verdict: `discard`** for warm vs-mheur training. It matches the rule's capacity/representation branch:
  i60 0.230 ≤ 0.28, and D's upper bound +0.075 < +0.10.
- **Prediction:** warm-vsm 0.33, sp-cont 0.24, D +0.09. Observed 0.230 / 0.225 / +0.005. The miss was
  optimistic, again.
- **Lane consequence:**
  - This was managym's last training experiment (lane policy, 2026-12-05).
  - The finding carries over as a prior for gym rung **R4** (trunk capacity): a small trunk at a fixed budget can
    sit at a ceiling that no opponent or schedule change moves.
  - Test width and depth early, not last.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-05 10:54 UTC: arm warmvsm started (pid 59972): nice -n 10 uv run etude train ../managym-pilot/fdn_w64l2_seeds.py --job warmvsm --seed 0 --experiment fdn-w64l2-warm041-vsm --until updates=60
- 2026-12-05 10:54 UTC: arm warmsp started (pid 59988): nice -n 10 uv run etude train ../managym-pilot/fdn_w64l2_seeds.py --job warmsp --seed 0 --experiment fdn-w64l2-warm041-sp --until updates=60
- 2026-12-05 11:57 UTC: arm warmvsm exited 0 after 1.05 wall-h
- 2026-12-05 12:05 UTC: arm warmsp exited 0 after 1.18 wall-h
- 2026-12-05 12:05 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 12:05 UTC: arm vsm-i60 started (pid 65407): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-041/vsm-i60-v-heuristic --checkpoint ~/.etude/track/fdn-w64l2-warm041-vsm/warmvsm@0/out/policies/00000060-raw.safetensors --opponent heuristic --pairs 100 --workers 2
- 2026-12-05 12:05 UTC: arm vsm-i40 started (pid 65405): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-041/vsm-i40-v-heuristic --checkpoint ~/.etude/track/fdn-w64l2-warm041-vsm/warmvsm@0/out/policies/00000040-raw.safetensors --opponent heuristic --pairs 100 --workers 2
- 2026-12-05 12:05 UTC: arm vsm-i20 started (pid 65404): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-041/vsm-i20-v-heuristic --checkpoint ~/.etude/track/fdn-w64l2-warm041-vsm/warmvsm@0/out/policies/00000020-raw.safetensors --opponent heuristic --pairs 100 --workers 2
- 2026-12-05 12:09 UTC: arm vsm-i20 exited 0 after 0.05 wall-h
- 2026-12-05 12:09 UTC: arm vsm-i40 exited 0 after 0.05 wall-h
- 2026-12-05 12:09 UTC: arm vsm-i60 exited 0 after 0.06 wall-h
- 2026-12-05 12:09 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 12:09 UTC: arm sp-i40 started (pid 65605): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-041/sp-i40-v-heuristic --checkpoint ~/.etude/track/fdn-w64l2-warm041-sp/warmsp@0/out/policies/00000040-raw.safetensors --opponent heuristic --pairs 100 --workers 2
- 2026-12-05 12:09 UTC: arm sp-i20 started (pid 65604): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-041/sp-i20-v-heuristic --checkpoint ~/.etude/track/fdn-w64l2-warm041-sp/warmsp@0/out/policies/00000020-raw.safetensors --opponent heuristic --pairs 100 --workers 2
- 2026-12-05 12:09 UTC: arm sp-i60 started (pid 65607): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-041/sp-i60-v-heuristic --checkpoint ~/.etude/track/fdn-w64l2-warm041-sp/warmsp@0/out/policies/00000060-raw.safetensors --opponent heuristic --pairs 100 --workers 2
- 2026-12-05 12:11 UTC: arm sp-i60 exited 0 after 0.03 wall-h
- 2026-12-05 12:11 UTC: arm sp-i40 exited 0 after 0.03 wall-h
- 2026-12-05 12:11 UTC: arm sp-i20 exited 0 after 0.03 wall-h
- 2026-12-05 12:11 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 12:11 UTC: arm h2h started (pid 65732): nice -n 10 uv run python ../managym-pilot/eval_fdn.py --out ../runs/managym-spellbench/eval-041/vsm-i60-v-sp-i60 --checkpoint ~/.etude/track/fdn-w64l2-warm041-vsm/warmvsm@0/out/policies/00000060-raw.safetensors --opponent ~/.etude/track/fdn-w64l2-warm041-sp/warmsp@0/out/policies/00000060-raw.safetensors --pairs 100 --seed 41 --workers 2
- 2026-12-05 12:14 UTC: arm h2h exited 0 after 0.04 wall-h
- 2026-12-05 12:14 UTC: last arm exited: INDEX status set to needs-writeup
