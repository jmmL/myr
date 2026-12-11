# 2026-12-06_054 — Organic bot with lookahead: search-guided training from 050/051

- **Agent & lane:** Claude, `search-az` on the organic model (organic model + dirac/search).
- **Status:** **inconclusive** (written 2026-12-07 08:15 UTC). Step A positive (lookahead makes the bot stronger;
  the 1 s/move check vs g011 is still to run). Step B (training on the lookahead's choices) found no gain in four
  attempts: two training faults found and fixed (land drops trained away; root noise flattening the policy), then
  level at 16 sims (B3) and 64 sims (B4). User asked for 054 after 053 showed g011's 100-sim search beating the
  search-free organic bot (0.408 with g011 on a closed list).
- **Queue (user, 2026-12-06 ~19:30):** build 054 now and run step A after 051; 055 (wide decks) is the overnight run
  from 23:00; 052 moves down the list. Step B is next after 055.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** The organic model is already a better move prior than g011's network (053: 0.71 raw vs raw). With
  the same lookahead code g011 uses (dirac/search, closed list), it should match g011 at equal search, and training it
  on the search's improved choices (expert iteration) should put it clearly ahead.
- **Expected delta:**
  - Step A (no training): organic + search at 100 sims vs g011 at 100 sims ≈ 0.55; search vs its own raw policy > 0.60.
  - Step B (training): head-to-head vs its starting model at equal sims ≥ 0.60; at the 1 s/move deployment budget vs
    g011 at 5,000 sims ≥ 0.50.
- **Deployment mode:** search at about 1 s per move (AGENTS.md §2.5), confirmed before any keep; 100-sim matches are
  screens.
- **Single variable changed:** lookahead (search) in play and as the training target, vs 051's search-free PPO.

## 2. Setup & Design
### Changes after review with the user (2026-12-06)
- Build only on the better of 050/051 (decided by 051's head-to-head vs 050 in its write-up), not both.
- No borrowed playout-cap split (KataGo's 25% × 64 / 75% × 8): step A measures the gain at 8, 32 and 100 sims and step
  B uses one setting for every move, the cheapest that keeps most of the gain. Playout caps only if games/h becomes the
  bottleneck.
- Training progress is judged head to head against the starting model at equal sims (AGENTS.md §2.6: parent or
  control on common deals). g011 is only the promotion bar: a 100-sim screen and the 1 s/move check at the end.

### Bridge (built and tested)
- `gorge-organic` `a8f65182f3`, `9ce05a733c`: `organic/search.go`. Search mode plays the caller's model through
  dirac/search with the model as the search's prior (`Priors`), leaf value (`Value`, (v+1)/2 of the tanh head, sign
  by seat) **and bot** (`Pick` = the model's argmax: candidate 0 at each point and the answer at decisions search hands
  to its bot, such as land plays). No hand-written bot decides or proposes a model seat's move.
- Each slot's games run on their own goroutine; a network request encodes the position (the deciding player's redacted
  view of the search world) into the slot's row and parks; Python evaluates all parked rows in one batch
  (`env.bind_search / search_reset / search_step`, `rollout.evaluate_search`). Answers are cached per slot by a hash of
  the encoded input (exact: the model is a pure function of it); about 2/3 of requests hit the cache, ~2 model
  evaluations per simulation.
- **No hidden information:** search mode refuses to run a searching model seat without the closed list; worlds deal the
  opponent's hidden cards from a list guessed among 28,366 train-split decks (as g011's gates). `TestSearchMode`
  checks every encoded search position against what the deciding player may see (~50k positions per run): PASS.
- Mulligans and bottoms are the model's raw sampled policy (search does not handle them).
- Smoke (050 final, 3 pairs, real games): 0 fallbacks, 0 truncated games; at 32 sims ~8.6k model evaluations per game.

### Step A — search alone (eval only)
- The better of 050/051 + search at 8, 32, 100 sims vs (i) itself without search (sampled), (ii) g011 at 100 sims
  (closed list). Seat-swapped pairs on the 8 training decks, seed 2030; 200 pairs at 8 and 32 sims, 100 pairs at 100
  sims (cost). `organic/searcheval.py`.

