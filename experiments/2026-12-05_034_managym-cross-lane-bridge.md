---
id: 2026-12-05_034_managym-cross-lane-bridge
date: 2026-12-05
agent: Claude
lane: bench
status: diagnostic
branch_or_commit: "managym-pilot/spellbench/managym_engine.py new flag-gated --native-seat/--native-player (default off; exp 026 behaviour unchanged); arena_smoke.py placeholder bots mheur/mpol + --manabot-checkpoint; agent runs/managym-spellbench/fidelity-030/bin/dzgw-agent-diag7 (exp 030); manabot/ @ 9b7f9d32 (unmodified)"
seed: "arena seed 34 (deck pairs drawn from the first 64 admitted DraftZero FDN decks)"
budget_wall_h: 1.5
budget_cpu_h: 2.64 (arena processes, summed)
games: 1300 arena games (650 pairs)
records: 0
artifacts: runs/managym-spellbench/bridge-034
---

# Cross-lane anchor bridge: gorge tactical / g011 vs managym's heuristic and manabot checkpoints on one engine

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why:** the two lanes report against different anchors. The gym lane's checkpoints are measured in Spellbench
  against gorge's tactical fallback (`tact`). manabot runs (029, 031–033) are measured against managym's native
  Heuristic, at about 0.20. Nothing links the scales.
- **Method:** a Spellbench arena on the managym engine (exp 026 adapter), with a new diagnostic mode.
  - One seat is answered inside the engine by managym's Heuristic (`mheur`) or a manabot checkpoint (`mpol`). That
    seat's arena bot, a builtin `first` placeholder, is never asked.
  - The other seat is a normal Spellbench bot, so every one of its decisions goes through the protocol and is
    validated as before.
  - The adapter plays both seats with `mana_payment=auto` (exp 026), so the native seat pays automatically.
- **Diagnostic predictions:**
  - `tact` vs `mheur` lands in [0.30, 0.60].
  - `ckptl` (g011 with `--dirac-lands`) vs `mheur` scores below `tact` vs `mheur` (030: `ckptl` vs `tact` 0.38).
  - `mheur` vs `uniform` ≥ 0.85.
  - After exp 033: `ckptl` and `tact` against the best 033 autopay i60 checkpoint. Its training payment mode matches
    the adapter's auto payment.
- **Arm B-greedy, added 04:17 UTC before it ran:** `ckptl` in greedy mode vs `mheur`, 100 pairs. The agent has no
  search mode (`-mode` greedy|sample), so greedy is the gym net's strongest search-free play here. Predicted within
  ±0.08 of arm B.
- **Direct arms D, pre-registered 04:27 UTC before any 033 result:**
  - `mpol` is the 033 autopay i60 checkpoint with the higher score against the heuristic in 033's own evaluation
    (eval_fdn, seed 29, 256 decks). Those deals differ from this arena's seed-34 pairs.
  - D1: `ckptl` greedy vs `mpol` sampled. D2: `ckptl` greedy vs `mpol` greedy. D3: `tact` vs `mpol` sampled.
    100 pairs each.
  - Prediction: D2 within ±0.10 of 0.5, i.e. manabot after about 1 h on the laptop is level with g011 played
    greedily. A weak prior from the 0.20–0.30 scores against the heuristic.
- **Hidden information:** both views are per-viewer. Opponent decklists are hidden, mapped to managym
  `decklists=closed`. The native seat reads managym's per-viewer observation, as in training.

## 2. Setup & Reproducibility
```bash
runs/managym-spellbench/bridge-034/arm.sh A-tact-v-mheur 100 tact:mheur
runs/managym-spellbench/bridge-034/arm.sh B-ckptl-v-mheur 100 ckptl:mheur
runs/managym-spellbench/bridge-034/arm.sh C-mheur-v-uniform 50 mheur:uniform
```
- Each arm runs `arena_smoke.py --engine managym --seed 34`, one engine process per game.
- A pair is one deck pair played in both seat orders.
- Smoke check (seed 5, 2 pairs per matchup): 16/16 natural games. In `tact` vs `mheur` games the ledger's decision
  counts are `tact`'s alone.

## 3. Compute Budget & Throughput
| Arm | Games | Wall (s) | CPU (s) | Notes |
|---|---:|---:|---:|---|
| A `tact` vs `mheur` | 200 | 599 | 591 | A, B and C ran in parallel |
| B `ckptl` vs `mheur` | 200 | 577 | 567 | |
| C `mheur` vs `uniform` | 100 | 257 | 248 | |
| B2 `ckptl` greedy vs `mheur` | 200 | 527 | 529 | |
| D1–D3 (each) | 200 | about 2,600 | about 2,520 | Three arms in parallel with 035's two training runs on the GPU. The torch policy runs on CPU inside the engine process, about 4× slower per game than `mheur` |
| **Total** | **1,300** | **about 1.05 h of running time** | **9,487 (2.64 h)** | |

## 4. Game-Play Evaluation Results
Spellbench arena on the managym engine, seed 34, sampled. Score = the first-named bot's mean points per pair (both
seat orders of one deck pair). CI = 1.96 sd / √pairs over pairs. All games natural (0 invalid, 0 halts).

