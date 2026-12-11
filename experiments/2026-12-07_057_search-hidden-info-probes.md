# 2026-12-07_057 — Hidden-information probes of g011's search

- **Agent & lane:** Claude, `search-az` (diagnostic, eval only; part of a design review of search under hidden
  information requested by the user 2026-12-07).
- **Status:** diagnostic (done 2026-12-07 10:15 UTC)

## 1. Pre-Stated Hypothesis & Expected Delta
- (A) **Clairvoyant**: g011's search deals the opponent's real hand (and real remaining library, reshuffled) in every
  simulation instead of guessing from the closed list. Upper bound on what better opponent-hand guessing (e.g. the
  056 guesser) can buy this search. Predict 0.56.
- (B) **OppFair=0.5**: half the simulations re-deal our own hand at the first opponent point and update only the
  opponent's nodes; the rest update only ours (an MO-ISMCTS approximation). Tests whether the tree's opponent playing
  against our real hand distorts the search. Predict 0.52.
- Depth census (no games scored): edges, plies and turns ahead per simulation at 100 and 5,000 sims.

## 2. Setup
- Both arms: challenger = g011 + switch, opponent = plain g011; 100 sims, cpuct 0.5, RootLCB, closed list 28,366,
  mulligans 2 (lands); dev pool, seed 10000, pairs 0–99; each deal played twice with the challenger on each deck.
- Binary: `gorge-up` `ee31f69b03` built fresh to `runs/057-probes/dplay`. Script `runs/057-probes/arm.sh`.
- Depth census: same commit with a scratch Go overlay counting per-leaf turn offsets (not committed).

- Exact command per arm: `experiments/run_logged.sh 2026-12-07_057_search-hidden-info-probes <arm> --
  runs/057-probes/arm.sh <arm> <Opt>` with `clair Clairvoyant=true` and `oppfair OppFair=0.5`; scored by
  `runs/057-probes/score.py clair oppfair`.
- **Hidden-information check:** arm A is a deliberate leak (diagnostic only, never a bot); arm B and the control
  are the gate's closed list.

## 3. Compute
| arm | games | CPU-s | wall-s | ms per searched decision (challenger / control) |
|---|---|---|---|---|
| clair | 200 | 728 | 417 | 40–49 / 38–51 |
| oppfair | 200 | 817 | 463 | 47–57 / 50–52 |
| depth census | 8 + 2 (100 / 5,000 sims) | ~300 | ~200 | — |

Total about 0.5 CPU-h, nice 19 beside 054's 1 s check (fixed sims, so its result is unaffected).

## 4. Results (paired score of the challenger vs plain g011, 100 pairs, dev seed 10000)
| arm | score | 95% CI | sweep / split / loss |
|---|---|---|---|
| A: Clairvoyant (real opponent hand in every world) | **0.505** | ±0.047 | 12 / 77 / 11 |
| B: OppFair 0.5 (imagined opponent can't see our hand) | **0.415** | ±0.040 | 1 / 81 / 18 |

Depth census (g011 v g011, priority decisions; other kinds similar):

| sims | tree moves per simulation | ends in a later turn | turns ahead (mean) | finished game | g011's move ≠ hbot's |
|---|---|---|---|---|---|
| 100 | 5.4 | 0.50 | 0.64 | 0.02 | 0.42 |
| 5,000 | 9.8 | 0.82 | 1.42 | 0.11 | 0.39 |

Calibration: predicted A 0.56 (miss, observed 0.505), B 0.52 (miss, observed 0.415).

## 5. Reading
- **A:** knowing the opponent's actual hand is worth nothing measurable to g011's search at 100 sims (upper end of
  the CI +0.05). With 053 (knowing the decklist: +0.005), this bounds what better guessing of hidden cards (the 056
  guesser, roadmap step 2) can add to *this* search at this budget: little or nothing. The search's value comes from
  sequencing our own moves, not from modelling what the opponent holds. Not tested: 5,000 sims (deeper, so the
  bound may be looser there).
- **B:** the MO-ISMCTS approximation as built costs 0.085. Two confounds, so this is not evidence against the idea:
  half the simulations no longer update our own decisions (roughly 50 effective sims, and 045 measured 400 v 100 at
  +0.048, so halving costs a few points), and g011's network was trained with the see-everything opponent.
- **Depth:** the search does look ahead: by 5,000 sims most simulations reach the opponent's next turn.

## 6. Verdict
`diagnostic`. Feeds the design review `experiments/SEARCH_REVIEW_2026-12-07.md`. Artifacts: `runs/057-probes/`.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-07 10:02 UTC: arm clair started (pid 31518): runs/057-probes/arm.sh clair Clairvoyant=true
- 2026-12-07 10:02 UTC: arm oppfair started (pid 31519): runs/057-probes/arm.sh oppfair OppFair=0.5
- 2026-12-07 10:09 UTC: arm clair exited 0 after 0.11 wall-h
- 2026-12-07 10:10 UTC: arm oppfair exited 0 after 0.13 wall-h
- 2026-12-07 10:10 UTC: last arm exited: INDEX status set to needs-writeup
