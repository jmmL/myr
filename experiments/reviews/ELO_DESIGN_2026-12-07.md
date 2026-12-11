# Elo for bots we train on dirac: design (2026-12-07)

Goal: give every bot we train one number on one scale, cheaply enough that we rate every new model and can draw
training curves in Elo. Scope: bots trained on dirac (a3 onward, plus their search settings). The g line, managym,
XMage and other outside bots are out of scope for now.

## 1. What gets a rating

A **player** is a bot: a model file plus its settings, frozen once rated. If any setting changes, it gets a new
name and a new rating.

| name (example) | model | how it plays |
|---|---|---|
| `a3-raw` | `organic/runs/055-wide/final.pt` | no search, policy sampled (as in every a-line eval) |
| `a3-s560` | same | dirac/search tree, 560 sims (~1 s per move), closed list |
| `a3-po144` | same | play-out search, 144 per candidate (060) |
| `a4-u120-raw` | a4 checkpoint at update 120 | no search |
| `hbot`, `random` | none | dirac's built-in heuristic bot / uniform random: fixed reference points |

Registry: `tools/ladder/players_dirac.tsv` with columns `player, model, mode (raw|tree|playout), sims, extra
(JSON settings), exp, note`. Rows are only appended, never edited.

## 2. The fixed table: one deal list for everything

- **Decks:** the 3,150 held-out (eval-split) FDN decks from `draft-zero/data/gorge/pool.tsv`, the same ones 055
  and later runs are judged on. No training run sees them.
- **Deals:** one deal list, made once with `paired_deals(N, 3150, seed=7000)`. Pair *k* is always the same two
  decks and the same shuffles, and each pair is played twice with seats swapped. Every match uses pairs 0..n-1 of
  this list, so every rating is measured on the same deals (paired by deal, as on the old ladder).
- **Search players:** closed list over the train-split decks (`--belief 28366`), so there is no hidden information,
  as in 054–062.
- **Score:** win 1, loss 0, draw or turn-cap game ½. Every game is stored, not only match totals.

## 3. The scale

- **Anchor: `a3-raw` = 1000** (user, 2026-12-07). It is the a-line baseline everyone measures against, it is
  frozen (`final.pt`) and it costs almost nothing to play (~0.03 CPU-s per game). Only differences mean anything:
  a bot at 1100 wins about 64% against `a3-raw`, and one at 1200 about 76%. The 1000 is a display offset that keeps
  weaker bots out of negative numbers. The fixed point stays `a3-raw`, not `random`: a3 wins 97% against random,
  so random's rating is only known to about ±60, and fixing it would put that uncertainty into every rating.
- **Fit:** Bradley–Terry on game scores with Elo scaling (`400/ln 10`), and 95% intervals from a bootstrap over
  deal pairs. This is `bt_fit` / `fit` in `tools/ladder/ladder.py`, which already filters games by an `engine`
  field. Dirac games are written with `engine: "dirac"` and fit on their own. The one addition is an `--offset`
  option on `fit` (1000 for dirac; the old managym ladder keeps 0), added to every printed rating and interval.
- **Expected spread, from results we already have:** `a3-raw` scores 0.973 against `random` and 0.733 against
  `hbot` (055), so `hbot` ≈ 825 and `random` ≈ 380. a3 + play-out search scored 0.725 against `a3-raw` (060), so
  the search players should land around 1150 to 1200.

## 4. Rating a new bot: one command

```bash
python3 tools/ladder/ladder.py rate-dirac a4-raw            # CPU-heavy: register the experiment and check LOCKS first
python3 tools/ladder/ladder.py fit --engine dirac --anchor a3-raw --offset 1000
```

`rate-dirac` picks opponents itself so nobody has to choose:

1. **The parent** (e.g. `a3-raw` for `a4-raw`, `a4-raw` for `a4-s560`). This head-to-head is still the main
   result for keep/discard decisions (AGENTS.md §2.6). The ladder adds to it and does not replace it.
2. **The current top player of the same kind** (raw or search), if that isn't the parent.
3. **One or two neighbours:** players whose rating is closest to the new bot's provisional rating after steps 1–2.
   Games are most informative when the expected score is between 0.3 and 0.7. A 0.95 result says little.

Pairs per opponent, by cost:

| kind | pairs per opponent | CPU per opponent | 95% interval after 3 opponents |
|---|---|---|---|
| raw | 300 (600 games) | ~20 CPU-s | about ±25 Elo |
| search ~1 s/move | 100 (200 games) | ~2 CPU-h (059/061) | about ±40 Elo |

Search players are expensive, so they get two opponents unless the result is close to a decision. Raw players get
three or four.

Each match is written to `runs/ladder-dirac/<player>_vs_<opp>_s7000.jsonl` and appended to
`tools/ladder/games.jsonl` (one line per game, with fields `engine, run, matchup, pair, a, b, score_a`, as today).
Matches are capped in chunks with resume (as `check1s.py --start-pair` does), so a long search match keeps every
finished chunk.

## 5. Elo curves during training

Two levels, from free to cheap:

- **Free, during the run:** start every a-line run with `train.py --h2h-ref organic/runs/055-wide/final.pt` (the
  flag already exists). Each eval's score *s* against `a3-raw` converts directly to Elo:
  `1000 + 400·log10(s/(1−s))`, because `a3-raw` = 1000. `status.json` and the run log get an `elo_vs_a3` column. This uses the run's own eval deals,
  not the ladder's, so it is a progress gauge and not a rating. It also loses precision once *s* goes above ~0.85.
  At that point a stronger reference (the run's own checkpoint from 50 updates earlier) takes over.
- **Cheap, after the run:** `ladder.py rate-run organic/runs/0NN --every 20` rates every 20th checkpoint as a raw
  player (`a4-u020-raw`, `a4-u040-raw`, ...) against its predecessor and `a3-raw` on the ladder's deals. That gives
  a proper Elo curve with intervals in a few CPU-minutes. Only the final model (or a promotion candidate) also gets
  a search rating.

## 6. Keeping the numbers honest

- **Check that the ladder fits.** `fit` prints, for each pair of players, the observed score next to the score the
  ratings predict, and flags any gap larger than its 95% interval. A flag means the bots beat each other in a
  circle (A beats B beats C beats A). For such a bot, report the direct head-to-head, not the Elo gap.
- **Ratings are relative to this pool and this deck list.** They are not comparable with the old managym ladder
  (separate `engine`), and a dirac rule change makes them stale. After an engine change, replay the anchor matches
  (`a3-raw` against `hbot` and `random`, cheap) before mixing old and new games. If the anchors moved, start a new
  ladder (`engine: "dirac2"`).
- **Equal time is part of the player.** A search player's rating holds only at its settings. The 1 s deployment
  question is still answered by an equal-time head-to-head. The ladder shows where that bot sits relative to
  everything else.
- **Never edit or delete games.** A bug-affected match is marked `"void": true` with a reason, and `fit` skips it.
- **The crowned bot** (AGENTS.md §2.6) is the top search player on this ladder whose lead over the incumbent was
  confirmed head-to-head at equal time. The record gains one field: its Elo.

## 7. What to build (about half a day, all light CPU apart from the seeding matches)

1. `players_dirac.tsv`, with `a3-raw`, `a3-s560`, `hbot` and `random`.
2. A `play_dirac(a, b, pairs, out)` function in `ladder.py` that calls `organic/rollout.py`: `head_to_head` for raw
   v raw, `evaluate_search` (OPP_SELF with `opp_model_sims`, or OPP_HBOT / OPP_RANDOM) for the rest. It writes one
   line per game. Today these helpers return only pooled scores and per-pair scores, so they need a small change to
   expose per-game results.
3. Subcommands `rate-dirac` (picks opponents as in §4) and `rate-run` (§5), plus the fit check in §6 and `fit
   --offset`.
4. An `elo_vs_a3` column in `train.py`'s eval log when `--h2h-ref` is `a3`.
5. **Seeding (one registered experiment, ~2.5 CPU-h, almost all of it the search match):** `a3-raw` against `hbot` and `random` (300 pairs each),
   `a3-s560` against `a3-raw` (100 pairs), plus a1-raw and a2-raw against `a3-raw` (300 pairs each), so the curve
   from a1 to a3 is on the ladder from day one.

Past results (059, 060, 062) are not imported. They used other deal lists, and some kept only pooled scores. The
seeding matches cost less than reconstructing them.
