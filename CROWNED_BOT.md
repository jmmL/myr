# The crowned bot

<!-- current-bots:start (written by tools/docs_check.py) -->
**Bots in use:**

- Foundations: **c2** (`organic/bots/c2.json`, exp 355, since 2026-12-30; Battlesphere plays 355, `355-po`)
- MH3: **c2** (`organic/bots/c2.json`, exp 355, since 2026-12-30; Battlesphere plays 355, `mh3-355-po`)
- Engine: dirac. c2 needs an engine that plays every card (963 card rows): dd6b6d05ca or later. Against c1 on such an engine use c1w.
<!-- current-bots:end -->

The strongest bot promoted at the deployment budget (about 1 s per move on this Mac; AGENTS.md §2.5). Whoever promotes
a new one updates this file and makes it Battlesphere's default opponent, in the same piece of work (no hand game is
needed before crowning; rule of 2026-12-16). They also queue the raw ladder against the previous crown and a7 (experiments/PROTOCOL.md);
searched anchors (`organic/anchor_ladder.py`, [experiments/ANCHOR_LADDER.tsv](experiments/ANCHOR_LADDER.tsv)) only when
separately decided.

## Current: c2, one bot for Foundations and MH3 (since 2026-12-30, exp 355; by the joint rule of 24 Dec)

The second bot of the c line. It beat c1 on average over both sets, all of it on MH3; Foundations is level (experiments/PROTOCOL.md, "One bot for both crowns").

| | |
|---|---|
| Model | The average of the last five saves of exp 355's parts 11 to 13 (part 11's end, parts 12 and 13 half-way and at the end): 5.2 million more games, 70% on MH3, the first with every draftable card. `organic/bots/355/net.orgw` (sha256 bc5c6451...), made from `organic/bots/355/avg5.pt` (28f8edb0...), both in git |
| Opening | Keep-or-redraw rules fitted to this network, one for each set: `organic/bots/355/fdn/` and `organic/bots/355/mh3/` (without search +1.5 ± 0.4 points on Foundations, +1.4 ± 0.4 on MH3 when fitted). Put-back rule: a8's |
| Search and switches | c1's on both sets, every setting the same (see c1's table) |
| Evidence | **355: 0.5246 ± 0.0077 on average against c1 (95% range); MH3 0.5478 ± 0.0117 over 2,000 pairs, Foundations 0.5014 ± 0.0100 over 1,998.** Won at the planned second and last look. The rule decides on 1.977 standard errors: average low end 0.5168 (needs over 0.5), Foundations low end 0.4912 (needs over 0.485). About +17 Elo on average. Under the stricter readings: "better on both sets" is inconclusive, "each set apart" is a win on MH3 and no gain on Foundations. Two Foundations pairs never finished; both lost or both won would move the average by at most 0.03 points |
| Speed | 1.028x c1's time a move on Foundations (0.997 to 1.069), 0.998x on MH3 (0.967 to 1.028), in the same games |
| Limits of the test | Both bots imagined opponents from the old training lists, and their opening rules were fitted on old decks (experiments/notes/355-crownb-decks.md). It compares the two bots fairly; it doesn't show how either plays with today's lists |
| Exact settings | `organic/bots/c2.json`, which matches read; the whole of what it plays with, base included: `organic/bots/resolved/c2.json` (written by `match_sets.py resolve`) |
| Engine | One that plays every card (963 card rows): `dd6b6d05ca` or later |
| Future matches | Copy `organic/matches/crown-template.json`: c2 is the opponent on both sets. The candidate's own `search_settings` go in the candidate's bot file. Matches submitted before the crowning keep c1 |
| Raw ladder (355) | No search, 2,000 held-out pairs each, seed 21625, 95% ranges. **Foundations: vs a7 0.601 ± 0.012, c1 0.527 ± 0.012. MH3: vs a7 0.863 ± 0.010, c1 0.585 ± 0.013.** On today's held-out lists, so not comparable with rows of before 30 Dec. Rows in experiments/ANCHOR_LADDER.tsv |
| Play it | Battlesphere has had it since 29 Dec 2026 as `355-po` and `mh3-355-po`, "355 trial"; the next release gives it its name |

## Previous crown: c1, one bot for Foundations and MH3 (2026-12-26 to 2026-12-30, exp 345)

The first bot of the c line (c for combined). It beat a10 on Foundations and K2 on MH3 in one match and took both crowns (experiments/PROTOCOL.md, "One bot for both crowns").

