---
id: 2026-12-08_074_a4-search-targets
date: 2026-12-08
agent: Claude
lane: policy-pg
status: discard
branch_or_commit: "gorge-organic organic-local @ 50c7037bef; top repo: organic/train_a4.py (this commit)"
seed: 1
budget_wall_h: 10.0  # user-approved exception 2026-12-08 21:05 UTC
budget_cpu_h: 70
games: 351329
records: 47196111
artifacts: organic/runs/074-a4/
---

# a4: train a3 on its own play-out search, with stable self-play and a hand-guessing side output

Approved by the user on 2026-12-08: build a4 as learning from search (067 + 068), with older copies plus a pull toward
a reference, and the training-only hand-guessing output. The bot's own decklist in its view was left out because the
user has not decided on it. 074 replaces the never-run 067 and 068.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** PPO alone has plateaued at a3 (055 stopped by its plateau rule at 7.8 h). Training a3 on what its
  play-out search finds should keep improving it where PPO can't:
  - the search's improved move choice becomes the policy target on a quarter of moves;
  - the search's estimate of the move played becomes half the value target.
  Stable self-play (past copies, a reference pull) and the hand-guessing output are expected to help a little and,
  above all, to stop training from going round in circles.
- **Arms** (all from a3 = `organic/runs/055-wide/final.pt` with its optimizer state; same trainer, same PPO settings
  as 055, same 28,366 training decks; all run side by side for the same wall time):

  | Arm | What it adds to plain PPO self-play | Go threads | Games per update |
  |---|---|---:|---:|
  | **A** control | nothing (055's recipe continued) | 2 | 1,000 |
  | **C** stable | 30% of games vs past copies (a3 + a snapshot every 10 updates, one picked at random per update), reference pull β 0.02 (reference = init, refreshed every 50 updates), hand-guess output weight 0.05 | 2 | 1,000 |
  | **B** a4 | C, plus play-out search on 25% of the learner's decisions (48 play-outs per candidate, the crowned bot's τ 0.02 to choose, target τ 0.05), policy trained toward the search's p·exp(Q/τ) on those rows, value target half the search's Q (snapshot every 5, reference refresh every 15 updates) | 6 | 200 |

  B uses more CPU than A and C (search is the expensive part). A and C can't use more: in 055, PPO spent ~22 s
  playing and ~110 s training per update, so more cores would not give them more updates. Equal wall time with each
  arm's CPU reported is the fair comparison available on one machine.
- **Expected delta (raw policy, held-out decks):** B final vs A final **0.53**; C final vs A final 0.51.
- **Deployment mode:** the bot plays with play-out search. This experiment screens raw (no search: cheap and
  sensitive, the 054 lesson C3). No `keep` comes from here: the winning arm goes to **075**, the check at the crowned
  bot's settings, which decides.
- **Decision rule (stage 1, here):**
  - B passes if B final vs A final ≥ 0.53 (300 pairs) **and** B's window (last 3 checkpoints vs a3, 300 pairs each)
    beats A's window. Then 075 runs on B.
  - If B fails and C passes the same rule against A, 075 runs on C instead.
  - If neither passes: `discard` for this recipe at this scale. The trend of B's window over the run decides whether
    more data (the GPU plan) is worth paying for: rising at the end, yes; flat, no.
- **Pre-launch smoke (2026-12-08, 2-3 updates each, `organic/runs/074-smoke/`):**
  - **A:** 127 learner rows per game (055: 137 decisions per game, forced ones included); value-target mean 0.07–0.12;
    |advantage| 0.23–0.25; explained variance 0.73–0.79; KL 0.002–0.007; land drops 0.96.
  - **B** (16 play-outs per candidate for speed): 25% of rows searched (820/3,303); games self 28 / past copies 12
    (30%); target entropy 0.26–0.30 nats; search cross-entropy 0.29–0.35, about 0.03–0.05 above the target's own
    entropy (the search mostly agrees with a3; the signal is thin, conjecture C1); Q of the move played 0.57–0.60;
    hand-guess losses 3.4 (colours, uniform = 3.47) and 5.7 (hand), falling; reference KL 0.001–0.006; land drops
    0.93–0.96. 3.9 CPU-s per game at 16 play-outs, so about 11 at 48, about 1,900 games per hour on 6 threads.
- **Single variable changed:** B vs C is search targets plus the value blend; C vs A is stable self-play plus the
  hand-guess output. B vs A is the whole a4 recipe.

