---
id: 2026-12-11_086_second-opinion
date: 2026-12-11
agent: Claude
lane: policy-pg
status: planned
branch_or_commit: "gorge-organic organic-local (Config.Shadow, see §2) -> organic/liborganic-086.dylib; top repo organic/playout_eval.py --shadow, organic/launch_086.sh"
seed: 2050 (T), 2051 (P)
budget_wall_h: 1.5
budget_cpu_h: 6
games: 0
records: 0
artifacts: organic/runs/086-second-opinion/
---

# Second opinions: cheap screens for 079 (4 turns ahead) and 078 (which half of a4)

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why (user, 2026-12-11: "Are 078 and 079 worth reviewing to see if we can cheaply test them?" then "Yes, build
  it"):** as planned, 079 is a 200-pair match at 1 s per move (~37 CPU-h, like 075) and 078 three 150-pair matches
  (~27 CPU-h). A bot can only score differently from another if it plays different moves. This check counts how
  often it would, on the same positions, for ~1/10 of the cost, and runs a full match only where the count says a
  difference is possible.
- **How:** model 0 plays with play-out search against the same model raw. At each of its searched moves, after it has
  chosen, the search runs again on the same position with other settings (a "second opinion"), and we count how
  often that opinion would have played a different move (by decision kind: land, combat, cast, other). It also
  records, by the opinion's own estimates, how much better its pick looked than the move played (the Q gap). The
  games themselves are exactly what they would be without second opinions (Go test `TestPlayoutShadow`).
- **Noise floors:** the search samples imagined games, so even the same settings with other random worlds pick a
  different move sometimes. Every arm includes that opinion, and each variant is read as its **excess** over the
  matching floor.
- **Arm T (079 screen):** a4 + the crowned search (144 per candidate, 2 turns, depth 40, tau 0.02, 128 rows, cap 16)
  vs a4 raw, 30 pairs, held-out decks, seed 2050. Opinions (all on other worlds):
  - **N:** the same settings (noise floor at 144);
  - **S:** 65 play-outs, 2 turns (noise floor at 65 play-outs);
  - **T4:** 65 play-outs, 4 turns, depth 80 (079's challenger at equal time, from 079's quiet timing).
- **Arm P (078 screen):** a3 + search at 48 (a3 plays and judges; 078's opponent) vs a3 raw, 30 pairs, seed 2051.
  Opinions (all on other worlds):
  - **N:** the same settings;
  - **J:** a4 judges, a3 plays (078's P3V4);
  - **L:** a4 plays, a3 judges (P4V3);
  - **B:** a4 plays and judges (P4V4).
- **Decision rules (fixed before the run):**
  - **079:** run its 200-pair match only if T4 differs from the move played at least **3 percentage points** more often
    than S does (about 4 standard errors at ~2,700 moves). Otherwise close 079 without a match: at equal time,
    4 turns plays like a re-roll of the 65-play-out search, so its match would land at ~0.50.
  - **078:** with excess = an opinion's share minus N's share: if J's excess is at most 1/4 of B's, the judge swap
    barely changes a3's moves, so the a3 -> a4 gain inside search sits in the playing half (and the mirror for L).
    Run 078's matches only if J and L each reach at least 1/3 of B's excess (the check can't tell the halves apart).
    Otherwise report descriptively and close 078 without matches.
- **What it cannot show:** a changed move is not a better one. It screens out matches that can't differ, and it
  can't crown anything.
- **Expected (INDEX `predicted`):** T: N 0.05, S 0.07, T4 0.10 (T4 - S = +3 points, on the line); P excess over N:
  J +1, L +4, B +5 points.

## 2. Setup & Reproducibility
- **Go change** (gorge-organic `organic-local`): `Config.Shadow` (list of `ShadowCfg{Playout, Turns, Depth, Player,
  Judge, Salt}`, at most 8). `playout.go`'s `pick` now calls `search` (the old body, unchanged) and then `shadow`,
  which re-runs `search` per opinion on the play-out rows with the opinion's networks (`pnet` / `jnet` in `round`) and
  restores the root row's answer. New stats `ShDec`, `ShDiff` (by kind), `ShRegret` / `ShRegretN` (Q gap),
  `ShPlayouts`, `ShFail`, `ShNanos`.
- **Checks:** (1) a fingerprint of every play-out choice, Q sum, winner and existing counter on the test games (fake
  hashed answers, and a4 in Go) is identical before and after the refactor; (2) `TestPlayoutShadow`: games and main
  counters identical with five opinions on; the main settings as an opinion (same worlds) agree on every move with
  zero Q gap and the same play-outs; the others disagree on some moves; their imagined positions pass the
  hidden-information check.
- **Library:** `go build -buildmode=c-shared -o ../organic/liborganic-086.dylib ./organic/cmd/liborganic`.
- **Smoke (12:45 UTC, niced, loaded machine, 1 pair, seed 2048, a4 at 16 play-outs):** 92 searched moves; other
  worlds differ 5.4%, 4 turns at 8 differ 9.8%, a3 as judge 6.5%. Plumbing check only.
- **Command:** `organic/launch_086.sh` (queued behind 080; each arm through `experiments/run_logged.sh`):
  ```bash
  ORGANIC_LIB=organic/liborganic-086.dylib GOMAXPROCS=5 draft-zero/.venv/bin/python organic/playout_eval.py \
    --ckpt organic/runs/074-a4/A/final.pt --go organic/runs/074-a4/A/final.orgw --playout 144 --seed 2050 --tag T \
    --rows 128 --tau 0.02 --cap 16 --depth 40 --turns 2 --vs raw --go-threads 1 --threads 1 --pairs 30 --chunk 10 \
    --hours 3 --out organic/runs/086-second-opinion \
    --shadow '[{"salt":1},{"playout":65,"salt":2},{"playout":65,"turns":4,"depth":80,"salt":3}]'
  # arm P: --ckpt organic/runs/055-wide/final.pt --go organic/runs/069-speed/a3.orgw --playout 48 --seed 2051 --tag P
  #   --shadow '[{"salt":1},{"judge":A4},{"player":A4,"judge":A3},{"player":A4}]' (salts 1-4)
  ```
- **Hidden-information check:** PASS by construction and by test (opinions read the same redacted encoding; the test's
  leaf hook checks every imagined position, opinions included).

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | | estimate ~1 h, both arms side by side, after 080 |
| CPU time (h) | | estimate T ~2.7, P ~1.3 |
| Games | | 2 arms x 30 pairs x 2 |
| Searched moves | | ~46 per game for the searching seat (smoke) |

## 4. Results
| Arm | Opinion | Moves | Differs (share) | by kind [land, combat, cast, other] | Excess over floor | Mean Q gap |
|---|---|---:|---:|---|---:|---:|
| T | N (144, other worlds) | | | | floor | |
| T | S (65, other worlds) | | | | floor | |
| T | T4 (65, 4 turns) | | | | vs S: | |
| P | N (a3/a3 at 48) | | | | floor | |
| P | J (a3 plays, a4 judges) | | | | | |
| P | L (a4 plays, a3 judges) | | | | | |
| P | B (a4 both) | | | | | |

## 5. Verdict & Follow-Up
- **Verdict:** pending.

## Auto run log
