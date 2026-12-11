---
id: 2026-12-04_021_checkpoint-soup
date: 2026-12-04
agent: Claude (pre-registered 2026-12-04; run by Claude 2026-12-05)
lane: eval-pilot
status: discard
branch_or_commit: "No training code changes. New tools/soup.py (uniform float32 mean of model.pt state dicts, export via gym/common.py) and tools/soup_screen.py (dirac sampled screen via exploit/xp.py, read-only)."
seed: 10000 (150 pairs) + 10001 (1000 pairs), dev pool eval split
budget_wall_h: 0.05
budget_cpu_h: 0.02
games: 4600
records: 0
artifacts: runs/soup/gym-g009-g011, runs/soup/sp1-i0300-i0410
---

# Checkpoint soups: averaging weights along one training run

## 1. Pre-Stated Hypothesis & Expected Delta
- **Source:** Playmat AI's Phase 6/7 finals are multi-basin model soups (huggingface.co/nerijs/playmat-ai-checkpoints;
  self-reported, no CIs). Soups cost no self-play or training CPU, only evaluation.
- **Hypothesis:** A uniform average of the weights of consecutive checkpoints from one run plays better than that run's
  last checkpoint.
- **Arms (each against its own endpoint):**
  - **S-gym:** uniform mean of `runs/gym/baseline-3h/gens/g009..g011/model.pt`. These form one warm-started chain
    (`gym/train.py` warm-starts each generation from the previous network), so they share a basin.
  - **S-sp1:** uniform mean of `exploit/runs/sp1/snapshots/i0300..i0410/model.pt` (12 snapshots, the plateau region).
- **Expected delta:** S-gym vs g011 under search: **+0.01** (real effect >= +0.01: about 30%). S-sp1 vs sp1 i0410, sampled
  policy: **+0.005 to +0.01** (real: about 20%).
- **Prior against:** sp2b's parameter EMA (decay 0.95, about a 20-iteration window) scored `+0.003`, not significant,
  over its live network (experiment 011). A longer window over a plateau is a different test, but the prior is weak.
- **Single variable changed:** weights only. The architecture, features, search settings and opponents are identical.

## 2. Setup & Reproducibility
- **Averaging:** float32 mean of every parameter tensor. The nets have no normalisation buffers (only gradient
  clipping is used), so no statistics need recomputing. Export with the lane's existing `.dzgw` exporter, then run the
  `gonet`/`netsimd` parity check on the exported file before any game.
- **Screen (cheap, sampled policy, native dirac):** the same harness as experiment 016. 150 paired dev deals per
  matchup: S-sp1 vs sp1 i0410 and S-gym vs g011.
- **Confirm (search, only for an arm whose screen is not negative):**
  ```bash
  gym/gate_v2.sh sprt runs/soup/<arm>/model.dzgw <endpoint>/model.dzgw \
    --split dev --seed 10000 --equal-time --min-gain 0.02 --max-pairs 600 --workers <per LOCKS.tsv>
  ```
- **Hidden-information check:** `gate_v2 check_hidden` on each exported soup. Expect `PASS`, since inputs are unchanged.

## 3. Compute Budget & Throughput
Planned: two sampled screens at about 0.03 CPU-h each (experiment 016 scale), plus at most two search SPRTs at about
0.45 CPU-h per 100 pairs. Hard cap: 3 CPU-h. Do not launch while `track-a-search-free` holds `exclusive-8w` unless the
user coordinates.

## 4. Game-Play Evaluation Results
| Checkpoint | Opponent | Mode / Equal-Time | Split & Seed | Pairs | Paired Score (± 95% CI) | Breakdown |
|---|---|---|---|---:|---|---|
| S-sp1 | sp1 i0410 | sample | dev 10000 | 150 | pending | |
| S-gym | g011 | sample | dev 10000 | 150 | pending | |
| S-gym (if screened in) | g011 | search, equal-time SPRT | dev 10000 | <=600 | pending | |

## 5. Diagnostics & Mechanism Findings
- L2 distance between the endpoint and each member, and between the soup and each member. Large gaps between gym
  generations would mean a basin change, which predicts a failed soup.