## 2. Setup & Reproducibility
- **Code / Config:**
  - Go (gorge-organic `50c7037bef`):
    - `PlayoutFrac` searches a share of a play-out seat's decisions;
    - `BindRecordAct` hands every multi-option learner decision back with the move taken, its log-probability, the
      model's value, and for searched rows the target p'(c) ∝ p(c)·exp(Q(c)/τ_t) over the candidates (−1 elsewhere:
      the trainer keeps the model's own probability there);
    - `SplitSeats` seats a frozen model 1 opposite the learner on random deals;
    - peek targets are written on record rows.
    - Tests: `TestRecordAct` checks that only the learner's seat records and that targets sum to 1; full organic
      suite and `-race` on the play-out tests pass.
  - Python: `organic/train_a4.py`. Every move is chosen in Go (Go export of the current weights, re-exported after
    every update). One collector thread per environment (self-play; past copies). PPO on raw rows; cross-entropy to
    the search target on searched rows; reference KL and hand-guess losses on all rows.
  - Library: `organic/liborganic-074.dylib` (built from `50c7037bef`).
- **Exact command** (each arm via the finish hook; `ORGANIC_LIB=organic/liborganic-074.dylib`):
  ```bash
  GOMAXPROCS=2 experiments/run_logged.sh 2026-12-08_074_a4-search-targets A -- draft-zero/.venv/bin/python organic/train_a4.py \
    --run organic/runs/074-a4/A --hours 6.5 --cpu-hours 20 --eval-every 10
  GOMAXPROCS=2 experiments/run_logged.sh 2026-12-08_074_a4-search-targets C -- draft-zero/.venv/bin/python organic/train_a4.py \
    --run organic/runs/074-a4/C --hours 6.5 --cpu-hours 20 --eval-every 10 \
    --pool-share 0.3 --snap-every 10 --ref-beta 0.02 --ref-every 50 --aux 0.05
  GOMAXPROCS=6 experiments/run_logged.sh 2026-12-08_074_a4-search-targets B -- draft-zero/.venv/bin/python organic/train_a4.py \
    --run organic/runs/074-a4/B --hours 6.5 --cpu-hours 42 --games 200 --slots 128 --eval-every 5 \
    --playout 48 --playout-frac 0.25 --target-tau 0.05 --value-blend 0.5 \
    --pool-share 0.3 --snap-every 5 --ref-beta 0.02 --ref-every 15 --aux 0.05
  ```
- **Stops:** 6.5 wall-h of training per arm; CPU caps 20 / 20 / 42 CPU-h; plateau stop after 8 evals in which the
  5-eval window vs a3 (100 pairs per eval, seed 777) gains less than 0.01. Final evals (below) take about 0.5 h, so
  7.5 h in all, under the 8 h budget.
- **Final evals** (raw policy, sampled, held-out eval decks, seed 2035, 300 pairs, `organic/h2h.py`):
  - B final vs A final; C final vs A final; B final vs C final;
  - each arm's last 3 checkpoints vs a3 (the window).
- **Hidden-information check:** `PASS` by construction and by test.
  - The model's input is the deciding player's redacted view, as before (`encodeAt`).
  - Play-out worlds come from the closed list (`TestPlayout*`).
  - The opponent's deck and hand reach the trainer only as targets of the training-only output (`peek.go`). They are
    never model input, and that output is never exported or used to choose moves.

## 3. Compute Budget & Throughput
| Metric | A | C | B (restarted) | Notes |
|---|---:|---:|---:|---|
| Wall time (h) | 6.52 | 6.52 | 6.63 | 18:15–00:46 UTC (A, C); 20:55–03:33 UTC (B); final evals 0.02 h. The whole experiment ran 9.2 h (user-approved exception) |
| CPU time (h) | 8.1 | 6.7 | 34.5 | Plus 4.1 for the killed first B; ~54 CPU-h in all |
| Games | 194,159 | 152,168 | 4,602 | Plus 400 in the killed B |
| Training rows (searched) | 28.0 M | 18.6 M | 544 k (134 k) | Learner decisions with 2+ options |
| Updates | 194 | 152 | 23 | B: 200 games per update |
| Throughput | ~30,000 games/h | ~23,000 games/h | ~700 games/h | B ~380 games/h while A and C ran, ~1,300 after they stopped |
| Stalls / errors | none | none | first B killed by its own watchdog (19:51) | See Log |

## 4. Game-Play Evaluation Results
Raw policy (no search), sampled moves, held-out eval decks, seed 2035, `organic/h2h.py`.

| Checkpoint | Opponent | Mode | Split & Seed | Pairs | Paired Score (± 95% CI) | `[sweep, split, loss]` |
|---|---|---|---|---:|---|---|
| **B final** | **A final** | raw | eval, 2035 | 300 | **0.458 ± 0.027** | [23, 229, 48] |
| C final | A final | raw | eval, 2035 | 300 | 0.472 ± 0.026 | [24, 235, 41] |
| B final | C final | raw | eval, 2035 | 300 | 0.458 ± 0.028 | [25, 225, 50] |
| A u170 / u180 / u190 | a3 | raw | eval, 2035 | 300 each | 0.530 / 0.532 / 0.562 (± 0.028); **window 0.541** | [45,228,27] [47,225,28] [58,221,21] |
| C u130 / u140 / u150 | a3 | raw | eval, 2035 | 300 each | 0.498 / 0.522 / 0.502; window 0.507 | [33,233,34] [43,227,30] [33,235,32] |
| B u10 / u15 / u20 | a3 | raw | eval, 2035 | 300 each | 0.500 / 0.493 / 0.475; window 0.489 | [35,230,35] [30,236,34] [29,227,44] |

Training-time checks against a3 (100 pairs, seed 777): A drifted from ~0.50 to 0.52–0.57 after update 100; C
fluctuated 0.46–0.55; B stayed between 0.47 and 0.51.

## 5. Diagnostics & Mechanism Findings *(diagnostic only — never used for selection)*
- **B got less sharp.** Its policy entropy rose from 0.32 to 0.37, and its search cross-entropy rose from 0.33 to
  0.38 instead of falling. Training toward the search's softened targets (τ_t 0.05, from ~48 play-outs per
  candidate) spread a3's probabilities without teaching it the search's choices, and raw sampled play got worse
  (window 0.489, falling). The reference KL doubled (0.011 to 0.024). The value fit also slipped a little (explained
  variance 0.79 to 0.76) with half the value target taken from the search's Q.
