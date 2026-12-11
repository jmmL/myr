---
id: 2026-12-07_059_a3-search-sims-scaling
date: 2026-12-07
agent: Claude
lane: search-az
status: diagnostic
branch_or_commit: "gorge-organic organic-local @ 80fc4f677f; top repo organic/check1s.py --self-opp-sims"
seed: 2034
budget_wall_h: 2.50
budget_cpu_h: 12.00
games: 200
records: 0
artifacts: organic/runs/055-wide/sims560v100_s2034.jsonl, organic/runs/055-wide/sims560v100.out
---

# Does a3's search get stronger with more simulations? (560 v 100)

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why:** a3 + search beats g011 0.592 at 100 v 100 sims (058) but is level at about 1 s per move, 560 v 5,000
  (054). g011's own 5,000 v 100 is worth about +0.09 (048). If the gains roughly add, a3's 100 → 560 is worth only
  about +0.02–0.03, which would mean a3's search is nearly saturated by 100 sims. Then making a3's search faster
  (search review item 3) buys little, and the bottleneck is the search's limits (at most 6 candidates, no land plays)
  or what training teaches the model.
- **Expected:** 0.54 (step A: a2's gain over its raw play rose only 0.578 → 0.600 → 0.620 from 8 to 32 to 100 sims).
- **Reading:** ≥ 0.55 with CI lower bound > 0.50 → more simulations still pay, so speed is a real lever; CI includes
  0.50 or score < 0.53 → little gain; the next lever is the search's limits or training.
- **Single variable:** simulations for one seat (560 vs 100). Same model (a3), same search settings (cpuct 0.5, one
  pick at a time, closed list), same deals as 054's 1 s check and 058's first 100 pairs.

## 2. Setup & Reproducibility
- **Command:**
  ```bash
  experiments/run_logged.sh 2026-12-07_059_a3-search-sims-scaling s560v100 -- nice -n 5 draft-zero/.venv/bin/python \
    organic/check1s.py organic/runs/055-wide --sims 560 --self-opp-sims 100 --pairs 100 --chunk 25 --hours 2.5 \
    --seed 2034 --threads 4 --tag sims560v100 > organic/runs/055-wide/sims560v100.out 2>&1
  ```
- **Bots:** a3 = `organic/runs/055-wide/final.pt`; learner seat at 560 sims, the other at 100. Held-out decks.
- **Stop:** 100 pairs or 2.5 wall-h (finished chunks kept).
- **Hidden-information check:** PASS by construction (closed list; redacted view).

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 0.72 | 12:20–13:04 UTC, 4 batches of 25 pairs, 566–691 s each |
| CPU time (h) | 1.55 | |
| Games | 200 | all ended naturally |
| Searches | 27,299 (both seats) | 0 fallbacks |

## 4. Game-Play Evaluation Results
| Bot | Opponent | Mode | Split & Seed | Pairs | Paired Score (± 95% CI) | Breakdown `[sweep, split, loss]` |
|---|---|---|---|---:|---|---|
| a3 + search, 560 sims | a3 + search, 100 sims | fixed sims | held-out decks, seed 2034 (054's 1 s deals) | 100 | **0.585 ± 0.040** | [18, 81, 1] |

By batch: 0.60, 0.54, 0.60, 0.60.

## 5. Diagnostics
- **a3's search is not saturated at 100 sims.** 5.6× the simulations is worth +0.085, about as much as g011 gets from
  50× (048: 5,000 v 100 about +0.09). The prediction (0.54) and the reasoning behind it (gains add up across
  058, 048 and 054) were wrong.
- **So the 1 s result doesn't come from a3 running out of search gains.** By addition, a3 + search at 560 vs g011 at
  5,000 should score about 0.59 + 0.085 − 0.09 ≈ 0.58, but it scored 0.510. The gains don't add up across
  opponents: g011's deep search seems worth more against a3 than against g011 itself, or deeper searches on both
  sides make the deal decide more (splits: 59% at 100 v 100 in 058, 72% at 560 v 5,000 in 054). Not separated here.
- Losing a pair both ways is very rare (1 in 100): the extra simulations convert some of the lower-sim side's split
  deals into wins without throwing any away.

## 6. Verdict & Follow-Up
- **Verdict: `diagnostic`.** CI lower bound 0.545 > 0.50 and score ≥ 0.55, so by the pre-registered reading more
  simulations still pay for a3. Making a3's search faster (search review item 3: batched leaf evaluation in the
  Python–Go bridge, then inference in Go) is a real lever: at 1 s, a3 runs 560 sims against g011's 5,000.
- **Open:** why the per-simulation lead (058) and the sims gain (059) don't add up to a lead at 1 s (054). A cheap
  check: a3 + search at 560 vs g011 at 560 (equal sims, deeper) on the same deals.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-07 12:20 UTC: arm s560v100 started (pid 36758): nice -n 5 draft-zero/.venv/bin/python organic/check1s.py organic/runs/055-wide --sims 560 --self-opp-sims 100 --pairs 100 --chunk 25 --hours 2.5 --seed 2034 --threads 4 --tag sims560v100
- 2026-12-07 13:03 UTC: arm s560v100 exited 0 after 0.71 wall-h
- 2026-12-07 13:03 UTC: last arm exited: INDEX status set to needs-writeup