| | |
|---|---|
| Model | The average of exp 334's last five saves, 7.0 to 8.0 million self-play games from K2's network (exp 341): `organic/bots/345/avg5.orgw` (sha256 52ec412f...), in git. Never the last save alone, which is about 1 point weaker without search |
| Opening | Keep-or-redraw rules fitted to this network, one for each set: `organic/bots/345/fdn/` and `organic/bots/345/mh3/` (+1.7 points on each set without search). Put-back rule: a8's |
| Search | a10's, on both sets: 297's bundle, 202's look-ahead player at tau 0.03, stop rule, root tau 0.0067. 56 imagined games an option on Foundations, 64 on MH3. On MH3 also K2's `seen_worlds` and `stall_skip`. The MH3 decks it imagines (matches packed after 29 Dec 2026): `organic/imagined/mh3.tsv.gz`, 6,064 real training decks with every draftable card but Disruptor Flute; needs an engine that plays every MH3 card. Before: the old training decks, without the 58 cards added in December. No strength gain was shown (exp 380) |
| Switches it was trained with | `all_options` (249: the menu holds plays it used to leave out) and `keep_hand` (328: pays with the lands that keep the hand castable). Always on, without search too |
| Evidence | **345: 0.5160 ± 0.0215 against a10 on Foundations, 0.5450 ± 0.0230 against K2 on MH3, average 0.5305 ± 0.0157** over 1,000 pairs a set, won at the planned first look (ranges at its 2.797 standard errors). About +21 Elo on average. Stopping early flatters a win a little. A win on Foundations alone is not proven at that look |
| Speed | 0.956x a10's time a move (0.918 to 0.995), 0.788x K2's (0.760 to 0.817), in the same games |
| Exact settings | `organic/bots/c1.json`, which matches read; the whole of what it plays with, base included: `organic/bots/resolved/c1.json` (written by `match_sets.py resolve`) |
| Engine | 337's joined engine: `organic/liborganic-337.dylib`, on Kaggle `engine-next.tgz` 32a71d15. An older one refuses or lacks the switches. MH3 matches with search packed after 29 Dec 2026 need `dd6b6d05ca` or later, where c1 plays with its network widened to the new cards (`organic/bots/c1w.json`) |
| As an opponent | `organic/bots/c1w.json`: c1's own network with rows added for the cards it never met (`345/avg5-27dec.orgw`), as in 355-crownb, because engines that play every card refuse `avg5.orgw` |
| Raw ladder (345) | No search, 2,000 held-out pairs each, seed 21625. **Foundations: c1 vs a3 0.716, a4 0.697, a5 0.649, a6 0.638, a7 0.606, a9 (a10's network) 0.542 (± 0.012). MH3: vs a7 0.868 (± 0.010), M2 0.714, J2 0.650, K2 0.589 (± 0.012 to 0.013).** Anchors in the expected order on both sets. c1's opening rules add 1.4 to 2.1 points on Foundations and 1.2 to 1.8 on MH3, same deals. c1 played with its own switches (`all_options` holds for both seats, `keep_hand` for c1 only), which earlier bots' ladders did not have, so compare rows across bots with care. Rows in experiments/ANCHOR_LADDER.tsv |
| Play it | Battlesphere had it as `c1-po` and `mh3-c1-po` until 29 Dec 2026; for c1, check out private top/main 1e3e4ae7ae |

## Previous MH3 crown: K2 (2026-12-24 to 2026-12-26, exp 311)

301's final network with a8's search, both dealing fixes and 313's opening rules: `organic/bots/mh3-k2.json` (no longer in Battlesphere).

## Previous Foundations crown: a10 = a9 with a bundle of search improvements (2026-12-24 to 2026-12-26, exp 297)

Foundations only.

| | |
|---|---|
| Model and opening rules | a9's, unchanged: `organic/runs/305-crown-206/final/net.orgw` (b4455248...) and the opening rules in the table below. Without search a10 plays as a9 does, so the raw ladder below is a10's too |
| Search | a9's (cap 56, everything in the table below) **plus 297's bundle**: 247's longer look at combats and the stack (`look_ext`, at most four moves to finish an imagined combat, `look_ext_rule`), 249's fair dealing of the hidden hand (`unbiased_deal`), 310's early drop of beaten options (`playout_drop_z` 2) and its limit of 10,000 network asks a move (`playout_max_asks`), 310's longer memory key (`cache_key128`) |
| Evidence | **297: 0.5086 (0.5024 to 0.5149) against a9 over 3,999 pairs [360, 3,348, 291]**, seed 29701, won at the planned second look (z 2.71, 2.454 needed). About +6 Elo. Stopping early flatters a win a little. Not tested on MH3, nor which part earned the gain |
| Speed | **0.955x a9's time per move** (0.938 to 0.974), in the same games |
| Exact settings | `settings` in `organic/runs/297-bundle-candidate/plan.json` (sha `cd6a113e8fe41e5b`; the first entry of each pair is a10's) |
| Engine | One with 297's patches: `organic/liborganic-297.dylib`, or the next engine (gorge 87b4185a62) and later. An older engine refuses or lacks the settings |
| As an opponent | `organic/matches/crown-template-a10-k2.json` (its search settings stand in `organic/bots/a10.json`). **Baseline seat alone:** `organic/crown_a10.json` |
| Play it | No longer in Battlesphere; its network and settings are kept for comparisons |

## Before it on Foundations: a9 (24 December 2026, exp 305; its network, opening rules and base search are a10's)

a9 = 206's 4-million-game network + refitted opening rules + a8's search at 56 play-outs.

| | |
|---|---|
| Model | Exp 206's network after 4,002,422 self-play games, started from a7's: `organic/runs/305-crown-206/final/net.pt` (sha256 4c27e385...), the same file as `organic/runs/206-long-horizon/run/curve/g04002422.pt`; Go export `organic/runs/305-crown-206/final/net.orgw` (b4455248...). Same size and inputs as a7's. FDN cards only |
| Opening | Keep-or-redraw rule **refitted to this network**: `organic/runs/305-crown-206/final/open_rule_23bb195e9fd2.json` (0.513 +- 0.003 without search against no rule). Never pair it with another network: it reads this one's inner numbers. Put-back rule: a8's, `organic/runs/200-mulligan/bottom_fit/bottom_rule.json` |
| Search | a8's, unchanged except the number of imagined games: **cap 56 play-outs per candidate** (a8: 64), so that it thinks no longer than a8. `--stop-z 2 --stop-eq 0.005 --stop-step 8`, root tau 0.0067, look tau 0.03, 1 re-dealt world per option |
| Evidence | **305: 0.5435 +- 0.0150 against a8 over 1,000 sealed pairs [164, 759, 77]**, seed 30501, stopped at the planned first look (5.69 standard errors, 2.80 needed); +30 Elo (20 to 41). Stopping early flatters a win a little. Kaggle 0.541 (600 pairs), Mac 0.548 (400) |
| Speed | **0.994x a8's time per searched move** (0.904 to 1.092), measured in the same 400 Mac games: 510 against 513 ms with four games at once |
| Raw ladder (305) | No search, 2,000 held-out pairs each, seed 21625, a8's deals: **a9 vs a3 0.704, a4 0.674, a5 0.627, a6 0.620, a7 0.591 (± 0.012)**; a8 on the same deals 0.630, 0.606, 0.558, 0.543 against a3 to a6. a9's opening rules add 1.4 to 2.1 points against every anchor. Rows in experiments/ANCHOR_LADDER.tsv. Against a8's network, neither side with opening rules or search: 0.558 ± 0.003 (20,000 pairs) |
| Exact settings | `config()` in `organic/match_305.py` with `organic/runs/305-crown-206/final/plan.json` |
| Future crown matches | `organic/crown_a9.json` holds the Config keys that make model 1 (the baseline seat) play a9; its network is `organic/runs/305-crown-206/final/net.orgw`. For a speed-tuned Mac run, merge `organic/crown_a8_speed.json` over it, as for a8. To start a match from a9: `BASE=organic/runs/305-crown-206/final` (as exp 297 does) |
| Play it | Battlesphere bot `a9-po`, still in the list; the default Foundations opponent is a10 (above) |

## Before it: a8 (2026-12-20 to 2026-12-24; its search settings still apply to a9 and a10) = a7 + 200's opening rules + cheap play-out search with 202's look-ahead imagined games (since 2026-12-20, exp 225 / 214)

| | |
|---|---|
| Model | a7's network, unchanged: `organic/runs/170-retrain-corrected/pick/final.pt`; Go export `organic/runs/170-retrain-corrected/pick/final.orgw`. "a8" names the bot (network + opening rules + search), crowned on 2026-12-20 |
| Opening | exp 200's mulligan rules (self-play fit): keep-or-redraw `organic/runs/200-mulligan/open_fit/open_rule.json` (k2-mix) and bottoming `organic/runs/200-mulligan/bottom_fit/bottom_rule.json` (b1); Config `open_rule` / `bottom_rule` (one entry per model) |
| Search | the a7 crown's play-out search (top 16 candidates, 2 turns / 40 decisions, scored by a7's value head, worlds dealt from the closed list) **whose imagined games are played by 202's look-ahead player**: τ_look 0.03 (`organic/runs/202-lookahead-player/s1/pick.json`), 1 re-dealt world per option (Config `playout_look_tau` per model, `playout_look_k` 1) |
| Settings | **cap 64 play-outs per candidate** (as played in 225 and 214), `--stop-z 2 --stop-eq 0.005 --stop-step 8`, root τ 0.0067. Exact command: `organic/run_214.sh` `match()` (`organic/look_202.py search --pick <202 pick> --cap 64 --extra '{"open_rule": [...], "bottom_rule": [...]}'`, model 0 = a8). Library: gorge-organic `claude/214-a8-sel` (a8 bundle 56d190d654 + 209 + per-move timing; `organic/liborganic-214.dylib` on the Mac, mtg-rl-box-214 on Kaggle). The corrected game (as the a7 crown) |
| Evidence | **214 (equal time): 0.553 [0.535, 0.571] over 750 held-out pairs [139, 552, 59] vs the a7 crown given a8's time per move** (stop rule off, cap 51), seed 22140, stopped at the planned look (99% low 0.530). 225: 0.536 [0.515, 0.557] over 500 pairs vs the a7 crown at its own settings (cap 64), seed 22250. 200 (opening rules alone): 0.508 [0.502, 0.514] |
| Raw ladder (246) | No search, 2,000 held-out pairs each, seed 21625: **a8 vs a3 0.630, a4 0.606, a5 0.558, a6 0.543 (± 0.012)**, vs a7 0.513 ± 0.005 (200). Monotonic; opening rules add +1.2 pt on the same deals against every anchor. Rows in experiments/ANCHOR_LADDER.tsv. No searched anchor since 8 Dec |
| Speed | Mac, one game at a time (214-mactime, 2026-12-20): **mean 79 ms per searched move, p95 <= 250 ms, p99 <= 850 ms, 0.4% of moves over 1 s**; the a7 crown at cap 144 measured 22 ms mean on the same run (the older "about 340 ms" figure was stale). About 3.7-4.3x the a7 crown's search time per move |
| Search cache | **On (since 2026-12-20: performance does not degrade and speed improves)**: Config `playout_cache_mb` 4 (exp 142, rebased onto a8: `organic/patches/142-a8.patch`, library `organic/liborganic-142a8.dylib` = claude/214-a8-sel + 194-238 + 142-a8). a8 vs a8 bench (8 blocks, seed 21430): **identical moves, scores, play-outs and worlds; 3.9% less time per searched move [0.9%, 9.2%]**, 4.3% less CPU, 32 MiB cache in all. Smaller than on a7 (14%) because a8's look-ahead network calls are not cached. Needs a library with `playout_cache_mb` (look_202.py refuses the key otherwise). `organic/crown_a8.json` carries it since exp 245 (one Env setting: both seats' searches; moves unchanged) |
| Speed build (Mac default since 2026-12-21) | **Library `organic/liborganic-252.dylib`** (gorge `claude/252-a8-speed` f6f3f6d6cc = 214-a8-sel + 142 cache + 154 C forward + play-out batching + 251 look cache; look asks only the value head) with **`organic/crown_a8_speed.json`** merged over crown_a8.json (`playout_batch` true, `playout_cache_mb` 4, `look_cache_mb` 4). Exp 252: **2.48x [2.44, 2.71] faster per searched move** (210 vs 544 ms), C forward alone 2.23x. Same network and rules; only float summation order changes on Accelerate (exp 258 checks exactness on the loop kernel). Linux/Kaggle boxes stay on lib 214 + OpenBLAS (C forward is 0.83x there). `look_batch` off (slower) |
| Future crown matches | The baseline seat plays a8 exactly as above: give the crown's model its entries in `open_rule`, `bottom_rule` and `playout_look_tau` (0.03, `playout_look_k` 1) and cap 64. `organic/crown_a8.json` holds these Config keys for model 1 (the usual baseline seat) |
| Play it | Battlesphere bot **`a8-po`**, the default opponent of `./play/play-aline.sh` from exp 245 (cap 64, stop rule, τ 0.0067, opening rules, look τ 0.03 k 1, cache 4 MiB; every row answered in Go, 5 Go threads). Needs the merged engine build: gorge-organic with gorge `claude/245-unify` (job `245-land`, after the parity gates pass) and `organic/liborganic-245.dylib` (job `245-build`). Until 245 lands, `BOT=a7-po` with the old build. Battlesphere refuses 194's see-everything switch |
| MH3 in Battlesphere (21 Dec) | The lobby's FDN / MH3 toggle. a8's network knows FDN cards only, so on MH3 Battlesphere plays **`mh3-po`**: exp 234's MH3 specialist (`organic/runs/234-mh3-adaptation/M2/final.pt`, the strongest MH3 network until 239 finishes) with a8's search settings (cap 64, stop rule, τ 0.0067, look τ 0.03 k 1, cache 4 MiB) minus the opening rules (fitted to a7's network); closed list = the 6,064 of 6,625 MH3 train decks whose cards fit one table, narrowed per game to those beside the game's decks. `mh3-raw` is the same network without search. **That was the state on 21 to 23 December; the MH3 bot since 24 Dec is K2 (top of this file).** Needs gorge `claude/arena-mh3` (on 245-unify; play-aline.sh builds from `wt-arena-mh3` until it is merged into organic-local) |
| Merged build (exp 245) | gorge `claude/245-unify`: organic-local + the MH3/union work (217/227/228/234) + 193's repairs and 196's build stamp + the match-memory fix f93d3f49c3 + a8's tree with 154's C forward, 142, 251, 252 + 254 pprof. New switches are off by default (193's seen-card worlds: Config `seen_worlds`; input layout 2: `inputs`), so a7 and a8 should play as crowned: checked move for move by `245-parity` (`organic/parity_245.py`, reference `organic/liborganic-245ref.dylib` = the 214 tree + a move trace). A step fails once more than 0.2% of a process's games ended in a recovered engine panic (Config `panic_stop_frac`) |

## Previous

| Since | Bot | Evidence |
|---|---|---|
| 2026-12-24 | a9: 206's network + refitted opening rules + a8's search at cap 56 (details above); Battlesphere bot `a9-po` | 305: 0.5435 ± 0.0150 vs a8 (1,000 pairs) |
| 2026-12-20 to 2026-12-24 | a8: a7's network + exp 200's opening rules + play-out search with 202's look-ahead (details above); Battlesphere bot `a8-po` | 214: 0.553 [0.535, 0.571] vs the a7 crown at equal time (750 pairs) |
| 2026-12-16 to 2026-12-20 | a7 + cheap play-out search at τ 0.0067 (`organic/runs/170-retrain-corrected/pick/final`, no opening model; up to 144 play-outs per candidate, stop rule z 2; 64 in matches since 191); Battlesphere bot `a7-po` | 170/192: 0.533 ± 0.015 vs the a6 crown (990 pairs) |
| 2026-12-15 to 2026-12-16 | a6 + cheap play-out search at τ 0.0067 (`organic/runs/098-judge-credit/kaggle/J/final`); Battlesphere bot `a6-po`; checked 2026-12-15 | 158: 0.535 ± 0.013 vs a6 + the same search at τ 0.02 (955 pairs) |
| 2026-12-14 to 2026-12-15 | a6 + cheap play-out search at τ 0.02 (`organic/runs/098-judge-credit/kaggle/J/final`); Battlesphere bot `a6-po-t02` | 133: 0.519 ± 0.013 vs a5 + the same cheap search (1,000 pairs) |
| 2026-12-12 to 2026-12-14 | a5 + play-out search (`organic/runs/080-a5/L/final`; full 144 at crowning, cheap search from 2026-12-13); Battlesphere bot `a5-po` | 080: 0.517 ± 0.030 vs the a4 bot (200 pairs) |
| 2026-12-09 to 2026-12-12 | a4 + play-out search (144 per candidate, same settings); Battlesphere bot `a4-po` | 075: 0.560 ± 0.032 vs the a3 bot (200 pairs) |
| 2026-12-08 to 2026-12-09 | a3 + play-out search (144 per candidate, same settings); Battlesphere bot `a3-po` | 060: 0.545 ± 0.033 vs g011 at 5,000 sims (300 pairs) |
| 2026-12-05 to 2026-12-08 | g011 at about 5,000 sims (dirac/search with its hand-written heuristic; g line retired 2026-12-07) | 047/048: about 1 s per move; played in `./play/play.sh` |