| Arm | Matchup | Pairs (games) | Score | Pair points 0 / ½ / 1 |
|---|---|---|---|---|
| A | `tact` vs `mheur` | 100 (200) | **0.305 ± 0.062** | 47 / 45 / 8 |
| B | `ckptl` (g011 + `--dirac-lands`) vs `mheur` | 100 (200) | **0.270 ± 0.060** | 52 / 42 / 6 |
| C | `mheur` vs `uniform` | 50 (100) | 0.980 ± 0.027 | 0 / 2 / 48 |
| B2 | `ckptl` **greedy** vs `mheur` | 100 (200) | **0.360 ± 0.065** | 40 / 48 / 12 |
| D1 | `ckptl` greedy vs `mpol` sampled | 100 (200) | **0.645 ± 0.071** | 16 / 39 / 45 |
| D2 | `ckptl` greedy vs `mpol` greedy | 100 (200) | **0.615 ± 0.065** | 13 / 51 / 36 |
| D3 | `tact` vs `mpol` sampled | 100 (200) | **0.575 ± 0.067** | 17 / 51 / 32 |

`mpol` is 033's `autopay@0` i60 raw checkpoint (0.225 vs the heuristic in 033; seed 1 scored 0.22). Paired
differences on the same deck pairs:
- `mpol` greedy vs sampled: D1 − D2 = +0.030 ± 0.077, from g011's side. Greedy play does not measurably help the
  manabot policy.
- Swapping the opponent from `mheur` to `mpol` adds +0.270 ± 0.072 for `tact` (D3 − A) and +0.285 ± 0.079 for
  greedy g011 (D1 − B2).

On the same 100 deck pairs, greedy minus sampled for g011 is **+0.090 ± 0.061** (paired). That is just outside the
pre-registered ±0.08 band.

Reference, exp 030 on managym (seed 30):

| Matchup | Score |
|---|---|
| `ckptl` vs `tact` | 0.381 ± 0.099 |
| `tact` vs `uniform` | 0.892 |
| `ckptl` vs `uniform` | 0.900 ± 0.063 |

## 5. Diagnostics & Mechanism Findings
- **Predictions:**
  - `tact` vs `mheur` in [0.30, 0.60]: met, at the edge (0.305).
  - `ckptl` below `tact` against `mheur`: consistent (0.27 vs 0.305, sampled) but not significant.
  - `mheur` vs `uniform` ≥ 0.85: met (0.98).
  - B2 within ±0.08 of B: narrowly refuted (+0.090 ± 0.061).
  - D2 within ±0.10 of 0.5: refuted. g011 greedy beats the greedy manabot policy 0.615 ± 0.065. The CI's lower bound
    of 0.55 still sits just inside the band's upper edge (0.60), so this rejects parity at only modest strength.
- **One scale, ordered:** `mheur` > greedy g011 ≳ `tact` > `mpol` > `uniform`.
  - managym's native heuristic is the strongest bot here. It beats gorge's tactical fallback about 0.70 and greedy
    g011 0.64.
  - The 1-hour manabot w64l2 policy is the weakest learned or scripted bot. It loses to `tact` 0.425 and to greedy
    g011 0.355–0.385.
  - The scale is roughly transitive. Spellbench puts `mpol` at about 0.20–0.30 below `tact`/g011 relative to
    `mheur`, consistent with 033's 0.22 against the same native heuristic in eval_fdn (through manabot's `HeuristicPlayer` adapter).
  - g011 (3 h of search-distilled self-play on 9 CPU workers) leads manabot's 1 h of laptop GPU self-play. The
    manabot lane's results so far (029–033) are therefore below the gym lane on a common engine.
- **Greedy vs sampled differs by lane:**
  - Greedy helps g011 (+0.09 ± 0.061, paired).
  - It does not measurably help manabot (+0.03 ± 0.077). manabot's policy has low entropy late in training (0.41 for
    autopay@0), so sampling rarely departs from the argmax.
- **Caveats:**
  - The arena engine plays both seats with auto payment, no mulligans, and engine-ordered triggers and combat
    damage. The `mpol` checkpoint was trained with auto payment. Its training environment's mulligan and trigger
    settings were not checked against the arena's, so a small distribution shift is possible. The gym bots see a different engine
    from gorge in every arm.
  - eval_fdn's `heuristic` is manabot's `HeuristicPlayer`, and the arena's `mheur` is managym's native Rust
    `Heuristic`.
    - *Corrected 2026-12-05 (exp 040):* `HeuristicPlayer` is a thin adapter over the same native `Heuristic`
      (`manabot/sim/heuristic.py`), so the two are the same selector.
    - What differs is the setup: the arena's 64-deck pool, auto-pay for both seats and no mulligans, against
      eval_fdn's 256 decks with each checkpoint's own settings. eval_fdn also never resets the stateful heuristic
      between games.
    - So 033's 0.22 and these numbers share a bot but not deals or rules settings.
  - Deck pairs come from the first 64 admitted decks (seed 34). 033's eval draws from all 256.

## 6. Verdict & Follow-Up
- **Verdict:** `diagnostic`. The bridge works. The native seat runs inside the managym engine, and all 1,300 games
  were natural with no invalid decisions. It puts both lanes on one engine:
  - `mheur` > greedy g011 ≈ `tact` > manabot w64l2 (1 h) > uniform.
  - g011 greedy beats the manabot checkpoint 0.645 ± 0.071 (sampled `mpol`) and 0.615 ± 0.065 (greedy `mpol`).
- **Follow-up:**
  1. Evaluate gym checkpoints greedily in panels: greedy is +0.09 over sampled for g011 here.
  2. managym's native heuristic (0.70 vs `tact`) is a stronger fixed anchor than `tact` for the gym lane on this
     engine. It is cheap (about 3 s per game).
  3. Re-run D after any manabot run that clears 0.30 against the heuristic.