### Step B — training (expert iteration), after 055
- Start from the best checkpoint available then (055's if it wins on held-out decks). Self-play with search at the
  step-A-chosen sims on every move, root noise and visit-proportional picks for exploration; policy target = root visit
  distribution marginalised onto each single decision the model makes; value target = game result.
- Evals every ~45 min: head to head vs the starting model at equal sims (primary, window of 5); final 300-pair window;
  then g011 at 100 sims and the 1 s/move check (organic sims calibrated to 1 s as 047; g011 at 5,000 sims).
- Stops: 8 wall-h including evals; CPU cap 45 CPU-h; plateau stop on the window; hang watchdog (`organic/launch.sh`).

## 3. Compute Budget (estimate, from measured rates)
- Model evaluations: ~8,600/s on the CPU (050's acting). With search ≈ 2 evaluations per simulation and ~97 decisions
  per self-play game: at 16 sims ~3,100 evaluations per game ≈ ~10,000 games/h; at 32 sims ~5,000 games/h.
- Step B ≈ 6 h training + ~2 h evals (the 1 s/move check alone 1.5–2 h) = 8 h: inside the budget. Only full 64+ sims on
  every move would need the 24 h exception.

## 4. Results — step A (search alone, 051 final; 051 beat 050 0.542 ±0.025)
Seat-swapped pairs on the 8 training decks, seed 2030, closed list (28,366 decks) for every searching seat. "raw" = the
same 051 model with no lookahead (sampled policy). g011 at 100 sims, cpuct 0.5, RootLCB, closed list.

| 051 + search | vs 051 raw | vs g011 @100 | pairs | fallbacks |
|---|---|---|---|---|
| 8 sims | 0.297 ±0.037 [5, 109, 86] | 0.266 ±0.038 [5, 97, 98] | 200 | 0 |
| 32 sims | 0.350 ±0.038 [9, 122, 69] | 0.355 ±0.042 [16, 110, 74] | 200 | 0 |
| 100 sims | 0.360 ±0.056 [6, 60, 34] | 0.385 ±0.064 [12, 53, 35] | 100 | 0 |

Brackets: sweep / split / loss. CPU: about 2.4 CPU-h for the six arms (nice 5, CPU otherwise idle).

**Calibration:** predicted 0.55 vs g011 at 100 sims and > 0.60 vs raw: both badly missed. **Search as plugged in makes
the organic model weaker than its own raw policy at every budget**, improving slowly with sims (0.30 → 0.36). For
reference, 051 raw vs g011 @100 is not yet measured (050 raw scored 0.408).

## 5. Diagnosis (in progress)
A search that is worse than its own prior means the search is reading the model wrongly, or the model's value is
not good enough to steer it. Candidate causes, each tested with a switch (`Config.SearchDebug`, `25be3db253`) at 8
sims vs raw, 100 pairs, seed 2032:
1. value sign or perspective wrong (flip it);
2. attack/block declarations: dirac/search turns per-option logits into subset priors as if each attacker were an
   independent choice, while the organic model scores one pick at a time (don't search those kinds);
3. value head unreliable on search positions (guessed hidden cards, mid-declaration states): fix the value at 0.5,
   so the search follows its priors only;
4. baseline: greedy raw vs sampled raw (search returns deterministic choices).

**Round 1 (8 sims vs 051 raw, 100 pairs, seed 2032):**

| Arm | Score | sweep / split / loss |
|---|---|---|
| greedy raw (no search, argmax) | 0.515 ±0.038 | 9 / 85 / 6 |
| search, as built | 0.275 ±0.055 | 3 / 49 / 48 |
| value sign flipped | 0.190 ±0.048 | 0 / 38 / 62 |
| value fixed at 0.5 (priors only) | 0.225 ±0.053 | 2 / 41 / 57 |
| **attackers/blockers not searched** | **0.550 ±0.045** | 16 / 78 / 6 |

- The value sign is right (flipping it is worse) and the value helps (priors-only is worse).
- **The cause is attack/block declarations.** dirac/search builds attack/block candidates as subsets and scores them
  as if each attacker were an independent choice; the organic model scores one pick at a time (a softmax over "attack
  with X" / "done"). Searching those kinds with mismatched priors wrecks combat. Without them, 8-sim search already
  beats the raw policy.

**Round 2 (vs 051 raw, 100 pairs, seed 2032):**

| Arm | Score | sweep / split / loss |
|---|---|---|
| 8 sims, per-creature chains (`PerCreature`) | 0.310 ±0.055 | 4 / 54 / 42 |
| 32 sims, per-creature chains | 0.415 ±0.058 | 10 / 63 / 27 |
| 32 sims, attackers/blockers not searched | 0.515 ±0.043 | 11 / 81 / 8 |
| 100 sims, attackers/blockers not searched | 0.565 ±0.045 | 18 / 77 / 5 |

- Per-creature chains still mis-score combat (their "not attacking" candidate has no counterpart in the model's
  options). Leaving combat to the model works but search then adds only ~+0.05 over raw (about greedy's +0.015–0.045).
- Fix tried in round 3: `search.Options.SeqDecl` (`gorge-organic` `326d4c5205`, local): an attackers/blockers
  decision is searched one pick at a time as a single-choice point over the engine's offered options (attack with X …
  done), priors = those options' own logits: exactly the model's semantics.

**Round 3 (vs 051 raw, 100 pairs, seed 2032) — one pick at a time (`SeqDecl`):**

| Arm | Score | sweep / split / loss |
|---|---|---|
| 8 sims | **0.595 ±0.046** | 22 / 75 / 3 |
| 32 sims | **0.585 ±0.046** | 21 / 75 / 4 |
| 100 sims | **0.635 ±0.044** | 27 / 73 / 0 |

**Fixed.** Searching combat with the model's own one-pick semantics turns search from a large loss into a clear gain
at every budget. SeqDecl is now the organic search default (`3e09ac0b15`; `SearchDebug 64` restores the subset form).
Step A is being rerun with it (`organic/chain054a2.sh`, seed 2033): vs raw and vs g011 at 8/32 (200 pairs) and 100
sims (100 pairs), plus 051 raw vs g011 as the baseline.

- Two dirac/search unit tests (`TestMaxNOffIsBitIdentical`, `TestRootEvalUnsetMatchesBase`) fail in both gorge-up and
  gorge-organic without any of this lane's changes: pre-existing, not caused here.

### Step A rerun with the fix (051 final, seed 2033, 8 training decks, closed list everywhere)

Baseline, 051 **without** search (`organic/vsnet.py`, 300 pairs):

| 051 raw vs | Score | sweep / split / loss |
|---|---|---|
| g011 raw policy | 0.767 ±0.030 | 165 / 130 / 5 |
| g011 at 100 sims | 0.505 ±0.033 | 51 / 201 / 48 |

051 **with** search (`organic/searcheval.py`, one pick at a time):

| 051 + search | vs 051 raw | vs g011 at 100 sims | pairs |
|---|---|---|---|
| 8 sims | 0.578 ±0.032 [39, 153, 8] | **0.562 ±0.037** [42, 141, 17] | 200 |
| 32 sims | 0.600 ±0.032 [45, 150, 5] | **0.585 ±0.041** [54, 126, 20] | 200 |
| 100 sims | 0.620 ±0.044 [25, 74, 1] | **0.635 ±0.055** [33, 61, 6] | 100 |

- 051 alone (no search) is already level with g011 at 100 sims (0.505; 050 was 0.408): the policy improved a lot in 051.
- With search, the organic bot beats g011 at **equal search** (100 v 100: 0.635 ±0.055) and even with 8 sims against
  g011's 100 (0.562 ±0.037). Search adds +0.08 to +0.12 over raw, rising with sims.
- Fallbacks 0 in every arm. CPU for the rerun ≈ 1.5 CPU-h at nice 19 beside 055.
- Calibration: predicted 0.55 vs g011 at 100 sims → observed 0.635 (hit, above the point estimate); predicted > 0.60
  vs raw → 0.62 at 100 sims (hit).

## 6. Verdict
- **Step A: positive (diagnostic).** Plugged in with the model's own one-pick semantics, lookahead makes the organic
  bot clearly stronger than itself and stronger than g011 at equal search. At the 1 s/move deployment budget it is
  level with g011 (560 v 5,000 sims: 0.510 ± 0.052, 100 pairs; see the deployment check below).
- **Step B (training with search):** next after 055. Sims: 8 gets about 2/3 of the 100-sim gain at ~1/10 of the
  cost; 32 a little more. Plan: a short smoke at 16 and 32 sims to measure games/h with both seats searching, then
  pick (expected 16–32). Base model: 055's best if it beats 051 on held-out decks, else 051.

### Step B build and smoke (2026-12-06, 22:30–23:30 UTC, nice 19 beside 055)
- **Code:** `gorge-organic` `organic-local` `3981c6bb44` (record mode) + `organic/train_search.py`.
  - Go `Config.Record`: every real model-seat decision is handed back as a record row in the deciding player's
    redacted view. Searched decisions carry a policy target, the root's visit share spread onto the encoded options
    (Record 1). Mulligans, bottoms and decisions the search hands to the bot (land plays) carry none (Record 2: value
    target only). `Noise` (Dirichlet 0.3/0.25 on root priors), `SampleMoves` (a seat's first N searched decisions pick
    in proportion to visits, then the search's own choice), `SearchFlush` (cache cleared after each model update).
  - `TestRecordMode`: targets sum to 1 over the real options, zero past them; every record row passes the hidden-info
    check; 76% of decisions carry a target, 86% of those over several options.
  - Trainer: self-play with search on both seats, random pairs of the 28,366 train decks; loss = cross-entropy to the
    visit target (rows with one) + 0.5 × value MSE to the game result; replay window of the last 3 updates, each new
    row sampled ~2×; Adam lr 1e-4 (fresh moments). Evals: head to head vs the start model, both at the same sims, on
    held-out decks (primary, window of 5) + raw policy vs hbot (diagnostic).
- **Smoke (051 init, 2 updates each, 4 threads at nice 19 while 055 trains):**

| sims | batch | games/h | evals/game | searched share | model = search's choice | target entropy |
|---|---|---|---|---|---|---|
| 16 | 128 | 4,250 | 2,600 | 0.84 | 0.89 | 0.46 |
| 16 | 256 | 4,250 | 2,750 | 0.84 | 0.89 | 0.47 |
| 32 | 256 | 2,000 | 6,000 | 0.84 | 0.88 | 0.51 |

  - Learning signal: the search's most-visited move differs from the model's top move on ~11% of decisions; value
    target mean +0.08 to +0.19 per row (winners make more decisions); policy loss 0.74 → 0.65 over 2 updates.
  - Eval cost: 100 pairs head to head at 16 sims ≈ 5 min.
- **Where the time goes (16 sims, batch 256, 150 games):** network answers 70% (115 s), engine + search 30% (47 s);
  ~6,200 network rows/s on 4 CPU threads at nice 19. Acting on the GPU (MPS, shared with 055's training) was no
  faster (3,100 vs 3,300 games/h), so acting stays on the CPU. Alone on the machine with 8 threads, expect roughly
  6,000–8,000 games/h → ~40,000 games in a 6 h training phase.
- **Choice:** 16 sims (half the cost of 32; step A put 8→32 at only +0.02 vs raw). 300 games per update, eval every 10
  updates.
- **Launch (after 055's write-up picks the base):**
  ```
  organic/launch_search.sh 2026-12-06_054_organic-search organic/runs/054-stepB -- \
    --init <base>.pt --deck-pool draft-zero/data/gorge/pool.tsv \
    --sims 16 --batch 256 --games 300 --threads 8 --eval-every 10 --eval-pairs 100 --hours 7 --cpu-hours 45
  ```
  then the write-up evals: 300-pair window vs the start at 16 sims, vs g011 at 100 sims, and the 1 s/move check.
- **Launched 2026-12-07 00:35 UTC, beside 055** (the machine was mostly idle: load ~2 of 10 cores; user at 00:30:
  "feel free to extend anything that goes well until 0900"). Base = 055 checkpoint u110 (copied to
  `organic/runs/055-wide/stepB-start-u110.pt`): 055 beat 051 on held-out decks at every eval from u30 (window of 5
  evals 0.58, 500 pairs), so it is the better base by 055's own primary metric. `--threads 6 --hours 7`, so its
  write-up evals (300-pair window vs the start, vs g011 at 100 sims) finish before 09:00. The 1 s/move check waits.


### Step B1 — collapsed: the bot trained its own land drops away (00:35–04:37 UTC 2026-12-07)
- **What happened:** update 0 was healthy (vs start 0.475 ±0.038, raw vs hbot 0.62, model = search's choice 0.90).
  By update 9 games had stretched from 17 to 50 turns, the searched share of decisions fell 0.83 → 0.13, and from
  the update-10 eval on the bot lost every game: vs start 0/100 pairs at u10, u20, u30; raw vs hbot 0.01–0.015.
  Stopped by hand at u39 (4.03 wall-h, 7.78 CPU-h, 11,700 games).
- **Diagnosis** (`organic/behave.py`, 50 pairs vs hbot): land-drop rate 0.958 at u0 → **0.254** at u10, 0.287 at
  u30 (casting on curve when it could stayed ~0.9). The cause: dirac/search's priority candidates are pass, casts and
  activations, never land plays (doc.go; `LandSearch` is off), and a decision whose bot answer is a land play is not
  searched at all. So at every searched main-phase decision where a land drop was legal, the visit-share target put
  zero on the land, and nothing ever trained it up (when the land was the model's top choice the decision went
  unsearched: value target only). The same held for options cut by the 6-candidate limit. The land's probability
  fell every update until it was no longer the top choice, then the slide sped up.
- **Fix** (`gorge-organic` `50c93fc9f3` + `train_search.py`): Go marks encoded options that no candidate starts with
  as −1; training sets their target to the model's own (detached) probability and spreads the candidates' combined
  probability by visit share. The gradient then only moves probability among moves the search weighed. Logged:
  `covered` (model probability on the candidates, ~0.996), `raw_land_drop` at every eval; `--min-land-drop 0.85`
  stops the run if land drops fall again. TestRecordMode updated (615 targets, 311 uncovered options, PASS).
- **Lesson:** a search that never offers a move must not produce training targets that say "never play it".

### Step B2 — relaunch with the fix (04:41 UTC 2026-12-07)
```
ARM=stepB2 organic/launch_search.sh 2026-12-06_054_organic-search organic/runs/054-stepB2 -- \
  --init organic/runs/055-wide/stepB-start-u110.pt --deck-pool draft-zero/data/gorge/pool.tsv \
  --sims 16 --batch 256 --games 300 --threads 6 --eval-every 5 --eval-pairs 100 --hours 3.2 --cpu-hours 25
```
Smoke first (2 updates, 64 games): land drops 0.97 / 0.99, covered 0.996, model = search's choice 0.92.
3.2 h so its write-up finishes before the user's 09:00 check; eval every 5 updates to catch a collapse early.

### Step B2 — stopped at u5: the policy flattened (04:42–05:00 UTC)
- Land drops held (0.979 → 0.976) and vs start stayed level (0.490, 0.510 ±0.039), but over 5 updates the policy's
  entropy rose 0.47 → 0.72 with the target entropy in step (0.44 → 0.62), "model = search's choice" fell 0.90 → 0.85,
  value loss rose 0.41 → 0.48, and the raw policy vs hbot fell 0.64 → 0.53 (±0.055). B1 showed the same entropy rise
  before its land-drop collapse.
- Reading: with 16 simulations, the Dirichlet noise on root priors (0.3/0.25) buys noisy candidates a large share
  of the visits; the model learns that spread, its next priors are flatter, and the next targets flatter still.
- Change for B3: `--noise 0` (no root noise; exploration stays from the first 15 searched moves of each seat being
  sampled in proportion to visits). Everything else as B2.

### Step B3 — no root noise (05:01 UTC)
```
ARM=stepB3 organic/launch_search.sh 2026-12-06_054_organic-search organic/runs/054-stepB3 -- \
  --init organic/runs/055-wide/stepB-start-u110.pt --deck-pool draft-zero/data/gorge/pool.tsv \
  --sims 16 --noise 0 --batch 256 --games 300 --threads 6 --eval-every 5 --eval-pairs 100 --hours 3.2 --cpu-hours 25
```

- **Value check at u6** (the logged value loss rose 0.41 → 0.51 over 6 updates, as before B1's collapse): on one fixed set
  of 96 self-play games (16 sims, no noise, start model, 9,843 rows), value MSE vs the game result was start 0.456,
  u0 0.449, u5 0.465, 055 final 0.453 (correlation 0.73 for all). The value head is not degrading; the logged rise
  is the changing mix of training games. Script: scratchpad `vdiag.py` (one-off).

### Step B4 — 64 sims beside B3 (05:40 UTC)
- B3 at u10: vs start 0.480, 0.475, 0.475 (±0.03–0.04) at u0/u5/u10; raw vs hbot 0.69–0.725; land drops 0.987;
  but "model = search's choice" rose 0.96 → 0.98 and policy entropy fell 0.27 → 0.14: at 16 sims the search rarely
  overrules the model, so the learning signal is thin. Step A put the search's gain over raw at +0.06 (8 sims) to
  +0.12 (100 sims), so a bigger search should give more to learn per game.
- B4 tests that side by side (load was ~4 of 10 cores): same as B3 but 64 sims, 150 games per update.
```
ARM=stepB4 organic/launch_search.sh 2026-12-06_054_organic-search organic/runs/054-stepB4 -- \
  --init organic/runs/055-wide/stepB-start-u110.pt --deck-pool draft-zero/data/gorge/pool.tsv \
  --sims 64 --noise 0 --batch 150 --games 150 --threads 5 --eval-every 5 --eval-pairs 100 --hours 2.6 --cpu-hours 20
```
  Its evals are at 64 sims on both seats (vs start), so B3 and B4 are each judged at their own training sims.

### Step B3 — stopped at u15 (06:01 UTC): no gain at 16 sims
- vs start (16 sims both seats, held-out decks, 100 pairs, seed 2041): u0 0.480, u5 0.475, u10 0.475, u15 0.460
  (each ±0.03–0.04; pooled 0.472 ±0.018, below level). Raw vs hbot 0.72 → 0.685; land drops 0.986–0.988.
- Model = search's choice 0.96 → 0.98, policy entropy 0.27 → 0.12, target entropy 0.22 → 0.12: without noise the
  16-sim search mostly echoes the prior, so training sharpens the policy toward its own top move, and a sharper prior
  explores less in the next search. A slow loop toward a more single-minded bot, with no strength gain.
- 0.99 wall-h, ~4,800 games. Stopped by hand to give B4 the CPU (B3's launcher released the shared lock row; re-claimed
  for B4).

### Step B4 — result (05:40–08:16 UTC): level at 64 sims
- vs start (64 sims both seats, held-out decks, 100 pairs each, seed 2041): u0 0.520, u5 0.510, u10 0.480, u15 0.480,
  u20 0.490 (each ±0.03–0.04). **Window of 5: 0.496** (500 pairs, about ±0.017). Raw vs hbot 0.685–0.73; land drops
  0.98–0.99; policy entropy 0.30 → 0.22 (steadier than B3's 0.27 → 0.12); model = search's choice 0.95–0.96.
- ~22 updates, ~3,300 games, 2.6 wall-h, ~7 CPU-h; ~1,800–2,000 games/h alone with 5 threads.

## 7. Step B verdict
**discard at these settings.** Training on the lookahead's choices did not make the bot stronger at equal lookahead:

| attempt | sims | change | result vs start |
|---|---|---|---|
| B1 | 16 | first run | collapsed: land drops trained away (fault, fixed) |
| B2 | 16 | land fix | level (0.49, 0.51) but policy flattening from root noise; stopped at u5 |
| B3 | 16 | no root noise | 0.472 ±0.018 pooled over 4 evals (slightly worse; policy over-sharpening) |
| B4 | 64 | no root noise | **0.496** window of 5 (level) |

- Calibration: predicted window ≥ 0.60; observed 0.496 (miss).
- Why, as far as the logs show: the lookahead overrules the model on only 2–5% of moves, so a few thousand games
  carry little new information, and the start model already had 211k games of PPO behind it. The value head was
  checked (unchanged on fixed games), so the value target is not the fault.
- Faults fixed along the way (kept in the code): targets leave unconsidered moves alone (`-1` marks, `50c93fc9f3`);
  the land-drop guard; `--noise 0` is the better default at low sims.
- Not tried (ideas for a later run, none needs the user's OK): many more games per update and a longer horizon
  (AlphaZero-style gains need far more games than this night allowed); training only on the moves where search
  disagrees with the model; a mix of search targets and PPO; using search only at play time, which step A already
  shows is worth a lot.
- **Compute (step B, all attempts):** ~8.7 wall-h of runs (B1 4.0, B2 0.3, B3 1.0, B4 2.6, partly overlapping),
  ~20 CPU-h; ~22,000 games.

### Deployment check — organic + search vs g011 at equal time per move (pre-registered 2026-12-07 08:40 UTC)
- **Question:** at about 1 s per move (the deployment budget), is the organic bot with lookahead stronger than g011
  with lookahead? Step A showed it at equal sims (100 v 100: 0.635); g011 gets far more sims in the same time.
- **Timing** (quiet machine, load ~1.3, one game at a time, 2 pairs; scratch `t1s/`): organic 055 final with search
  120 / 473 / 1,257 ms per search at 100 / 400 / 1,000 sims (≈1.25 ms per sim); g011 at 5,000 sims 704 ms per
  decision (047 measured 934 ms). Equal time → **organic 560 sims v g011 5,000 sims** (~0.7 s per move each).
- **Bots:** `organic/runs/055-wide/final.pt` (the kept base; step B models were no stronger) with dirac/search, one
  pick at a time, cpuct 0.5; g011 at 5,000 sims, cpuct 0.5, RootLCB. Closed list on both sides. Held-out decks.
- **Command:** `organic/check1s.py organic/runs/055-wide --sims 560 --g011-sims 5000 --pairs 100 --chunk 20 --hours 4
  --seed 2034` via run_logged (arm `check1s`). Stop: 100 pairs or 4 wall-h, whichever first (finished chunks kept).
- **Predicted:** 0.58 (step A's +0.135 at 100 v 100 shrinks as both searches deepen; 047 put g011 5,000 v 100 at
  only 0.55). Reading: CI lower bound > 0.50 → the organic bot is the stronger 1 s player; upper < 0.50 → g011 is;
  else inconclusive at this pair count.
- **First attempt stalled (08:41–09:20):** in search mode every Go step waited for all 40 games, so each of our
  model's round trips (one per simulation, 560 per move) waited for whichever game was inside g011's 0.7 s search.
  It used 1.4 cores and finished no 20-pair chunk in 40 min. Fix: Go `OppAsync` (`gorge-organic` `8e849a0689`): a
  game whose g011 seat is thinking leaves the lockstep and rejoins once its move is made; it touches no shared
  buffer meanwhile (`TestOppAsync` under `-race`: every deal finishes naturally, no fallbacks). Sims are fixed, so
  the change affects speed, not the bots. Relaunched 09:21 as arm `check1s2` (same command, `opp_async` on):
  ~4.6 cores busy.

- **check1s2 result void (09:21–10:32): unfinished games were scored as draws.** It read 0.515 ± 0.048 over 100
  pairs [10 won both, 80 split, 10 lost both], but Go's counters show only 182 of the 200 games ended. Cause: with
  `OppAsync`, a Go step could return while every game it had resumed was inside g011's search, with no move for our
  model and no finished game. Python's eval loop reads that as "all deals over", stops, and scored each missing
  deal 0.5, which inflated splits. The Go test missed it because it checked Go's own done flags, not Python's exit
  rule. Fix (`gorge-organic` `80fc4f677f`): `SearchStep`/`SearchReset` keep resuming games that come back from the
  opponent's search until one has a row for the caller or every game is done; `TestOppAsync` now drives with the
  caller's exit rule (PASS under `-race`, 8/8 natural). Python guard (`9de7ffd`): every eval now raises if a deal
  reports no end, instead of scoring it a draw. Only this run used `OppAsync`, so no earlier result is affected.
  Smoke after the fix: 8 pairs, 16/16 games ended naturally. Faulty output kept as
  `organic/runs/055-wide/check1s2_bugged*`. The missing games can't be traced to their deals, so the whole match
  is rerun with the same command and seed: arm `check1s3`, 10:40 UTC.

- **Result (check1s3, 10:40–12:00 UTC):** a3 (055 final) + search at 560 sims vs g011 at 5,000 sims, about 0.7 s per
  move each, 100 seat-swapped pairs on held-out decks, seed 2034:
  **0.510 ± 0.052** [15 won both, 72 split, 13 lost both]. All 200 games ended naturally; 0 fallbacks for our
  bot, 1 for g011. By batch of 20 pairs: 0.475, 0.400, 0.550, 0.550, 0.575. 1.34 wall-h, 7.3 CPU-h, 14,267 of our
  searches and 12,536 g011 decisions.
- **Reading (pre-registered rule): inconclusive, level.** The CI spans 0.50, so neither bot is shown stronger at
  the deployment budget. The INDEX prediction (0.50) hit; the 08:40 re-prediction (0.58) missed: step A's +0.135 at
  100 v 100 sims is used up as both searches deepen. g011 gets about 9× the sims per move at equal time (its network
  is smaller and faster), which roughly cancels a3's better judgement per sim.
- **What it means:** a3 + search, learned only from its own games with no heuristic or human data, plays level
  with g011 at 1 s per move on decks neither trained on. It is not stronger, so g011 stays the crowned-bot record (AGENTS.md: until an a-line bot is promoted at 1 s). 72 of
  100 pairs were split (each bot won the same deal from the same seat), so the deal decides most games at this
  level; a gap of a few points needs 300+ pairs to show.
- **What would tip it:** a faster a-line model at equal judgement (more sims in 1 s), or the training-side gains
  proposed in the roadmap ("does search help training?").

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-06 19:40 UTC: arm stepA started (pid 97057): draft-zero/.venv/bin/python organic/chain054a.py
- 2026-12-06 20:35 UTC: arm stepA exited 0 after 0.91 wall-h
- 2026-12-06 20:35 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-06 21:22 UTC: arm stepA2 started (pid 233): organic/chain054a2.sh
- 2026-12-06 22:17 UTC: arm stepA2 exited 0 after 0.92 wall-h
- 2026-12-06 22:17 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-07 00:34 UTC: arm stepB started (pid 9120): nice -n 5 draft-zero/.venv/bin/python organic/train_search.py --run organic/runs/054-stepB --init organic/runs/055-wide/stepB-start-u110.pt --deck-pool draft-zero/data/gorge/pool.tsv --sims 16 --batch 256 --games 300 --threads 6 --eval-every 10 --eval-pairs 100 --hours 7 --cpu-hours 45
- 2026-12-07 04:37 UTC: arm stepB stopped by hand after 4.03 wall-h, 39 updates (collapsed: 0/100 vs start from u10; land drops 0.96 -> 0.25). The stop also killed run_logged (pkill matched its command line), so this line is written by hand.
- 2026-12-07 04:42 UTC: arm stepB2 started (pid 20068): nice -n 5 draft-zero/.venv/bin/python organic/train_search.py --run organic/runs/054-stepB2 --init organic/runs/055-wide/stepB-start-u110.pt --deck-pool draft-zero/data/gorge/pool.tsv --sims 16 --batch 256 --games 300 --threads 6 --eval-every 5 --eval-pairs 100 --hours 3.2 --cpu-hours 25
- 2026-12-07 05:00 UTC: arm stepB2 exited 143 after 0.29 wall-h
- 2026-12-07 05:00 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-07 05:01 UTC: arm stepB3 started (pid 21016): nice -n 5 draft-zero/.venv/bin/python organic/train_search.py --run organic/runs/054-stepB3 --init organic/runs/055-wide/stepB-start-u110.pt --deck-pool draft-zero/data/gorge/pool.tsv --sims 16 --noise 0 --batch 256 --games 300 --threads 6 --eval-every 5 --eval-pairs 100 --hours 3.2 --cpu-hours 25
- 2026-12-07 05:39 UTC: arm stepB4 started (pid 22992): nice -n 5 draft-zero/.venv/bin/python organic/train_search.py --run organic/runs/054-stepB4 --init organic/runs/055-wide/stepB-start-u110.pt --deck-pool draft-zero/data/gorge/pool.tsv --sims 64 --noise 0 --batch 150 --games 150 --threads 5 --eval-every 5 --eval-pairs 100 --hours 2.6 --cpu-hours 20
- 2026-12-07 06:01 UTC: arm stepB3 exited 143 after 0.99 wall-h
- 2026-12-07 08:16 UTC: arm stepB4 exited 0 after 2.61 wall-h
- 2026-12-07 08:16 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-07 08:45 UTC: arm check1s started (pid 28075): nice -n 5 draft-zero/.venv/bin/python organic/check1s.py organic/runs/055-wide --sims 560 --g011-sims 5000 --pairs 100 --chunk 20 --hours 4 --seed 2034 --threads 4
- 2026-12-07 09:20 UTC: arm check1s exited 143 after 0.57 wall-h
- 2026-12-07 09:20 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-07 09:20 UTC: arm check1s2 started (pid 29731): nice -n 5 draft-zero/.venv/bin/python organic/check1s.py organic/runs/055-wide --sims 560 --g011-sims 5000 --pairs 100 --chunk 20 --hours 4 --seed 2034 --threads 4
- 2026-12-07 10:32 UTC: arm check1s2 exited 0 after 1.19 wall-h
- 2026-12-07 10:32 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-07 10:39 UTC: arm check1s3 started (pid 33329): nice -n 5 draft-zero/.venv/bin/python organic/check1s.py organic/runs/055-wide --sims 560 --g011-sims 5000 --pairs 100 --chunk 20 --hours 4 --seed 2034 --threads 4
- 2026-12-07 12:00 UTC: arm check1s3 exited 0 after 1.33 wall-h
- 2026-12-07 12:00 UTC: last arm exited: INDEX status set to needs-writeup