- **C's hand-guessing output learned well,** but the arm did not get stronger. Main-colour loss fell from 3.4
  (chance) to 0.40, and hand loss from 5.7 to 3.9. C made 22% fewer games than A, because its updates train
  longer: 214 s against 147 s at the end, with past-copy games plus the extra losses. It was also held to a3 by the
  reference pull (KL ~0.04).
- **A, plain PPO continued, beat a3.** Its last-3 window is 0.541 and its final checkpoint 0.562 ± 0.028 (300 pairs).
  055's plateau rule stopped a3's training too early: it used a window of 100-pair checks, whose noise (±0.05)
  hides a ~0.01-per-hour climb. Land drops rose from 0.975 to 0.985; entropy and KL stayed steady.
- **Signal size (B):** the search changed little. Target entropy was 0.26–0.30 with CE only 0.03–0.08 above it, and
  the Q of the move played was ~0.56. That fits conjecture C1 (thin signal) as in 054.
- **Throughput:** see the Log (21:20 UTC entry). It is the reason B saw 4,602 games against A's 194,159.

## 6. Verdict & Follow-Up
- **Verdict: `discard`** for the a4 recipe (B) and for the stable-only recipe (C), by the pre-stated rule:
  - B final vs A final 0.458 ± 0.027, below 0.53 and below 0.5 with the CI excluding it;
  - B's window (0.489) is below A's (0.541);
  - C vs A 0.472 ± 0.026 also fails;
  - B's window fell over the run (0.500, 0.493, 0.475), so the rule says **no** to buying more data (the GPU
    plan) for this recipe.
- **Prediction calibration:** predicted B vs A 0.53 and C vs A 0.51; observed 0.458 and 0.472. Both missed, in the
  wrong direction.
- **Unexpected result:** A, the control (plain PPO from a3 for 194 k more games), beats a3 raw by +0.04 (window), and
  its final checkpoint by +0.06. The pre-stated rule did not cover the control winning. Under AGENTS.md §2.5, a raw
  gain counts only once confirmed in the deployment mode, so **075 is amended before launch to test A's final**
  (not B or C) at the crowned settings against the crowned bot. That is the gated check 075 was registered for, now
  applied to the only arm that beat a3.
