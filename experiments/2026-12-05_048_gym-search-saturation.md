---
id: 2026-12-05_048_gym-search-saturation
date: 2026-12-05
agent: Claude
lane: gym-az
status: diagnostic
branch_or_commit: "gym @ 6f9b9a7 + gym/sims_probe.py (gate_v2 unmodified); dplay sha256 89ab591e7229c44a"
seed: "gate dev 10000; pairs 0-599 (arm R2) and 0-399 (arm R3), the same deals as 045"
budget_wall_h: 8
budget_cpu_h: "<= 70 (cap)"
games: 2000
records: 0
artifacts: runs/gym/saturation-048
---

# Where does g011 stop gaining from more search?

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why:**
  - The user's deployment budget is about 1 s per move (AGENTS.md §2.5). That is about 5,000 sims for g011, or
    about 260 sims for the bigger L net (047's timing).
  - 045: 400 v 100 sims scored 0.548 ± 0.021 (300 pairs); 200 v 100 scored 0.508. 047: 5,000 v 100 scored
    0.550 ± 0.064 on 50 pairs, no higher than 400 v 100.
  - If g011 saturates well below 5,000 sims, most of the 1 s budget is spare for g011. A bigger or better net is
    then the lever at this budget, not deeper search. If g011 keeps gaining up to 5,000, deep search is the lever.
- **Design:** the same net (g011, `runs/gym/baseline-3h/gens/g011/model.dzgw`) in both seats, fixed sims, paired
  seat-swapped deals. Each rung quadruples (or roughly triples) the sims of the one below:

  | Rung | Comparison | Pairs | Source |
  |---|---|---|---|
  | R1 | 400 v 100 | 300 | 045 (already measured) |
  | **R2** | **1,600 v 400** | **600** | this run |
  | **R3** | **5,000 v 1,600** | **400** | this run |

  - Same dev deals as 045 (seed 10000, pairs from 0), so rungs can be compared deal by deal.
- **Predicted:** R2 = 0.52; R3 = 0.505.
- **Reading** (per rung):
  - CI lower bound > 0.50: that step still buys strength.
  - CI upper bound < 0.52: that step buys less than 0.02. Search is saturated at the lower sims for practical
    purposes.
  - Otherwise unresolved at this pair count; report the estimate.
  - **Saturation point:** the lower sims of the first rung that reads "saturated". If R2 already saturates, the
    useful search for g011 ends near 400 to 1,600 sims (about 0.07–0.3 s per move on a quiet M4).
- **Not a promotion test.** No checkpoint is trained or kept. Fixed sims, so timing doesn't affect the score.

## 2. Setup & Reproducibility
- **Command:** `gym/sims_probe.py`, which calls gate_v2's `run_paired_match` and `pentanomial_stats` unchanged.
  Arms run side by side through `experiments/run_logged.sh`.
  ```bash
  P=draft-zero/.venv/bin/python; G11=$PWD/runs/gym/baseline-3h/gens/g011/model.dzgw; O=$PWD/runs/gym/saturation-048
  $P gym/sims_probe.py --net-a $G11 --sims-a 1600 --sims-b 400  --pairs 600 --batch-pairs 100 --workers 5 --out $O/R2
  $P gym/sims_probe.py --net-a $G11 --sims-a 5000 --sims-b 1600 --pairs 400 --batch-pairs 50  --workers 5 --out $O/R3
  ```
- **Compute benchmark** (047, quiet M4, one game): g011 172 ms per decision at 1,000 sims, 934 ms at 5,000. With
  two arms of 5 workers sharing 10 cores, moves run about 1.5–2.5× slower than that.
  - Estimated R2: about 4 h for 600 pairs.
  - Estimated R3: about 5 h for 400 pairs.
- **Budget and stop rule (time, not results):** 8 wall-h cap for the whole experiment, evals included; at most about
  70 CPU-h. At the cap, each arm stops at its last finished batch, and only finished batches are scored.
  - No early stop on results: these are fixed-pair measurements, not SPRTs.
- **Smoke** (23:48 UTC, one pair each, 1 worker, both at once; `runs/gym/saturation-048/smoke/`):
  - R2: seat sims [1,600, 400]; 306 / 85 ms per decision.
  - R3: seat sims [5,000, 1,600]; 1,208 / 373 ms per decision.
  - Both play and score; the sims are as intended.
- **Hidden-information check:** g011 passes gate_v2's `check_hidden`. No new net.

## 3. Results
- Both rungs ran to their full pair counts inside the cap. g011 in both seats, fixed sims, dev split, seed 10000,
  pairs from 0. No stalls or errors.

| Rung | Sims | Pairs | Score ± 95% CI | [LL, LD, split, WD, WW] | Decisive pairs won | ms per decision in play (a / b) |
|---|---|---|---|---|---|---|
| R1 (045) | 400 v 100 | 300 | 0.548 ± 0.021 | [8, 0, 255, 0, 37] | 37 of 45 (82%) | 408 / 95 (loaded) |
| **R2** | **1,600 v 400** | **600** | **0.526 ± 0.017** | [37, 0, 495, 0, 68] | 68 of 105 (65%) | 726 / 167 |
| **R3** | **5,000 v 1,600** | **400** | **0.518 ± 0.020** | [27, 0, 332, 0, 41] | 41 of 68 (60%) | 1,559 / 464 |

- **Batch trajectory:** R2 0.545, 0.530, 0.535, 0.530, 0.525, 0.526. R3 0.490, 0.500, 0.497, 0.498, 0.506, 0.510,
  0.514, 0.518 (cumulative).
- **Do the steps shrink?** Paired on common deals: R1 minus R2 = +0.013 ± 0.034 (300 deals); R2 minus R3 =
  +0.013 ± 0.029 (400 deals). Consistent with shrinking returns, but neither difference is resolved.
- **Cost:** 2,000 games. R2 2.62 wall-h, R3 5.39 wall-h, run side by side from 23:51 to 05:15 UTC (5.4 wall-h).
  About 40 CPU-h (5 workers each).

## 4. Verdict
- **diagnostic.** No checkpoint was trained or kept.
- **Rule outcome per rung:**
  - R2 (1,600 v 400): CI lower bound 0.509 > 0.50, so this step **still buys strength**: about +2.6 points.
  - R3 (5,000 v 1,600): CI 0.497–0.538, **unresolved**. Best estimate +1.75 points.
  - No rung reads "saturated" (CI upper bound < 0.52). g011's search does not saturate below 1,600 sims, and
    probably not below 5,000.
- **Predictions:** R2 0.52, observed 0.526 (hit, slightly high). R3 0.505, observed 0.518 (inside the CI, high).
- **The curve:** each 4× step buys about half the previous one: +4.8, +2.6, then about +1.75 for the last ~3×. Adding
  the steps, g011 at 5,000 sims (about 1 s per move) is roughly +9 points over g011 at 100 sims. 047's 50-pair arm A
  (0.55 ± 0.064) is consistent with that.
- **What it means at the user's 1 s budget:**
  - **Free gain now:** g011 searching the whole 1 s is about 9 points stronger than at 100 sims, with no training.
  - **Capacity:** L at 1 s gets 260 sims. Its +2–3 point capacity gain (044/046) is smaller than the roughly 5–6
    points g011 gains from 260 to 5,000 sims, so L should lose by about 3 points at 1 s. 047's arm B (0.49 ± 0.06)
    is consistent. A bigger net only pays at this budget if its cost per evaluation comes down a lot.
  - **Training:** stronger search makes stronger play, and so sharper self-play targets. Self-play at 400–1,600 sims
    is the next training experiment. It costs 4–16× the CPU per game, so it needs the 8 h budget or more cores.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-05 23:51 UTC: arm R3 started (pid 73858): nice -n 10 draft-zero/.venv/bin/python gym/sims_probe.py --net-a runs/gym/baseline-3h/gens/g011/model.dzgw --sims-a 5000 --sims-b 1600 --pairs 400 --batch-pairs 50 --workers 5 --out runs/gym/saturation-048/R3
- 2026-12-05 23:51 UTC: arm R2 started (pid 73857): nice -n 10 draft-zero/.venv/bin/python gym/sims_probe.py --net-a runs/gym/baseline-3h/gens/g011/model.dzgw --sims-a 1600 --sims-b 400 --pairs 600 --batch-pairs 100 --workers 5 --out runs/gym/saturation-048/R2
- 2026-12-06 02:29 UTC: arm R2 exited 0 after 2.62 wall-h
- 2026-12-06 05:15 UTC: arm R3 exited 0 after 5.39 wall-h
- 2026-12-06 05:15 UTC: last arm exited: INDEX status set to needs-writeup
