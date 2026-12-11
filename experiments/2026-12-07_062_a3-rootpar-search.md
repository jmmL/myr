---
id: 2026-12-07_062_a3-rootpar-search
date: 2026-12-07
agent: Claude
lane: search-az
status: discard
branch_or_commit: "gorge-organic rootpar @ 154ce1abc5 (on organic-local fb91edf755), organic/liborganic-rootpar.dylib; top repo f7d0436"
seed: 2034
budget_wall_h: 3.00
budget_cpu_h: 14.00
games: 400
records: 0
artifacts: organic/runs/055-wide/rp8_*
---

# Root-parallel trees for a3's tree search: does the speed buy strength at equal time?

## 1. Pre-Stated Hypothesis & Expected Delta
- **Background (user, 2026-12-07):** at 1 s per move a3 + search gets 560 sims against g011's 5,000 (054: level,
  0.510), because every model ask is a Go-Python round trip (about 2.5 uncached asks per simulation, measured) and a
  single game pays the full per-call cost. 059: a3 gains +0.085 from 560 v 100 sims, so more sims pay.
- **Change:** `root_par` = 8 (gorge-organic `rootpar` 6d4b1df377 + 154ce1abc5): 8 independent trees per decision,
  Sims / 8 each, on their own goroutines, one Python call answering all 8 trees' asks; move = most-visited over all
  trees among the trees' own choices. One game, under load: 1 tree 582 sims/s, 4 trees 1,519, 8 trees 2,038.
- **Arms (same 100 held-out pairs, seed 2034, closed list both sides):**
  - **C (the change itself):** a3 8 trees at N sims vs a3 1 tree at 560, where N is the sims 8 trees run in the
    time 1 tree takes for 560 (quiet-machine timing, one game at a time). Predicted **0.56** (more sims +, shallower
    trees −).
  - **B (deployment):** a3 8 trees at N vs g011 at 5,000. Predicted **0.55** (054's 0.510 plus part of C's gain).
- **Reading:** C's CI lower bound > 0.50 → root parallelism pays at equal time; make it a3's default search setting.
  B: lower bound > 0.50 → a3 + search is the stronger bot at 1 s (candidate for the crowned bot, confirm with 300
  pairs); else inconclusive.
- **Single variable (C):** the search's tree layout and its sims at equal time.

## 2. Setup & Reproducibility
- Timing: `ORGANIC_LIB=organic/liborganic-rootpar.dylib organic/time_search.py organic/runs/055-wide --sims 560
  --root-par 0 8 --pairs 2` on a quiet machine; N = 560 × (8-tree sims/s ÷ 1-tree sims/s).
- C: `check1s.py ... --sims N --root-par 8 --self-opp-sims 560 --tag rp8_vs_a3` ; B: `check1s.py ... --sims N
  --root-par 8 --g011-sims 5000 --tag rp8_vs_g011`; both `--pairs 100 --chunk 25 --seed 2034`, via run_logged,
  ORGANIC_LIB set.
- Hidden information: PASS (TestRootPar checks every encoded position of every tree under -race: 107k positions).

## 3. Timing (quiet machine, 13:58–14:08 UTC, one game at a time, 2 pairs; `time_rootpar_quiet*.jsonl`)
| a3 search | Sims per move | Sims per second | ms per searched decision |
|---|---:|---:|---:|
| 1 tree | 560 | 861 | 650 |
| 8 trees | 560 | 2,913 (3.4×) | 192 |
| 8 trees | 1,900 | 2,714 | 700 |

Equal time to 1 tree at 560: **8 trees at 1,750 sims** (~650 ms; g011 at 5,000 took 704 ms in 054's timing).
Library pinned for the runs: `organic/runs/055-wide/liborganic-062.dylib` (sha1 5e45f9a945d0…, rootpar 154ce1abc5).
Arms C and B launched 14:09 UTC side by side (non-timed: sims fixed), beside 060's stages.

## 4. Results
| Arm | Bot | Opponent | Pairs | Paired score (± 95% CI) | `[sweep, split, loss]` |
|---|---|---|---:|---|---|
| C | a3, 8 trees @1,750 | a3, 1 tree @560 (equal time) | 25 | **0.440 ± 0.065** | [0, 22, 3] |
| B | a3, 8 trees @1,750 | g011 @5,000 (~1 s/move each) | 75 | **0.473 ± 0.061** | [9, 53, 13] |

- B by batch: 0.48, 0.44, 0.50. Same deals with a3 1 tree @560 (054, first 80 pairs): 0.494; all 100: 0.510.
- All games ended naturally (C 50, B 150); a3 fallbacks 0; g011 fallbacks 2.
- Compute: C 2.38 wall-h, 3.27 CPU-h; B 3.07 wall-h, 11.24 CPU-h (14:08–17:12 UTC, beside 060's stage 1).
- **Stopped short of 100 pairs.** In a 50-game match the 8 trees don't save time: model asks were already shared
  across games, so the arms simply ran about 3× the simulations (C's first batch took 2.4 h). C was stopped by hand
  at 16:31 after one batch (run log: exit 143), because a second batch would have run to about 19:00 and 060 was
  waiting for a quiet machine. B stopped at its 3 h cap after 3 batches.

## 5. Verdict & Follow-Up
- **Verdict: `discard` for root_par 8 as a3's play setting** (underpowered, but nothing points to a gain).
  Predicted C 0.56 and B 0.55; observed 0.440 and 0.473. At equal time, 8 shallow trees (about 220 sims each)
  lose more than the 3.4× extra simulations gain. 1 tree @560 stays a3's ~1 s setting (and 060 stage 2's opponent).
- **Kept:** the `root_par` code (gorge-organic, merged into organic-local by 060's session; off by default, unchanged
  results when off) and the record-row fix found while testing it (`rowFor`: record rows count as waiting).
- **What it says about speed:** grouping asks across trees of one decision doesn't help if the trees get weaker. A
  speed-up that keeps one deep tree is still the open lever: grouping asks within one tree (dirac/search pausing a
  descent at any model ask) or a3's model running inside Go.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-07 14:08 UTC: arm C started (pid 43343): nice -n 5 draft-zero/.venv/bin/python organic/check1s.py organic/runs/055-wide --sims 1750 --root-par 8 --self-opp-sims 560 --pairs 100 --chunk 25 --hours 3 --seed 2034 --threads 4 --tag rp8_vs_a3
- 2026-12-07 14:08 UTC: arm B started (pid 43344): nice -n 5 draft-zero/.venv/bin/python organic/check1s.py organic/runs/055-wide --sims 1750 --root-par 8 --g011-sims 5000 --pairs 100 --chunk 25 --hours 3 --seed 2034 --threads 4 --tag rp8_vs_g011
- 2026-12-07 16:31 UTC: arm C exited 143 after 2.37 wall-h
- 2026-12-07 17:12 UTC: arm B exited 0 after 3.06 wall-h
- 2026-12-07 17:12 UTC: last arm exited: INDEX status set to needs-writeup