- **What this says about learning from search here:** two tries (054 with tree search; 074 with play-out search)
  have not improved the raw policy. Next attempts should change the target, not the amount of data:
  - train only where the search clearly disagrees with the model (067's arm (c), not run);
  - sharpen the target (τ_t = the bot's 0.02) and use more play-outs per searched move;
  - judge the trained model with search on, not only raw (054's C3).
  Each would be a new registration; none is queued.
- **Process lessons:**
  1. Size watchdogs from measured update times, not estimates (the first B was killed).
  2. Time the smoke under the real load.
  3. Plateau rules on 100-pair checks are too noisy to stop a slow climber; use 300-pair windows or a trend test.

## Log
- 18:15 UTC: launched by `organic/launch_074.sh`: three arms side by side, a watchdog per arm, then the final evals.
- 18:50 UTC: all three arms healthy.
  - A logged 16 updates in 0.41 h (~91 s training per update); C logged 12 (~117 s).
  - B's first update took 0.57 h (200 games, 4,784 of 19,492 rows searched, 24 per game). It runs at 4.4 cores,
    about 24 CPU-s per game against the smoke's estimate of 11, so about 350–400 games per hour, not 1,900. Likely
    cause: steps run in lockstep, so each step waits for its slowest search (a 16-candidate decision on one
    goroutine), and the machine is oversubscribed (load ~20 on 10 cores).
  - **Kept as registered:** no mid-run changes. B will see about 2,500–3,000 games and about 65,000 searched rows.
    That is thin, which the decision rule already covers: if B's window is still rising at the end, more data (the
    GPU plan) is the next step.
  - B's first-update signals: search cross-entropy 0.36 against target entropy 0.29; reference KL 0.004;
    vs_ref 0.47 ± 0.05 at update 0.

- 20:45 UTC: **B had been killed by its own watchdog at 19:51 UTC** ("log stale 1508 s"), after 2 updates (400 games).
  - Cause: I sized the stall limit (25 min) from the smoke's speed estimate. B's real update interval was ~35 min,
    so the first slow update tripped it. The launcher went on waiting for A and C, so nothing woke me; B sat dead
    for ~55 min.
  - **Fix and deviation from the registration:** B restarted from a3 at ~20:55 UTC (`organic/launch_074b.sh`):
    - stall limit 90 min;
    - `--playout-workers 4`, so a search's imagined games step on 4 goroutines (exp 071) and lockstep steps stop
      waiting on one single-threaded search;
    - GOMAXPROCS 8 (A and C together use ~2 cores);
    - CPU cap 50;
    - a stop file (`organic/runs/074-a4/B/STOP`) ends B gracefully at an update boundary.
  - B now starts ~2.7 h after A and C, so the arms no longer run over the same hours. Its training time is decided
    with the user. The killed run's files are kept in `organic/runs/074-a4/B-killed/`.
  - The first launcher was stopped (A and C keep running). launch_074b.sh waits for A and C, then runs the final
    evals and releases the lock.

- 21:05 UTC: **the user approved B's full 6.5 h** ("Yeah go for full"). This is the AGENTS.md §2.3 exception: about 10 h
  of wall time for the experiment, beyond the 8 h budget. B ends ~03:25 UTC; final evals until ~04:00 UTC.

- 21:20 UTC: restarted B's first update took 0.55 h, the same as before (0.57 h). Four play-out workers and 8 Go threads
  did not help; B uses ~3.3 cores. **Throughput investigation** (user asked, 21:25 UTC):
  - **Profile** (`sample`, 10 s of B's process):
    - most threads are idle, waiting;
    - of the active CPU, about a third is Go runtime overhead: garbage collection (`tryDeferToSpanScan`,
      `scanObject`, ~20%) and the signals behind it (`_sigtramp`, ~10%);
    - the rest is mostly the model's forward pass in plain Go at batch 1: layer loops, float64 `exp`, `erf`,
      layer norm. Accelerate's matrix multiply is only a small share, because each play-out row is evaluated alone.
  - **Per-decision timing** (`organic/time_074.py`: one game, every decision searched, 1 goroutine, nice 19 on the
    loaded machine; `organic/runs/074-a4/loaded_search_times.json`):
    - 2.09 s per searched decision (median 1.41, p90 3.78, max 13.6);
    - 3.0 candidates, 146 play-outs and ~2,060 model evaluations per decision;
    - ~1.0 ms per evaluation, against ~0.3 ms measured on one quiet core (069/073).
  - **What the numbers say:**
    1. My estimate was ~3.5× too low: B costs ~38 CPU-s per game, not 11. I extrapolated from the smoke, which ran
       on an idle machine. Under load, B's threads share the 10 cores and land on the 6 efficiency cores, and each
       model evaluation costs ~3× as much. The quiet re-run at the start of `organic/queue_066.sh` will confirm or
       refute this.
    2. Searches run in lockstep, and each step waits for its slowest search; this costs a further ~30% of cores at
       8 threads. 5–8-option decisions are 13% of searches but 35% of search time. The steps' length is set by
       those, and the play-out workers can't fill the gap when only a few searches are left.
    3. About a third of the CPU goes to Go bookkeeping rather than the search.
  - **Fixes, for the next search-heavy run (not this one):**
    - let a slot that is searching step out of the lockstep, as `OppAsync` already does for g011;
    - evaluate a worker's play-out rows in one batch, so Accelerate does the matrix work;
    - vectorise `exp`/`erf` in the Go forward pass;
    - tune `GOGC`;
    - time the smoke under the real load before registering.
- 2026-12-09 23:45 UTC (Claude): **quiet-machine timing (queued before 066) confirms cause 1.** Same script
  (`organic/time_074.py`, B's settings, one slot, every decision searched). On a quiet machine: 0.32 s per searched
  decision (0.10 s per candidate, 741 decisions). Loaded, with A, B and C running: 2.09 s (0.68 s per candidate, 118
  decisions). That is 6.6x slower under load, more than the ~3x the per-eval measurement suggested.
  Files: `organic/runs/066-playout-halving/quiet_search_times.json` vs `organic/runs/074-a4/loaded_search_times.json`.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-08 18:15 UTC: arm B started (pid 51542): draft-zero/.venv/bin/python organic/train_a4.py --run organic/runs/074-a4/B --hours 6.5 --cpu-hours 42 --games 200 --slots 128 --eval-every 5 --playout 48 --playout-frac 0.25 --target-tau 0.05 --value-blend 0.5 --pool-share 0.3 --snap-every 5 --ref-beta 0.02 --ref-every 15 --aux 0.05
- 2026-12-08 18:15 UTC: arm A started (pid 51530): draft-zero/.venv/bin/python organic/train_a4.py --run organic/runs/074-a4/A --hours 6.5 --cpu-hours 20 --eval-every 10
- 2026-12-08 18:15 UTC: arm C started (pid 51535): draft-zero/.venv/bin/python organic/train_a4.py --run organic/runs/074-a4/C --hours 6.5 --cpu-hours 20 --eval-every 10 --pool-share 0.3 --snap-every 10 --ref-beta 0.02 --ref-every 50 --aux 0.05
- 2026-12-08 20:45 UTC: arm B started (pid 63650): draft-zero/.venv/bin/python organic/train_a4.py --run organic/runs/074-a4/B --hours 6.5 --cpu-hours 50 --games 200 --slots 128 --eval-every 5 --playout-workers 4 --playout 48 --playout-frac 0.25 --target-tau 0.05 --value-blend 0.5 --pool-share 0.3 --snap-every 5 --ref-beta 0.02 --ref-every 15 --aux 0.05
- 2026-12-09 00:46 UTC: arm C exited 0 after 6.51 wall-h
- 2026-12-09 00:46 UTC: arm A exited 0 after 6.51 wall-h
- 2026-12-09 03:23 UTC: arm B exited 0 after 6.63 wall-h
- 2026-12-09 03:23 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-09 03:23 UTC: arm final-evals started (pid 90392): bash -c evals () 
{ 
    for pr in "B A" "C A" "B C";
    do
        set -- $pr;
        [ -f "$RUN/$1/final.pt" ] && [ -f "$RUN/$2/final.pt" ] && $PY organic/h2h.py "$RUN/$1" "$RUN/$1/final.pt" "$RUN/$2/final.pt" --pairs 300 --seed 2035 --threads 8 >> "$EV";
    done;
    for a in A C B;
    do
        for ck in $(ls "$RUN/$a/ckpt/"*.pt 2>/dev/null | tail -3);
        do
            $PY organic/h2h.py "$RUN/$a" "$ck" "$A3" --pairs 300 --seed 2035 --threads 8 >> "$EV";
        done;
    done
}; RUN=organic/runs/074-a4 PY=draft-zero/.venv/bin/python A3=organic/runs/055-wide/final.pt EV=organic/runs/074-a4/final_evals.jsonl evals
- 2026-12-09 03:25 UTC: arm final-evals exited 0 after 0.02 wall-h
- 2026-12-09 03:25 UTC: last arm exited: INDEX status set to needs-writeup
