---
id: 2026-12-06_049_engine-bakeoff
date: 2026-12-06
agent: Claude
lane: bench
status: diagnostic
branch_or_commit: "gorge-up/bin/dplay (current build); manabot @ local; mtg-kernel @ main shallow clone 2026-12-06"
seed: 1
budget_wall_h: 1.5
budget_cpu_h: 3
games: 1775
records: 0
artifacts: runs/bakeoff-049
---

# Engine bake-off: dirac vs managym vs mtg-kernel on the same Foundations decks

## 1. Pre-Stated Hypothesis & Expected Delta
- **Question (user, 2026-12-06):** is dirac the best engine for a bot that makes every decision itself, or is
  there a faster engine that offers every choice, enforces the rules and skips forced decisions?
- **Hypothesis:** dirac is the fastest. mtg-kernel's engine is within 3× of dirac per decision but accepts fewer than
  half of DraftZero's 80 sample decks (its README says full Foundations coverage is still in development). managym
  accepts all 80.
- **Expected delta (INDEX `predicted`):** dirac fastest; mtg-kernel within 3× per decision; mtg-kernel < 50% of decks.
- **Deployment mode:** none. Uniform-random play on every engine, so no model cost enters the timing.
- **Single variable:** the engine. Same 80 decks, same pairings, random choices, one process each.

## 2. Setup & Reproducibility
- **Decks:** `draft-zero/assets/sample/decks/*.json` (80 17lands FDN decks).
- **Pairings:** fixed list of deck pairs, seed 1, shared by all engines.
- **Policy:** uniform random over each engine's offered options; each engine auto-answers its single-option
  decisions where it supports that.
- **Measure:** CPU-seconds of the engine process (getrusage), games, decisions, crashes, stalls, turn caps. A
  wall-clock speed is reported too, but the machine is shared with 048 (fixed-sims, 10 workers), so the CPU figures
  are the comparison and ratios matter more than absolute numbers.
- **Interface checklist:** per engine, are land plays, per-creature attacks/blocks, opponent-turn priority windows,
  mulligans and mana payment offered as choices? Are forced decisions skipped?
- **Hidden-information check:** N/A (no model).
- **CPU lock:** 048 holds the CPU until about 08:00 UTC. This run is single-process at `nice -n 19` (infrastructure
  plus a light benchmark). A clean timing re-run can follow once 048 releases.

## 3. Results

400 games each on the shared pair list (`runs/bakeoff-049/pairs.tsv`, seed 1), uniform random, one process at
`nice -n 19`, machine shared with 048.

| Engine / surface | Games | Crashes or stalls | Decisions per game | CPU ms per game | CPU µs per decision | What the CPU covers |
|---|---:|---:|---:|---:|---:|---|
| dirac, autopay | 400 | 0 | 127 | 1.69 | 13.4 | engine only (Go, dplay random seats) |
| dirac, full surface | 400 | 0 | 130 | 1.65 | 12.7 | same |
| managym, auto payment | 400 | 0 | 147 | 8.10 | 55.0 | engine plus Python bindings building an observation per step |
| managym, manual payment | 400 | 0 | 177 | 9.47 | 53.6 | same |

Decisions offered (200 random games each; `tools/bakeoff-049/`):
- **dirac:** priority (land, cast, activate, pass), one attacker at a time, one block at a time, targets, modes,
  choices, trigger order, mulligans (both players). The player whose turn it isn't gets priority only when holding
  a real option (276 of 15,087 priority decisions), so forced passes are skipped.
- **managym:** priority (land, cast, activate, pass), one attacker at a time, blocks, targets, modes, card choices,
  trigger order, pay-or-not. No mulligan decision. Skips forced decisions (`skip_trivial`).

### mtg-kernel

mtg-kernel has several ways to run a game. They differ in which cards they accept and in what they compute around
each decision:

| mtg-kernel mode | Decks accepted (of 80) | Games | Ended normally | Decisions per game | CPU ms per game | CPU µs per decision |
|---|---:|---:|---:|---:|---:|---:|
| `kernel_limited_env` JSONL (`--london-mulligans-v1`), Python driver | 34 | 69 (the only playable pairs of the 400) | 11 of 69; 58 halted "fail_closed" | 342 | 133 (engine process only) | 389 |
| native runner, `-session prepared` | 34 (75 resolve; 23 cards marked not full) | 5 | 4 of 5 (1 error) | 846 | 11,100 | 13,100 |
| native runner, `-session rules-only-all` | 80 | 100 | 100 of 100 | 1,042 | 234 | 225 |
| native runner, `-session full-pool` (its training and eval interface) | 80 | 1 (stopped) | 1 of 1 | 574 | 172,800 | 301,000 |

- **Halts:** in the JSONL env, a game stops ("fail_closed") when it meets a card state the engine can't yet express,
  e.g. "Crystal requires its selected public/Human successor" or "incubation counters". Three of six spot-check games
  halted mid-game and two halted before the first decision ("mandatory_additional_cost_successor_required").
- **Forced decisions are not skipped:** 65% of the decisions in six spot-check games had a single option (1,793 of
  2,751). Every mana tap is a decision (5,318 of 23,000 in the JSONL run). That is why its decisions per game are 3–8×
  dirac's.
- **Interface:** it offers everything dirac does, plus each mana tap and London-mulligan bottom choices.
- **Its own fast path:** mtg-kernel's docs mention an in-process "fast session" that its trainer uses (schema 6). No
  CLI exposes it, so it is untested here. Basilisk 3 trained on it, on Pauper decks. Even at 10× this runner's
  `rules-only-all` speed, it would be slower than dirac per game.

### Summary

| | dirac | managym | mtg-kernel (fastest mode that accepts all 80 decks) |
|---|---|---|---|
| CPU per game, random play | **1.7 ms** | 8–9.5 ms (5×) | 234 ms (140×) |
| CPU per decision | **13 µs** | 55 µs (4×, including Python) | 225 µs (17×) |
| Decks accepted | 80 | 80 | 80 (34 in its stricter modes) |
| Games that end normally | 400 / 400 | 400 / 400 | 100 / 100 (`rules-only-all`); 11 / 69 (JSONL) |
| Mulligans offered | yes | no | yes (London, with bottom choice) |
| Land plays, each attacker and blocker, opponent-turn responses offered | yes | yes | yes |
| Forced decisions skipped | yes | yes | no |
| Language | Go | Rust with Python bindings | Rust |

## 4. Verdict & Interpretation
- **Verdict:** `diagnostic`. **Keep dirac as the training engine.**
- dirac is the fastest engine by 5× per game over managym and about 140× over mtg-kernel's all-deck mode. It accepts
  every deck, ended every game normally, offers every real decision (land plays included), and skips only forced
  ones. That is the interface the user asked for.
- managym is the only real alternative. It is 5× slower, has no mulligan decision, and its trained results (024–041)
  stalled.
- mtg-kernel is the most careful about rules (it refuses rather than guesses), but it is slow and halts often in its
  stricter modes. Its training interface (`full-pool`) costs about 0.3 s per decision. It doesn't skip forced
  decisions. Its strength is its model and training recipe (Basilisk), not its engine speed on Foundations.
- **Prediction check:** dirac fastest ✓. mtg-kernel within 3× per decision ✗ (17× natively, 30× via JSONL).
  mtg-kernel < 50% of decks ✓ in its strict modes (34/80), ✗ in `rules-only-all` / `full-pool` (80/80).
  managym accepts all ✓.
- **Caveats:**
  - Timings were taken while 048 ran 10 search workers. All engines ran at `nice -n 19` under the same load, so
    ratios hold but absolute numbers are high.
  - Random play is not real play. Real games are shorter and have fewer decisions.
  - The arms were not launched through `experiments/run_logged.sh` (short interactive benchmark).

## 5. Cost
- Wall ≈ 1.3 h (mostly builds). CPU ≈ 0.2 CPU-h: dirac 1.4 s, managym 7 s, mtg-kernel ≈ 11 min (9 of them in the
  stopped full-pool game).

## 6. Artifacts
- `runs/bakeoff-049/` holds:
  - per-engine summaries (`dirac-*.json`, `managym-*.json`, `mtgkernel-jsonl.json`);
  - game logs (`*.games.jsonl`);
  - mtg-kernel coverage per mode (`mtgkernel-coverage-*.json`).
- Scripts: `tools/bakeoff-049/`.

## Auto run log
