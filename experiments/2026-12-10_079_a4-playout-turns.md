---
id: 2026-12-10_079_a4-playout-turns
date: 2026-12-10
agent: Claude
lane: policy-pg
status: planned
branch_or_commit: "gorge-organic organic-local fb939cab2d -> organic/liborganic-078.dylib (no search change: turns and depth are existing settings)"
seed: 2041
budget_wall_h: 12
budget_cpu_h: 50
games: 0
records: 0
artifacts: organic/runs/079-playout-turns/
---

# Imagined games 4 turns ahead vs 2, at equal time (1 s per move)

## 1. Pre-Stated Hypothesis & Expected Delta
- **Question (user-approved 2026-12-10):** the crowned bot's imagined games stop 2 turns on and a4's win-chance
  estimate scores them. Looking 4 turns ahead leaves less to the estimate but costs about twice as much per imagined
  game, so fewer fit in the second. Which wins at equal time?
- **Reading:** above 0.50, the short-range estimate limits search (improving the judge, or longer play-outs, is the
  lever); at or below 0.50, it does not, and the gain is elsewhere (more training of the model, 080).
- **Expected delta (INDEX `predicted`):** 0.50 (0.46–0.54).
- **Deployment mode:** play-out search at the 1 s budget (equal time).
- **Equal time:** a quiet-machine timing of both settings on the same 3 pairs (held-out, seed 2041, vs a4 raw) sets
  the play-outs per candidate for turns 4 so its milliseconds per searched decision match the crowned bot's. Both
  seats then play fixed counts, so later machine load does not bias the match.
- **Single variable:** turns ahead (with depth raised from 40 to 80 decisions so the turn limit, not the decision
  cap, stops the 4-turn games), play-outs per candidate rescaled to equal time.

## 2. Setup & Reproducibility
- **Model:** a4 (`organic/runs/074-a4/A/final.pt`, `final.orgw`) in both seats.
- **Control (model 1):** the crowned bot: 144 per candidate, turns 2, depth 40, rows 128, cap 16, tau 0.02.
- **Challenger (model 0):** turns 4, depth 80, 65 play-outs per candidate (timing below), else the same.
- **Library:** model 1's own horizon needs `OppPlayoutTurns` / `OppPlayoutDepth` (gorge-organic `4541210fe4`, test
  `TestOppPlayoutHorizon`); `playout_eval.py --opp-turns 2 --opp-depth 40`.
- **Pairs:** 200, held-out decks, seed 2041, seats swapped per pair.
- **Timing command** (quiet machine, before 080 started; GOMAXPROCS 5):
  ```bash
  ORGANIC_LIB=organic/liborganic-078.dylib draft-zero/.venv/bin/python organic/playout_eval.py \
    --ckpt organic/runs/074-a4/A/final.pt --go organic/runs/074-a4/A/final.orgw --playout 144 --rows 128 \
    --tau 0.02 --turns {2,4} --depth {40,80} --vs raw --go-threads 1 --threads 1 --seed 2041 --pairs 10 \
    --timing 3 --out organic/runs/079-playout-turns --tag timing_t{2,4}
  ```
- **Hidden-information check:** PASS (closed list of 28,366 decks; no change to dealing).

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Timing, turns 2 (144) | 1,015 ms | per searched decision over the same 3 pairs (267 decisions; per pair 361 / 1,619 / 740) |
| Timing, turns 4 (144) | 2,255 ms | 2.22x; model steps per imagined game 2.1x (9.2/14.1/8.7 -> 20.1/30.2/17.1) |
| K for turns 4 | 65 | 144 x 1,015 / 2,255. The turns-4 timing overlapped ~6 min of niced Go tests, so the true cost may be a little lower (the step ratio, 2.1x, would give 69); if anything this tilts slightly against 4 turns |
| Wall / CPU (h) | | shares the machine with 078 and 080 |

## 4. Game-Play Evaluation Results
| Bot | Opponent | Mode | Split & Seed | Pairs | Paired Score (± 95% CI) | `[sweep, split, loss]` |
|---|---|---|---|---:|---|---|
| a4 + search, 4 turns, K | a4 + search, 2 turns, 144 (crowned) | equal time 1 s | held-out 2041 | 200 | | |

## 5. Diagnostics & Mechanism Findings *(diagnostic only)*
- ms per decision of each seat in the match (equal-time check); model steps per imagined game; overrule share.

## 6. Verdict & Follow-Up
- **Verdict:** pending.
- **Screen first (2026-12-11, user OK):** [086](2026-12-11_086_second-opinion.md) checks on the same positions how often the variants would play a different move, for ~1/10 of the cost; run this match only if 086's arm T shows 4 turns at 65 differs from the move played at least 3 points more often than 2 turns at 65.

## Auto run log
