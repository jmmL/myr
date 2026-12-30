# Experiment summary, 3 to 30 December 2026

Self-play reinforcement learning for limited-format Magic: The Gathering on two sets, Foundations (FDN) and Modern Horizons 3 (MH3), on small compute.

- [`log.tsv`](log.tsv): one line per experiment that taught something, with date, verdict and figures.
- [`data/`](data/): match results, strength curves and per-deal-pair scores.

## 1. Where things stand (30 December)

- **Best bot: c2**, one network for both sets. With search it scores **52.46%** (95% range 51.69 to 53.23) against the previous champion, c1, over both sets: MH3 54.78% (53.61 to 55.94), Foundations 50.14% (49.13 to 51.14). The whole gain is on MH3.
- **Network:** 2 attention layers, 64 wide. It had 272,962 stored weights from a3 through the 4 million game run (206). c2 stores 560,578: 132,866 in the part that reads the board and scores moves, 366,080 in the encoder that turns card descriptions into vectors, and 61,632 in per-card vectors (963 cards x 64). Making the earlier network deeper or wider did not help (experiments 083, 197).
- **Strength still grows steadily with games,** about 20 Elo per doubling without search, with no clear plateau up to 8 million further joint games (experiment 334). That was measured before c2; FDN has since been flat under a 70% MH3 training mix (section 6).
- **Against other bots (c1, with search):** 92.8% on FDN and 95.6% on MH3 against the hand-written bot that ships with the `gorge` engine (experiment 367). The MH3 figure used older, incomplete deck lists that never deal 84 draftable cards, so it is not the strength on the full set. Searched moves in these matches averaged 1.4 s (FDN) and 2.3 s (MH3).
- **Against people:** no controlled match has been run.

## 2. How results are measured

- **Deal pairs.** Each pair replays the same decks and shuffles with seats swapped. Score: 1 for both wins, 0.5 for a split, 0 for both losses. Ranges are 95% unless stated.
- **Held-out decks** are never used in training.
- **"Raw"** means the network plays with no search. **"Search"** means play-out search at about 1 second a move or less.
- **Opening rules** are keep, redraw and put-back-card rules fitted to a network. They are worth 1.2 to 2.1 points, so compare raw scores only when both sides have them or neither does.
- **Ladder rows are not all comparable.** Engine, deck lists and switches changed over the month. Each row says what it used.
- **Hidden information.** Bots see only what their seat may see. Early leaks were found and fixed, and the deciding match affected was replayed (146, 161).

## 3. Champions

| Bot | Date | What changed | Deciding result |
|---|---|---|---|
| g011 | 3–4 Dec | First baseline: AlphaZero-style training with tree search on a small network | 0.057 short of its first milestone |
| a3 + play-out search | 7 Dec | Policy-gradient self-play (PPO), no search in training; play-outs at play time | 54.5 ± 3.3% v g011 at 1 s a move |
| a4 | 9 Dec | 194k more games | 56.0 ± 3.2% v a3 with search |
| a5 | 12 Dec | Continued training | 51.7 ± 3.0% v a4 with search (kept as no worse) |
| a6 | 14 Dec | Continued training with a sharper training signal | 51.3 ± 1.3% v a5 with search |
| a7 | 16 Dec | Retrained after engine corrections | about 53.3 ± 1.5% v a6 with search |
| a8 | 20 Dec | Opening rules plus a one-step look-ahead player inside search | 55.3% (53.5 to 57.1) v a7's setup at equal time |
| a9 | 23 Dec | 4 million more games | 54.35% (52.85 to 55.85) v a8 |
| a10 | 24 Dec | Bundle of small search gains (Foundations) | 50.86% (50.24 to 51.49) v a9 |
| K2 | 24 Dec | MH3 specialist line: joint training, search and MH3 opening rules | 53.8% (51.9 to 55.8) v its predecessor on MH3 |
| c1 | 26 Dec | 8 million more joint games, average of the last five saves | 53.05 ± 1.57% over a10 (FDN) and K2 (MH3); this range is at 2.797 standard errors |
| c2 | 30 Dec | 5.2 million more games, 70% MH3, first to train on every draftable MH3 card | 52.46% v c1 |

