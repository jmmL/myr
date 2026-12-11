---
id: 2026-12-08_070_a3-playout-fill-budget
date: 2026-12-08
agent: Claude
lane: search-az
status: aborted
budget_used: "~4.7 wall-h, ~34.5 CPU-h (stopped by the user at 15:08 UTC)"
branch_or_commit: "gorge-organic organic-local 052f251244 (organic/liborganic.dylib, built 2026-12-08 10:00); top repo main (organic/playout_eval.py, organic/time_070.sh)"
seed: 2034
budget_wall_h: 8
budget_cpu_h: 60
games: 108
records: 0
artifacts: organic/runs/070-fill-budget/
---

# a3-playout-fill-budget

Picked up 2026-12-08 as the top follow-up of 065. The planned 063 (prior temperature) and 066 (halving) tune the
same search at a fixed play-out count; this one asks first how much the count itself is worth at the budget the user
set, and it needs no new code.

**Stack rule (user, 2026-12-07):** a-line code only (`organic/`, `gorge-organic/organic/`, 060's play-out search).
No dirac/search tree or gym/ code. Open point carried from 060: play-outs still deal hidden cards with dirac/search's
world dealer (`DealWorld`, closed list of 28,366 FDN decks).

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** The crowned bot (a3 + play-out search, 144 play-outs per candidate move) spends only about 0.35 s
  of the 1 s budget per searched move on a quiet machine (065). Giving it the whole budget (N ≈ 400 per candidate,
  sized by quiet one-game timing in step 1) makes it stronger.
- **Why it might work:** each candidate's score is an average of 144 play-out results. With results near 0/1 its
  noise is about 0.04 at 144 (somewhat less, since every candidate shares the same dealt worlds), twice the anchor
  τ = 0.02 that converts score gaps into choices. At ~400 the noise drops by ~1.7x, so fewer moves are overruled on
  noise and more on real differences. Tree search gained +0.085 from 100 → 560 sims (059); play-out search at 144
  already has far more information per move, so the gain should be smaller.
- **Expected delta:** A: 0.54 (0.51-0.57).
- **Deployment mode:** this *is* the deployment mode (a3 + play-out search, ~1 s per move).
- **Primary metric (A):** a3 + play-out N vs a3 + play-out 144 (the crowned bot as crowned), both seats answering the
  model in Go, held-out decks, seed 2034, **fresh pairs 300-499** (060 stages 2-3 used pairs 0-299), 200 seat-swapped
  pairs.
- **Secondary (diagnostic):** quiet one-game ms per searched decision at N (Go on 8 goroutines; Go on 5, the arena's
  setting); share of a3's top choices overruled by decision kind; mean best-minus-worst candidate score.
- **Decision rule:**
  - Step 1 timing: pick the largest round N whose quiet one-game mean is ≤ 1.0 s per searched decision on Go with 5
    goroutines (the arena's setting). If N < 250, stop: the step from 144 is too small to be worth 40+ CPU-h.
  - A stops at 100 pairs if its score is below 0.47.
  - A's 95% lower bound > 0.50 → N becomes the crowned bot's setting (update CROWNED_BOT.md and `play/play-aline.sh`,
    check it plays in the arena). If budget remains and the result is close, extend to 300 pairs before deciding.
  - A ≤ 0.50 → 144 stays; filling the budget with more play-outs buys nothing, so spend the time elsewhere (wider
    or deeper play-outs, 063/066).
  - A check against g011 at 5,000 is not needed for crowning (the incumbent is a3-po 144, already above g011); it
    can be a later registration if wanted.
- **Organic rule:** no hand-written move rules enter the bot (memory `organic-learning`).

## 2. Setup & Reproducibility
- **Code:** no new code. gorge-organic `organic-local` 052f251244 (`Config.OppPlayout` from 065 gives the second seat
  its own play-out count; Go forward pass from 069). Library `organic/liborganic.dylib`.
- **Model:** a3 (`organic/runs/055-wide/final.pt`), Go export `organic/runs/069-speed/a3.orgw` (parity 1.5e-5, 069).
- **Settings, both seats:** 128 rows, τ 0.02, turns 2, depth 40, cap 16 (060 stage 2). Only the play-out count differs.
- **Timing command (step 1):** `organic/time_070.sh T PLAYOUT PAIRS` (a3 + play-out vs a3 raw, one game at a time, the
  first pairs of seed 2034's held-out deals, the same pairs 065 timed).
- **Eval command (A)**, launched 2026-12-08 10:51 UTC, two processes over disjoint pair ranges (S = 300, 400):
  `experiments/run_logged.sh 2026-12-08_070_a3-playout-fill-budget A_p$S -- nice -n 5 draft-zero/.venv/bin/python
  organic/playout_eval.py --playout 340 --rows 128 --tau 0.02 --vs playout --opp-playout 144 --go
  organic/runs/069-speed/a3.orgw --go-threads 1 --threads 1 --start-pair $S --end-pair $((S+100)) --pairs 500 --chunk
  25 --seed 2034 --hours 6.5 --out organic/runs/070-fill-budget --tag A_po340_v144_p$S`. Watcher
  `organic/runs/070-fill-budget/watch.py` (kills a process whose CPU time stalls for 15 min).
- **Hidden-information check:** passed. `go test ./organic/ -run TestPlayout` on 052f251244: `TestPlayout`,
  `TestPlayoutClairvoyant`, `TestPlayoutNoHeuristic`, `TestPlayoutVsRootPar`, `TestPlayoutBothSeats` all pass.

### Step 1: quiet one-game timing (2026-12-08 10:28-10:49 UTC, load 1-4, nothing else heavy)
a3 + play-out search vs a3 raw, one game at a time, seed 2034 pairs 0-1 (`organic/time_070.sh`, logs
`organic/runs/070-fill-budget/time_*_timing.jsonl`).

| Setting | Pair 0 (271 searched decisions) | Pair 1 (148) |
|---|---:|---:|
| 144 per candidate, Go 8 goroutines | 306 ms | — |
| 400 per candidate, Go 8 goroutines | 882 ms | 770 ms |
| 400 per candidate, Go 5 goroutines (the arena's setting) | 1,155 ms | — |

- 144 on Go 8 reproduces 065 (306 vs 321 ms), so conditions match.
- Rule: largest round N with Go 5 ≤ 1.0 s. Time scales with N (144 → 400 is 2.78x play-outs, 2.88x time on Go 8), so
  **N = 340** (≈ 0.98 s on Go 5; ≈ 0.75 s on Go 8). Above the 250 floor, so arm A runs at 340 vs 144 (2.4x).
- Same moves mostly: on pair 0 the overrule shares of a3's top choice at 400 and 144 were the same except land plays
  (5% vs 0%). Most decisions will be identical between the two bots, so many pairs will split and a real gain needs
  the full 200 pairs to show.

## 3. Compute Budget & Throughput
| | Used | Budget |
|---|---|---|
| Wall time | ~4.7 h (timing 10:28-10:49, arm A 10:51-15:08 UTC) | 8 h |
| CPU time | ~34.5 CPU-h (arm A 33.4 at the stop, in-process; timing ~1) | 60 |
| Games | 100 scored (2 batches of 25 pairs) + 8 timing games; the second batch of each process (~100 more games, nearly finished) was lost at the stop | 400 |
| Decisions | 13,455 play-out-searched decisions in the scored batches (both seats), 10.1M play-outs | |
| Errors | 0 draws, truncations or fallbacks; moves unmatched in a dealt world 0.04% / 0.01% of play-outs | |

- **Cost was above the estimate:** 8.3 and 7.8 CPU-h per batch of 25 pairs (estimate ~5.6), 1.9 and 2.3 wall-h per
  batch with the two processes side by side. 200 pairs would have cost ~65 CPU-h; the 6.5 h cap on starting a batch
  would have ended it at ~175 pairs (~58 CPU-h). The second batch ran ~10-15% slower than the first (another
  session's 072 started beside it).

## 4. Game-Play Evaluation Results

| Checkpoint | Opponent | Mode | Split & Seed | Pairs | Paired Score (± 95% CI) | Breakdown [sweep, split, loss] |
|---|---|---|---|---:|---|---|
| a3 + play-out search, 340 per candidate | a3 + play-out search, 144 (the crowned bot) | fixed play-outs (340 ≈ 1 s per move on the arena's 5 goroutines; 144 ≈ 0.35 s) | held-out, 2034, pairs 300-324 | 25 | 0.54 ± 0.054 | [2, 23, 0] |
| same | same | same | held-out, 2034, pairs 400-424 | 25 | 0.48 ± 0.039 | [0, 24, 1] |
| **pooled (stopped here)** | | | | **50** | **0.51 ± 0.034** | **[2, 47, 1]** |

Prediction 0.54. Interim only: the early stop (< 0.47 at 100 pairs) never came up, and the run was stopped by the
user at 50 pairs, so no decision rule applies. 144 stays the crowned bot's setting.

## 5. Diagnostics & Mechanism Findings
- **Nearly every pair split (47 of 50).** Giving the crowned bot ~2.4x the play-outs almost never changes who wins a
  deal: both bots usually make the same moves, and where they differ it rarely decides the game. At this split rate
  175 pairs would have given about ±0.02, so a gain below ~+0.02 could not have been shown in budget.
- **Overrule shares (both seats pooled; the counters don't separate them):** a3's top choice overruled on land plays
  7.6% / 10.8%, combat 9.2% / 8.0%, casts 3.2% / 3.1%, other 14.1% / 10.4% (batch 300 / 400): the same range as 060's
  144-only bot (8.8-11.0%, 7.6-9.1%, 2.6-2.7%, 10.1-12.1%). Mean best-minus-worst candidate score 0.06-0.07 (060: 0.078).
  More play-outs do not visibly change how often the search overrules a3.
- **Timing (step 1):** the crowned bot's time per move scales with the play-out count (144 → 400: 2.88x time for
  2.78x play-outs on Go 8 goroutines). On 5 goroutines 340 is ≈ 0.98 s; on 8 goroutines 400 fits in ≈ 0.88 s.

## 6. Verdict & Follow-Up
- **Verdict: `aborted`** (stopped by the user at 50 of ~175 pairs; interim 0.51 ± 0.034, prediction 0.54).
  The crowned bot stays at 144 play-outs per candidate; no change to CROWNED_BOT.md or the arena.
- **What it suggests (not a conclusion):** more of the same play-outs buys little: at most a few points, and the
  first 50 pairs show none. The spare ~0.65 s per move is probably better spent on something that changes *which*
  moves the search sees or how far it looks: play-outs that go further than 2 turns, sequential halving so the top
  candidates get the play-outs (066), a softer prior (063), or a stronger model for both sides of the play-outs
  (067/068).
- **Restart:** the commands in §2 resume cleanly on pairs 325-399 and 425-499 (`--start-pair 325`/`425`), adding to
  the 50 scored pairs here.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-08 10:51 UTC: arm A_p300 started (pid 24298): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 340 --rows 128 --tau 0.02 --vs playout --opp-playout 144 --go organic/runs/069-speed/a3.orgw --go-threads 1 --threads 1 --start-pair 300 --end-pair 400 --pairs 500 --chunk 25 --seed 2034 --hours 6.5 --out organic/runs/070-fill-budget --tag A_po340_v144_p300
- 2026-12-08 10:51 UTC: arm A_p400 started (pid 24299): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 340 --rows 128 --tau 0.02 --vs playout --opp-playout 144 --go organic/runs/069-speed/a3.orgw --go-threads 1 --threads 1 --start-pair 400 --end-pair 500 --pairs 500 --chunk 25 --seed 2034 --hours 6.5 --out organic/runs/070-fill-budget --tag A_po340_v144_p400
- 2026-12-08 15:22 UTC: arms A_p300 and A_p400 stopped at 15:08 UTC by the user's decision (abandon for now); pkill also ended their run_logged.sh wrappers, so no exit lines above; arm markers removed by hand
