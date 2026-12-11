# The Crowned Bot

The strongest bot promoted at the deployment budget (about 1 s per move on an Apple Silicon Mac).

## Current: `a4` + play-out search (since 2026-12-09, [exp 075](experiments/2026-12-08_075_a4-deploy-check.md))

| | |
|---|---|
| **Model** | `a4` (`final.pt`, 3.2 MB; Go export `final.orgw`, 1.25 MB — available on GitHub Releases). `a4` is `a3` trained further with plain PPO self-play for 194,159 more games ([exp 074](experiments/2026-12-08_074_a4-search-targets.md), arm A); same network shape as `a3`. |
| **Search** | Play-out search (`go/organic/playout.go`): every legal move `a4` offers (top 16) is tried in 144 short imagined games, `a4` playing both sides from each side's own view, the opponent's hidden cards dealt from the closed list of 28,366 FDN decks; each imagined game stops 2 turns on (or after 40 decisions) and is scored by `a4`'s value head. |
| **Settings** | 144 play-outs per candidate, 128 rows, turns 2, depth 40, cap 16, τ 0.02; mulligans and bottoming by `a4` raw. |
| **Evidence** | **0.560 ± 0.032 vs. the previous crowned bot (`a3` + the same search)** across 200 paired games `[35, 154, 11]`, held-out decks, seed 2036 ([exp 075](experiments/2026-12-08_075_a4-deploy-check.md)); raw without search, `a4` beats `a3` 0.562 ± 0.028 ([exp 074](experiments/2026-12-08_074_a4-search-targets.md)). |
| **Speed** | About 1 s per move on Apple Silicon (same network size and settings as `a3`). |
| **Play it** | Place `final.pt` and `final.orgw` in `models/a4/`, run `./play/play.sh`, open http://127.0.0.1:8081, set **Mulligans** to `2`, and pick **`a4-po`**. |

## Previous Crowned Bots

| Dates | Bot | Evidence |
|---|---|---|
| 2026-12-08 to 2026-12-09 | `a3` + play-out search (144 per candidate, same settings) | [exp 060](experiments/2026-12-07_060_a3-playout-search.md): 0.545 ± 0.033 vs. `g011` at 5,000 sims (300 pairs) |
| 2026-12-05 to 2026-12-08 | `g011` at ~5,000 sims (`dirac/search` with its hand-written heuristic; `g`-line retired 2026-12-07) | [exp 047](experiments/2026-12-05_047_gym-one-second-ladder.md) / [exp 048](experiments/2026-12-05_048_gym-search-saturation.md): ~1 s/move |