"a" bots were Foundations bots; "c" bots play both sets.

## 4. What worked

| Finding | Evidence |
|---|---|
| Policy-gradient self-play without search beat AlphaZero-style training and could keep improving | 050–055, 060 |
| Play-out search at play time adds a lot | 72.5% v the raw network at only 16 play-outs a move (060) |
| More games | 4M v 3M saves: +4.7 ± 1.6 Elo (206); 8M v 4M: +13.6 ± 1.9 Elo (334) |
| Averaging the last few saves | +1.0 point over the last save (341) |
| Early stopping of search on each move | Same strength with about 15% of the play-outs (126) |
| Simple opening rules fitted to the network | 51.6% raw v the same network without them (117); in every champion since a8 |
| Learning from only the most useful third of positions | 2.2x games an hour, each about as informative (339) |
| One network for two sets | No loss on FDN while learning MH3 (239, 301) |
| Card descriptions plus per-card vectors | Removing per-card vectors costs 5.8 points (218) |
| Speed engineering | Network forward in C or vector code 1.9x to 2.2x; C forward plus caching 2.5x per searched move; 16-bit learning on an L4 2.26x the learning step (154, 252, 295, 369) |

## 5. What did not work, at this scale

These are results for this set-up (small network, millions rather than billions of games), not general claims.

- **Training on search's choices.** Gumbel-style search self-play collapsed (173). Fitting the network to search's overrules never beat the start (185, 189). Held-out fit to the overrules stayed at 18 to 22% whatever the network size (183). The share of search's gain recovered grew only about 0.8 points per doubling of data (198).
- **Bigger or different networks.** Wider, deeper, extra attention between moves, relation-aware attention and incoming-target messages: all level or unresolved (083, 182, 197, 208, 338). The attention results come from short runs and carry wide ranges.
- **Cheaper or learned judges** of positions and moves (072, 166, 213, 275, 330).
- **Longer look-ahead, more worlds, trees.** Longer play-out horizons, root-parallel trees, tree search over later choices and whole-turn plans did not pay at equal time (062, 176, 204, 290, 324).
- **Training tricks:** fork training (164) and luck-corrected scoring (168). Helper critics to steady the gradient did not meet their marks but are not disproved (350, 384).
- **Knowing the hidden cards.** Even perfect knowledge of the opponent's hand was worth only about 3 points to this bot (194), and a belief head added nothing measurable (174). Newer opponent deck lists did not clearly improve prediction of the opponent's instants; their effect on strength was not measured (380).
- **Exploiters.** A network trained only against a frozen champion gained little (53.3%, experiment 077).

## 6. Known weaknesses of the current bots

- **Casting creatures before combat** is usually right: forcing them after combat lost 2.8 points (371).
- **Gap to human card performance on MH3:** 25 cards give c1 reliably less, and 37 more, than they give people. Training on every card closed about 40% of the card gaps. Blue-red decks remain furthest behind (399).
- **Foundations has stalled** under a 70% MH3 training mix: no gain over 5.2 million games. The mix is the suspected cause, not a measured one (355).

## 7. Open and planned (not finished on 30 December)

More games from c2 on GPUs (403), repaired network inputs (398), repaired blocking (376–378), a draft and deck-building bot (390, 391), attention biased by board links, wider feed-forward and per-zone weights (404–406). None of these has a result yet.

## 8. Lessons about measuring

- A gain under about 2 points needs thousands of deal pairs. Several early "positive" ideas could not be told from zero.
- Stopping a match early at a planned look slightly overstates the win.
- Timing on a busy machine is unreliable: a speed-up measured at 6.6% there was 3.5% on a quiet repeat (263).
- Forecasts of experiment gains ran high on average.

## Credits and data

Engines: `dirac` and `gorge`, used for play and rules. Deck lists and human statistics derive from the public [17Lands data sets](https://www.17lands.com/public_datasets) (CC BY 4.0). Magic: The Gathering is the property of Wizards of the Coast; this is an unofficial research project.
