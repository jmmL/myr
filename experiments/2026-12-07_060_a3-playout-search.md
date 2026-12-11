---
id: 2026-12-07_060_a3-playout-search
date: 2026-12-07
agent: Claude
lane: search-az
status: keep
branch_or_commit: "gorge-organic organic-local @ fb91edf755 (play-outs), 265a2683dd (stage 2-3 library), 81d404433d (arena); top repo main (organic/playout_eval.py)"
seed: 2034
budget_wall_h: 8.00
budget_cpu_h: 50.00  # spent ~102 (stage 3 past budget with the user's go-ahead, 2026-12-07 23:40 UTC)
games: 2200
records: 0
artifacts: organic/runs/060-playout/
---

# 060: play-out search for a3 (Ataraxos-style), against a3's tree search at about 1 s per move

Source: search review [SEARCH_REVIEW_2026-12-07.md](SEARCH_REVIEW_2026-12-07.md) §4, and the user's feedback of
2026-12-07 on its summary (quoted where it shaped the design).

## 0. What is being built, in plain words

Two searches for the same model, a3:

- **Tree search** (what a3 + search uses today, `dirac/search`): an AlphaZero-style tree. At each decision it weighs
  at most 6 moves (a3's top choice plus the 5 others a3 rates highest), never weighs land plays, imagines an opponent
  who picks whatever is worst for us in worlds that all hold our real hand, looks about half a turn ahead at 100
  simulations, and plays the most-visited move.
- **Play-out search** (new, after Ataraxos, arXiv 2511.07312; some details from summaries, not a line-by-line read
  of the paper): for every legal move at a decision, play many short games forward from it. Each play-out deals a
  guessed world (our library order, the opponent's hand and library), makes the move, then lets a3 play **both
  sides**, each from its own view only, until a depth limit; a3's win-chance estimate scores where it stops (the
  real result if the game ends). The move's score is its average. The final choice is a3's own move odds, nudged
  towards the better-scoring moves by a controlled amount (the "anchor"), so the search can only overrule a3 when
  the play-outs clearly say so.

Nothing hand-written decides a move in either side of a play-out: a3 proposes, plays and scores everything.

## 1. Pre-Stated Hypothesis & Expected Delta

- **Hypothesis:** at equal thinking time (about 1 s per move, AGENTS.md §2.5), a3 + play-out search beats a3 + tree
  search, because it removes four limits of the tree search the review found:
  1. **Land plays are weighed.** The user (2026-12-07): "this is often a strategic decision at higher level plays."
     Today a land play is never searched: when a3's answer is a land, the drop is made unsearched and first, so the
     search never weighs *which* land, *holding* a land, or casting an instant *before* dropping it.
     (`dirac/search` has an off-by-default `LandSearch`/`LandPick`; a3 + search never turned it on.) Play-out search
     treats a land play as one more legal move.
  2. **Every legal move is weighed**, not a3's top 6. The user: "how are these six chosen? I do get that within
     simple sets like FDN you often won't have that many choices." FDN decisions are mostly small, so the cap
     rarely fires, but when it does it cuts exactly the moves a3 underrates, which are the ones search exists to
     find. A cap stays only as a safety limit on very large decisions (see §2); its firing rate is reported.
  3. **The imagined opponent no longer sees our hand.** In the tree, every opponent node picks the worst move for us
     averaged over worlds that all hold our real hand. In a play-out the opponent is a3 reading the opponent's own
     view of that world: its (guessed) hand and the public cards, never ours.
  4. **The search is anchored to a3.** Unanchored, Ataraxos's search played below its raw network; our tree overrode
     a2's combat with moves the model never meant (054). Here the anchor strength is a measured setting.
  It also looks further: a play-out runs to the end of the opponent's next turn (about 1.5 turns), against the
  tree's ~0.64 turns at 100 simulations (057 depth census).
- **Expected delta (primary):** a3 + play-out search vs a3 + tree search, equal time ≈ 1 s/move, held-out decks:
  **0.55** (copied to INDEX `predicted`).
- **Deployment mode:** search, at about 1 s per move (the deployment budget). The verdict is decided there.
- **Single variable changed:** the search algorithm (play-out search vs tree search). Same model (a3,
  `organic/runs/055-wide/final.pt`), same decks, same deals, same per-move time.

### On the user's other two points

- **"Are we reintroducing the bad heuristic that tainted the g line?"** Checked in code (2026-12-07): no, for a3
  today and in this design. g011's bot hands the unsearched decisions, and every decision inside its imagined
  futures, to `hbot`, the hand-written player in `dirac/search/hbot`. a3 + search builds its searcher with a3 as
  evaluator, prior **and** bot (`gorge-organic/organic/search.go`, `NewSearcher(opts, ev, ev)`; `Pick` = a3's top
  choice), uses a3's value head at every leaf (no `HeuristicLeaf`), and `hbot` appears in `gorge-organic/organic/`
  only for the g011 opponent and the `OppHBot` training opponent. The candidate lists (e.g. "none / all-in / each
  attacker toggled") are fixed menus, not decisions, and play-out search drops them. One automatic rule remains
  in both: dirac pays mana costs itself (which lands to tap). That is a rules-engine convenience, not
  strategy, but it can matter (e.g. leaving the right colour open); noted as a known leftover, not tested here.
  The 060 code must keep that true: no `hbot`, `Heuristic` or `HeuristicLeaf` reachable from an a3 seat (a test
  checks it).
- **"[The opponent's real hand] gets more valuable with a better naive player."** Agreed, and this experiment
  measures it for the new search: the clairvoyant diagnostic (arm D below) gives play-outs the opponent's real hand.
  In the tree search it was worth nothing (057: 0.505 ± 0.047), partly because the tree's opponent is not driven by
  its hand at all. In play-outs the opponent's hand decides what the opponent actually plays, so the guessed hand
  should start to matter. If D shows a real gain, that is the case for wiring the 056 guesser into play-outs (a
  separate, later experiment).

## 2. Design

**Decisions searched.** Every a3 decision with two or more legal options, including land plays, combat
(declarations one pick at a time, as `SeqDecl` already does for a3), targets and choices. Not searched: mulligans
and bottoming (a3 raw, as today), and forced single-option decisions.

**Play-out.** For candidate move `a` at our decision:
1. Deal a world from what we can see: our own library order, and the opponent's hand and library from the
   closed deck list (colour-matched, as the tree search's belief).
2. Apply `a`.
3. Every following decision of either player is a3 **sampled** from its move odds (temperature 1), encoded from
   **that player's own redacted view** of the world (the same encoder as live play).
4. Stop at the end of the opponent's next turn, or at a decision cap (40 decisions per play-out), or at game end.
5. Score: the real result if the game ended, else a3's value head from our view.

**Common deals.** Play-out `k` uses the same dealt world and random seed for every candidate, so differences
between moves are not drowned by differences between deals.

**Choice (the anchor).** With `p(a)` a3's move odds and `Q(a)` the mean play-out score in [0, 1]:
`p'(a) ∝ p(a) · exp(Q(a) / τ)`. This is the exact answer to "maximise expected score minus τ times the
distance (KL) from a3's odds" for one decision, the update Ataraxos makes. Play the move with the highest `p'`.
`τ` large → a3 raw; `τ` → 0 → pure "best average play-out". Default τ set in stage 1.

**Budget split.** Equal play-outs per candidate (`n` each). The safety cap: if a decision has more than 16
options, keep a3's top 16 by prior (reported; expected rare in FDN). `n` and the depth are set from the stage 0
timing so a typical decision takes about 1 s on one core.

**Batching.** All play-outs of a decision step together; each step is one batched a3 forward pass in torch (not
one Python–Go round trip per simulation as the tree bridge does, 1.25 ms/sim in 054).

## 3. Stages, arms and stopping rules

| Stage | Arm | Bot A | Bot B | Pairs | Purpose |
|---|---|---|---|---:|---|
| 0 | smoke | none | none | 0 | build, tests, timing; print the smoke quantities below |
| 1 | S-τ (×3) | a3 + play-out search, fixed n, τ ∈ {0.02, 0.1, 0.5} | a3 raw | 100 each | does it help at all; anchor strength |
| 1 | D (diagnostic) | as best S-τ but play-outs deal the opponent's **real** hand | same bot with the closed list | 100 | value of knowing the hand (never deployable) |
| 2 | **P (primary)** | a3 + play-out search, best τ, ≈1 s/move | a3 + tree search at its ≈1 s setting (560 sims per 059, or 059's update) | 300 | the decision |
| 3 | G (secondary) | stage 2's bot A | g011 at its 1 s setting (`--equal-time`) | 300 | crowned-bot check; only if P > 0.5 with CI clear |

All on held-out decks, seed 2034 (the deals of 054's 1 s check, 058 and 059), seat-swapped pairs.

**Stopping rules.**
- Stage 1: if no S-τ arm beats a3 raw (score ≤ 0.5), stop: the search is broken or a3's own play-outs are too
  weak to guide it. Debug before any stage 2 CPU is spent.
- Stage 2 runs only if stage 0 shows ≤ 1.2 s mean per searched move at the chosen `n` and depth.
- CPU cap 50 CPU-h across all stages; wall cap 8 h of evaluation.

**Pre-launch smoke (stage 0) prints:** options per searched decision (distribution) and how often the 16-cap
fires; play-outs per candidate; decisions per play-out and how often the depth cap vs turn end vs game end stops
it; ms per searched move; Q spread across candidates (max − min); the share of decisions where the search's pick
differs from a3's top choice, split into land plays, combat, casts and other.

## 4. Setup & Reproducibility

- **Code (to build):** `gorge-organic/organic/playout.go` (play-out runner on the existing slot/encoder machinery,
  batched rows across play-outs), a `--playout` mode in `organic/check1s.py` (or a sibling script), Go tests:
  play-outs with the same seed are identical; every a3 encoding inside a play-out passes the redacted-view
  check; no `hbot`/`Heuristic`/`HeuristicLeaf` is reachable from an a3 seat.
- **Commands:** written at launch; every arm through `experiments/run_logged.sh 2026-12-07_060_a3-playout-search
  <arm> -- ...`.
- **Hidden-information check:** required PASS before stage 1 (test above). Arm D is clairvoyant by design and is a
  measurement only, never a candidate bot.
- **Locks:** `track-organic` is ACTIVE for 059 (scope `organic/`, `gorge-organic/organic/`). Building starts when
  it is released or by arrangement with its owner; the evals need a CPU lock of their own.

## 4b. Build notes (2026-12-07, stage 0)

- **Code:** `gorge-organic/organic/playout.go` (+ `playout_test.go`), wiring in `organic/env.go` / `organic/search.go`
  (Config `playout*`, extra batch rows per game, `Po*` counters), `gorge-organic/dirac/search/dealworld.go`
  (exports the tree search's own world deal, `DealWorld` / `RedealSeed`), `organic/playout_eval.py` (the runner,
  with `--timing` for single-game ms per move). Library: `organic/liborganic.dylib` rebuilt 13:13 UTC (new file;
  061, running beside it, keeps the copy it loaded).
- **Stop rule as built:** a play-out stops when the turn counter reaches the decision's turn + 2 (on our turn:
  through the opponent's next turn; on theirs: through our next turn), after 40 a3 decisions, or at game end.
  Decisions with one legal option are played without asking a3.
- **Library searches:** a pick of a card from our library (fetching a land, etc.) is matched by card name in each
  dealt world, because the deal re-shuffles our library. Before this fix 2.3% of play-outs could not make their move.
- **Tests (Go, `go test ./organic/ -run TestPlayout`):** whole games run; every position encoded (real and imagined,
  both seats, 18k+) passes the redacted-view check; land plays are searched; same inputs give the same games
  (raw seat greedy so slot assignment cannot matter); the clairvoyant arm runs; `playout.go` names no hand-written
  player (`hbot`, `Heuristic`, `HeuristicLeaf`) and its dealer's bot and evaluator are a3. **PASS.**
  Pre-existing, unrelated failures seen on the unmodified code too: `TestRecordMode` (organic) and
  `TestRootEval*` (dirac/search).
- **Smoke (1 pair vs a3 raw, 2 play-outs per candidate, niced beside 061, not a timing):** 3.2 candidates per
  decision, cap fired 1 in 182; 13.7 a3 decisions per play-out; stops 94% turn limit, 0.5% depth, 5.5% game end;
  0 unmatched moves; ~37 ms per decision at this budget. Timing for the ~1 s setting waits for 061 to finish.

## 4c. Stage 2 setup: equal time (2026-12-07, ~17:30 UTC) and status

- **Opponent:** a3 + tree search, **1 tree at 560 sims** (the pre-registered choice). The 8-tree root-parallel tree
  search from 062 was considered: at 1,750 sims it is equal time to 1 tree at 560, but its partial results (the 062
  session, same held-out deals) do not support it: vs 1 tree @560 0.44 over 25 pairs [0, 22, 3]; vs g011 @5,000 0.46
  over 50 pairs, where 1 tree scored 0.510 (054). So it is not the stronger a3 tree bot at the 1 s budget.
- **Equal-time measurement:** the same 2 pairs (4 games, seed 2034), one game at a time, run side by side so both see
  the same machine load (062's arm B was running). Total thinking-plus-play wall for the 4 games:
  a3 + tree search 1 x 560: **554.6 s** (`timing_tree_1x560.out`); a3 + play-out search, 144 per candidate, τ 0.02,
  256 rows: **533.7 s** (`timing_po144_b_timing.jsonl`). Earlier, against 8 trees @1,750: 600.6 s vs 583.8 s.
  Matched on total wall per game (the two tools count "searched decisions" differently, so per-move figures are not
  comparable); under this load both are ~2.3x slower than on a quiet machine (1 tree @560 was 650 ms per searched
  decision quiet, 1,499 ms here).
- **Stage 2 command (not started; the user asked to stop here):**
  `ORGANIC_LIB=organic/runs/060-playout/liborganic-060s2.dylib experiments/run_logged.sh 2026-12-07_060_a3-playout-search P --
  nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs tree
  --opp-sims 560 --pairs 300 --chunk 25 --hours 7 --threads 4 --tag s2_po144_tau0.02_vs_tree560`
  (check memory on the first chunk: 50 games x 129 rows). Library `liborganic-060s2.dylib` (sha1 9a3ff09374d0,
  gorge-organic organic-local @ 265a2683dd: rootpar merged + `opp_root_par`).
- **Status:** stage 2 ran from 17:35 UTC (command above, split into three pair ranges, `--threads 3`); stage 3 from
  23:37 UTC. All stages done 2026-12-08 08:45 UTC; lock released.

## 5. Compute Budget & Throughput

| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | ~17 elapsed (stage 1 2.1, stage 2 7.6, stage 3 9.1, stages 2 and 3 overlapping 1.5 h) | budget 8; stage 3 past it with the user's go-ahead |
| CPU time (h) | ~102 (stage 1 7.2, stage 2 33.8, stage 3 61.1; in-process user+sys) | cap 50, exceeded by stage 3 (approved) |
| Games | 2,200 (stage 1 1,000, stage 2 600, stage 3 600), all natural ends | as planned |
| Decisions / records | play-out searched decisions: ~72k stage 1, 43.6k stage 2, 44.0k stage 3; 0 records (eval only) | |
| Throughput | stage 2-3: ~19M play-outs per 600 games, 14 a3 decisions each | per-move time in batched runs is not meaningful (each move waits for the whole batch); equal time was set by the side-by-side timing in §4c |
| Stalls / errors | 0 fallbacks, 0 truncations, 0 draws; unmatched moves in a dealt world 0.025% of play-outs | duplicate stage 3 range stopped (run log) |

## 6. Game-Play Evaluation Results

| Checkpoint | Opponent | Mode / Equal-Time | Split & Seed | Pairs | Paired Score (± 95% CI) | Breakdown |
|---|---|---|---|---:|---|---|
| a3 + play-out search, 16 per move, τ 0.02 | a3 raw (sampled) | fixed play-outs, not timed | held-out, 2034 | 100 | **0.725 ± 0.051** | [46, 53, 1] |
| a3 + play-out search, 16 per move, τ 0.1 | a3 raw (sampled) | fixed play-outs, not timed | held-out, 2034 | 100 | 0.635 ± 0.050 | [30, 67, 3] |
| a3 + play-out search, 16 per move, τ 0.5 | a3 raw (sampled) | fixed play-outs, not timed | held-out, 2034 | 100 | 0.515 ± 0.041 | [10, 83, 7] |
| a3 + play-out search, 16 per move, τ 0 (best Q) | a3 raw (sampled) | fixed play-outs, not timed | held-out, 2034 | 100 | 0.720 ± 0.053 | [46, 52, 2] |
| D: τ 0.02 with the opponent's **real** hand in play-outs (diagnostic) | a3 raw (sampled) | fixed play-outs, not timed | held-out, 2034 | 100 | 0.755 ± 0.049 | [51, 49, 0] |
| **P (primary): a3 + play-out search, 144 per candidate, τ 0.02** | **a3 + tree search, 1 tree @560 sims** | **equal time** (534 s vs 555 s for the same 4 games, same load) | held-out, 2034 | **300** | **0.550 ± 0.024** | [43, 244, 13] |
| **Stage 3: the same bot** | **g011 @5,000 sims** (the crowned bot, about 1 s per move, 047) | the 1 s budget (play-out search ≈ a3 tree @560, ~0.65 s quiet; g011 @5,000 ≈ 1 s) | held-out, 2034 | **300** | **0.545 ± 0.033** | [64, 199, 37] |

Stage 1 (2026-12-07, finished ~15:40 UTC, beside 062): every anchor strength is at or above a3 raw, so the stop rule
does not fire. The less the choice is held to a3's odds, the stronger: τ 0.02 > 0.1 > 0.5. For scale, a3 + tree search
at 100 sims scored about 0.59 against g011 at 100 (058); the comparison that decides is stage 2. Added after this
result (not pre-registered, logged here): τ 0 (best average play-out, a3's odds only break ties) and arm D
(clairvoyant) at τ 0.02, both 100 pairs on the same deals.

Per arm (τ 0.02 / 0.1 / 0.5): overrule share of a3's top choice by decision type [land, combat, cast, other] =
[6.8, 7.8, 3.2, 11.4]% / [2.7, 3.1, 0.9, 5.8]% / [1.5, 1.2, 0.2, 4.2]%; 3.1-3.2 candidates per decision, the
16-cap fired in 40-47 of ~14,400 decisions; 13.8-14.3 a3 decisions per play-out; stops 83% turn limit, 2% depth,
15% game end; mean best-minus-worst candidate score 0.07; moves unmatched in a dealt world 0.03-0.05% of
play-outs; no draws or truncations. Each arm 1.2-1.3 wall-h, 1.6-1.7 CPU-h (non-timed, beside 062).

Added arms (16:16 UTC): **τ 0** plays as well as τ 0.02 (0.720 vs 0.725) but overrules a3's top choice far more often
([49.5, 21.1, 18.9, 32.7]% vs [6.8, 7.8, 3.2, 11.4]%): with no anchor, near-ties between play-out averages decide.
**Stage 2 uses τ 0.02** (same strength, overrules only where the play-outs clearly disagree). **D (clairvoyant)**:
0.755 vs 0.725 on the same deals, +0.03, inside the noise (the per-chunk records hold totals only, so no per-deal
pairing; the two arms' CIs are ±0.05 each). Knowing the opponent's real hand is worth little to play-out search too
at a3's level, as 057 found for the tree search. That does not support wiring the 056 guesser in yet.
τ 0: 0.66 wall-h, 0.98 CPU-h; D: 0.87 wall-h, 1.28 CPU-h.

Stage 2 (P, 2026-12-07 17:36 to 2026-12-08 ~01:00 UTC; 300 pairs in three ranges 0-100 / 100-200 / 200-300, 12
batches of 25): batch scores 0.52, 0.56, 0.50, 0.54 | 0.60, 0.50, 0.60, 0.50 | 0.58, 0.58, 0.56, 0.56; no batch
below 0.50. 600 natural game ends, no draws, truncations or fallbacks. Play-out side: 3.06 candidates per decision,
16-cap in 89 decisions, 19.3M play-outs (14.2 a3 decisions each; stops 84% turn limit, 2% depth, 14% game end),
unmatched moves 0.025%; overrules of a3's top choice [land, combat, cast, other] = [11.0, 9.1, 2.7, 12.1]% of
decisions. Tree side: 20.4M simulations. Compute 33.8 CPU-h (in-process user+sys), 19.6 h summed over the three
processes (~7.3 wall-h; the last batch slowed when stage 3 started beside it).

Stage 3 (2026-12-07 23:37 to 2026-12-08 08:45 UTC; 12 batches of 25 pairs over five processes, deduplicated by pair
range, see run log): batch scores in pair order 0.50, 0.58, 0.62, 0.56 | 0.54, 0.52, 0.56, 0.46 | 0.54, 0.66, 0.48, 0.52;
327 of 600 games won; lower end of the 95% interval 0.513. 600 natural ends, no draws, truncations or fallbacks.
Play-out side: 44,041 searched decisions, 19.0M play-outs, 269M a3 decisions inside them, unmatched moves 0.026%, 16-cap
in 29 decisions; overrules of a3's top choice [land, combat, cast, other] = [8.8, 7.6, 2.6, 10.1]%. 61.1 CPU-h, 31.3 h
summed over the processes. The opponent ran at g011's own 5,000 sims through dirac/search (out of the lockstep, as 061).

Play-out search spends about the same time per game as a3 + tree search at 560 (§4c), which is about 0.65 s per searched
decision on a quiet machine; g011 at 5,000 is about 1 s (047). So in stage 3 play-out search had, if anything, less
time than g011: the comparison is at or under the 1 s budget, not over it.

## 7. Diagnostics & Mechanism Findings *(diagnostic only — never used for selection)*

- **Smoke quantities at the stage 2-3 setting:** 3.06 candidates per decision (cap 16 hit in ~0.1%), 14.2 a3 decisions
  per play-out, stops 84% at the 2-turn limit, 2% at depth 40, 14% at game end; mean best-minus-worst candidate score
  0.078 (stage 3).
- **Where it overrules a3** (share of decisions of each type where the pick is not a3's top choice; stage 2 / stage 3):
  land plays 11.0 / 8.8%, combat 9.1 / 7.6%, casting 2.7 / 2.6%, other 12.1 / 10.1%. Land decisions are 10% of searched
  decisions. Which land, or holding it, now gets searched (the user's point 1), and that is where play-out search
  most often disagrees with a3. These rates are descriptive only (no fixed behaviour targets).
- **Arm D (the opponent's real hand in play-outs):** +0.03 over the closed list (0.755 vs 0.725), inside the noise. As
  for tree search (057), knowing the opponent's hand is worth little at a3's level; the 056 guesser is not the
  bottleneck yet.
- **No hand-written heuristic:** `TestPlayoutNoHeuristic` (source scan + the dealer's bot and evaluator are the model);
  every encoded play-out position passed the hidden-information check (`TestPlayout`, `TestPlayoutVsRootPar`).
- **The anchor τ:** strong anchoring to a3's odds (τ 0.02) and none (τ 0) score the same against a3 raw (0.725 / 0.720),
  but τ 0 overrules 2-7x more often; τ 0.5 throws most of the gain away (0.515).

## 8. Verdict & Follow-Up

- **Verdict: keep, and promoted.** a3 + play-out search beat a3 + tree search at equal time (0.550 ± 0.024, 300 pairs;
  predicted 0.55) and then the crowned bot g011 at 5,000 sims (0.545 ± 0.033, 300 pairs). It is the new crowned bot:
  [CROWNED_BOT.md](../CROWNED_BOT.md), `a3-po` in `play/play-aline.sh` (play-out rows answered by a3's Go export, 069;
  gorge-organic 81d404433d). Checked by hand in the browser (2026-12-08 08:40 UTC): the bot mulligans, plays lands and
  casts creatures; a full self-play smoke game had no fallbacks at 0.76 s per searched decision on the busy machine.
  The first a-line bot to beat g011 at the 1 s budget, with no hand-written heuristic anywhere in its search.
- **If P wins:** stage 3 against g011; if that also wins at 1 s, promote it as the crowned bot (record + browser
  arena check, AGENTS.md §2.5). Then consider using play-out search to make a4's training targets (Ataraxos uses
  search at play time only; that would be a separate experiment).
- **Next, from this result:** (a) 065: with a3 in Go, more play-outs per candidate fit in the same second (069 measured
  play-out search 2.5x faster in wall time); (b) a4 trained toward play-out search's choices (separate registration);
  (c) an arena entry that reads CROWNED_BOT.md instead of a fixed list (EXPERIMENT_LOG.md §6).
- **If D shows a real gain:** wire the 056 guesser into the play-out deal (separate experiment).
- **If P loses:** report where play-out search's picks differ from tree search's, and whether depth or the
  number of play-outs is the limit.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-07 14:09 UTC: arm S0.5 started (pid 43410): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 16 --rows 64 --tau 0.5 --vs raw --pairs 100 --chunk 25 --hours 3 --threads 2 --tag s1_po16_tau0.5_vsraw
- 2026-12-07 14:09 UTC: arm S0.1 started (pid 43409): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 16 --rows 64 --tau 0.1 --vs raw --pairs 100 --chunk 25 --hours 3 --threads 2 --tag s1_po16_tau0.1_vsraw
- 2026-12-07 14:09 UTC: arm S0.02 started (pid 43408): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 16 --rows 64 --tau 0.02 --vs raw --pairs 100 --chunk 25 --hours 3 --threads 2 --tag s1_po16_tau0.02_vsraw
- 2026-12-07 15:23 UTC: arm S0.1 exited 0 after 1.23 wall-h
- 2026-12-07 15:24 UTC: arm D started (pid 50379): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 16 --rows 64 --tau 0.02 --clairvoyant --vs raw --pairs 100 --chunk 25 --hours 3 --threads 2 --tag s1_po16_tau0.02_vsraw_clair
- 2026-12-07 15:25 UTC: arm S0.5 exited 0 after 1.27 wall-h
- 2026-12-07 15:26 UTC: arm S0 started (pid 50602): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 16 --rows 64 --tau 0 --vs raw --pairs 100 --chunk 25 --hours 3 --threads 2 --tag s1_po16_tau0_vsraw
- 2026-12-07 15:27 UTC: arm S0.02 exited 0 after 1.30 wall-h
- 2026-12-07 16:05 UTC: arm S0 exited 0 after 0.65 wall-h
- 2026-12-07 16:16 UTC: arm D exited 0 after 0.86 wall-h
- 2026-12-07 16:16 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-07 17:34 UTC: arm P started (pid 59847): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs tree --opp-sims 560 --pairs 300 --start-pair 200 300 c --end-pair --chunk 25 --hours 7 --threads 3 --tag s2_po144_tau0.02_vs_tree560_
- 2026-12-07 17:34 UTC: arm P started (pid 59845): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs tree --opp-sims 560 --pairs 300 --start-pair 0 100 a --end-pair --chunk 25 --hours 7 --threads 3 --tag s2_po144_tau0.02_vs_tree560_
- 2026-12-07 17:34 UTC: arm P started (pid 59846): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs tree --opp-sims 560 --pairs 300 --start-pair 100 200 b --end-pair --chunk 25 --hours 7 --threads 3 --tag s2_po144_tau0.02_vs_tree560_
- 2026-12-07 17:34 UTC: arm P exited 2 after 0.00 wall-h
- 2026-12-07 17:34 UTC: arm P exited 2 after 0.00 wall-h
- 2026-12-07 17:34 UTC: arm P exited 2 after 0.00 wall-h
- 2026-12-07 17:34 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-07 17:34 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-07 17:34 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-07 17:35 UTC: arm Pc started (pid 60069): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs tree --opp-sims 560 --pairs 300 --start-pair 200 --end-pair 300 --chunk 25 --hours 7 --threads 3 --tag s2_po144_tau0.02_vs_tree560_c
- 2026-12-07 17:35 UTC: arm Pa started (pid 60067): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs tree --opp-sims 560 --pairs 300 --start-pair 0 --end-pair 100 --chunk 25 --hours 7 --threads 3 --tag s2_po144_tau0.02_vs_tree560_a
- 2026-12-07 17:35 UTC: arm Pb started (pid 60068): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs tree --opp-sims 560 --pairs 300 --start-pair 100 --end-pair 200 --chunk 25 --hours 7 --threads 3 --tag s2_po144_tau0.02_vs_tree560_b
- 2026-12-07 23:33 UTC: chain_060_s3.sh started (user's go-ahead 23:40 UTC): waits for stage 2, starts stage 3 vs g011 @5,000 (3 x 100 pairs) only if stage 2 pooled score clears 0.5 with 95% CI; stage 3 takes 060 past its 8 wall-h eval budget, approved by the user
- 2026-12-07 23:34 UTC: arm Pa exited 0 after 5.97 wall-h
- 2026-12-07 23:37 UTC: arm Pc exited 0 after 6.02 wall-h
- 2026-12-07 23:37 UTC: arm Gb started (pid 85818): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs g011 --g011-sims 5000 --pairs 100 --start-pair 50 --end-pair 100 --chunk 25 --hours 6 --threads 3 --tag s3_po144_tau0.02_vs_g011_5000_b
- 2026-12-07 23:37 UTC: arm Ga started (pid 85817): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs g011 --g011-sims 5000 --pairs 100 --start-pair 0 --end-pair 50 --chunk 25 --hours 6 --threads 3 --tag s3_po144_tau0.02_vs_g011_5000_a
- 2026-12-08 01:09 UTC: arm Pb exited 0 after 7.56 wall-h
- 2026-12-08 01:09 UTC: chain_060_s3: stage 2 pooled over 3 ranges: PASS score=0.550 ci95=0.024 n=300 [sweep,split,loss]=[43,244,13]
- 2026-12-08 01:09 UTC: arm Gc started (pid 95639): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs g011 --g011-sims 5000 --pairs 300 --start-pair 200 --end-pair 300 --chunk 25 --hours 7 --threads 3 --tag s3_po144_tau0.02_vs_g011_5000_c
- 2026-12-08 01:09 UTC: arm Gb started (pid 95638): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs g011 --g011-sims 5000 --pairs 300 --start-pair 100 --end-pair 200 --chunk 25 --hours 7 --threads 3 --tag s3_po144_tau0.02_vs_g011_5000_b
- 2026-12-08 01:09 UTC: arm Ga started (pid 95637): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs g011 --g011-sims 5000 --pairs 300 --start-pair 0 --end-pair 100 --chunk 25 --hours 7 --threads 3 --tag s3_po144_tau0.02_vs_g011_5000_a
- 2026-12-08 01:38 UTC: arm Ga exited 143 after 0.47 wall-h
- 2026-12-08 01:38 UTC: Stage 3 duplicate (found by 069 session at the user's request): a manual 100-pair stage 3 (Ga 0-50 pid 85834, Gb 50-100 pid 85835, 23:37) and the chain's 300-pair stage 3 (01:09) both ran pairs 0-100 (same deals: paired_deals is prefix-stable). Stopped the chain's Ga (pid 95666, pairs 0-100, no chunk finished) at 01:38 UTC. Range 0-100 = the manual Ga+Gb. Both runs share tags: the _a jsonl holds manual Ga only; the _b jsonl will hold manual Gb (pairs_from 50-99) AND the chain's Gb (100-199): pool by pairs_from. s3_a.out was shared too.
- 2026-12-08 04:57 UTC: arm Ga exited 0 after 5.34 wall-h
- 2026-12-08 05:31 UTC: arm Gb exited 0 after 5.89 wall-h
- 2026-12-08 05:32 UTC: arm Gd started (pid 8765): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs g011 --g011-sims 5000 --pairs 300 --start-pair 175 --end-pair 200 --chunk 25 --hours 7 --threads 3 --tag s3_po144_tau0.02_vs_g011_5000_d
- 2026-12-08 05:32 UTC: arm Ge started (pid 8766): nice -n 5 draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs g011 --g011-sims 5000 --pairs 300 --start-pair 275 --end-pair 300 --chunk 25 --hours 7 --threads 3 --tag s3_po144_tau0.02_vs_g011_5000_e
- 2026-12-08 05:32 UTC: Stage 3 time cap: the chain's Gb (100-200) and Gc (200-300) run at ~2-3.4 h per 25-pair batch and stop starting batches at 7 h (01:09 + 7 h), so their last batch (175-200, 275-300) would not run. Started those two batches now as Gd (175-200) and Ge (275-300), same settings and library. If a chain run does reach its last batch, the duplicate (same deals) is dropped by pairs_from.
- 2026-12-08 08:01 UTC: arm Ge exited 0 after 2.48 wall-h
- 2026-12-08 08:15 UTC: arm Gd exited 0 after 2.71 wall-h
- 2026-12-08 08:33 UTC: arm Gc exited 0 after 7.38 wall-h
- 2026-12-08 08:38 UTC: arm Gb exited 0 after 7.47 wall-h
- 2026-12-08 08:38 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-08 08:45 UTC: Stage 3 done: all 300 pairs, one result per 25-pair range (0-100 manual Ga+Gb; 100-175 and 200-275 the chain's Gb and Gc, each stopped by its 7 h cap; 175-200 Gd, 275-300 Ge). No range played twice. Pooled 0.545 +- 0.033 [64,199,37]. Lock released.