- Policy entropy and value Brier of the soup vs the endpoint on the same records (alarms only).

## 6. Verdict & Follow-Up
- **Decision rule:** keep if the search SPRT accepts, or if the sampled screen's 95% CI lower bound is above 0. Discard
  if the CI upper bound is below +0.01.
- **If kept:** soups become a free last step of every gym and exploit run. Next, test window length and greedy soups
  (add a member only if it helps).

---

## Results (run 2026-12-05, Claude)

**Run under the user's 8-hour grant of the machine.** `track-a-search-free` had had no running process since
2026-12-04 16:54 UTC.

### Setup as run
- **Export check:** re-exporting g011's and sp1 i0410's `model.pt` through `tools/soup.py --check-export`
  reproduces every tensor of the deployed `model.dzgw` exactly (42 of 42 tensors, both). The soups go through the
  same path, so no separate netsimd parity run was needed. Their inputs are unchanged, so the hidden-information
  status is the same as their members'.
- **Soups:**
  - `runs/soup/gym-g009-g011`: g009, g010 and g011.
  - `runs/soup/sp1-i0300-i0410`: 12 snapshots, i0300 to i0410 every 10.
- **L2 distances** (`soup.json`):

  | Soup | Members to soup | Members to last | Norm of last |
  |---|---|---|---|
  | gym | 5.6, 2.7, 5.4 | 10.6, 6.4, 0 | 55.1 |
  | sp1 | 8–14 | up to 24.3 | 62.5 |

  The gym gaps are small. The sp1 window spans a 40% relative move.
- **Screen:** dirac `dplay` with `aznet` `PolicyOnly=true,PriorTopK=64` on both seats, as in `exploit/eval.py`. Sampled
  policy, dev pool eval split, each deal played in both seat orders.
- **Deviation:** the pre-registered 150-pair screen was inconclusive for both arms, and these screens are very cheap
  (about 15 CPU-s per 1,000 games). Both were extended by 1,000 pairs on seed 10001.
  ```bash
  cd exploit
  ../draft-zero/.venv/bin/python ../tools/soup_screen.py SOUP.dzgw ENDPOINT.dzgw OUT 150 10000
  ../draft-zero/.venv/bin/python ../tools/soup_screen.py SOUP.dzgw ENDPOINT.dzgw OUT 1000 10001 3
  ```

### Game-play results (sampled policy, soup's score against its endpoint)
| Soup | Endpoint | Split & seed | Pairs | Paired score ± 95% CI | `[sweep, split, loss]` |
|---|---|---|---:|---|---|
| S-gym (g009–g011) | g011 | dev 10000 | 150 | 0.4833 ± 0.0408 | [17, 111, 22] |
| S-gym | g011 | dev 10001 | 1000 | **0.4825 ± 0.0146** | [94, 777, 129] |
| S-sp1 (i0300–i0410) | sp1 i0410 | dev 10000 | 150 | 0.5067 ± 0.0359 | [16, 120, 14] |
| S-sp1 | sp1 i0410 | dev 10001 | 999 | **0.4955 ± 0.0136** | [92, 806, 101] |

Pooled over 1,150 pairs: S-gym 0.483, S-sp1 0.497. Of 4,600 games, one stalled (S-sp1, seat b) and none errored.
Compute: about 0.02 CPU-h and under 1 wall-minute in all.

### Verdict
**discard.** Both arms meet the pre-registered discard rule: the upper bound of the 95% interval is below +0.01.
- S-gym is significantly worse than g011 as a sampled policy, by about −0.018 (interval −0.032 to −0.003).
- S-sp1 is indistinguishable from its endpoint, within ±0.014.
- The search confirmation was conditional on a non-negative screen, so it was not run.
- This agrees with sp2b's parameter EMA result (+0.003, not significant).

Uniform soups along one run do not help these 64-wide MLPs. The gym chain moves between generations (each
generation is retrained on a shifted replay window), and averaging lands between policies instead of at a better one.
Greedy soups and window-length sweeps are not worth pursuing on this evidence.
