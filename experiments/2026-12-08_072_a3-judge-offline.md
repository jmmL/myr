---
id: 2026-12-08_072_a3-judge-offline
date: 2026-12-08
agent: Claude
lane: search-az
status: discard
branch_or_commit: "mtg-rl main (organic/judge.py, new)"
seed: 72
budget_wall_h: 4
budget_cpu_h: 20
games: 81921
records: 2742826
artifacts: organic/runs/072-judge/
---

# Cheap judge test: does a bigger, value-only model predict a3's games better than a3's own value head?

Asked by the user (2026-12-08), from [FIVE_DOLLAR_PLAN_2026-12-08.md](FIVE_DOLLAR_PLAN_2026-12-08.md), "Bigger leaps"
option 1. Play-out search (the crowned bot) scores 84% of its imagined games with a3's value head (060). A separate,
bigger model called once per imagined game (a "judge") would cost ~1.6x per imagined game at 10x a3's size. This
test only asks whether a bigger judge predicts results better. No games are scored.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** a value-only model ~12x a3's compute per token (d 128, 4 layers, ff 512), trained on a stream of
  fresh a3 self-play games, predicts held-out game results better than a3's value head, and better than a value-only
  model of a3's size trained the same way (so the gain is capacity, not just training focus).
- **Arms (all value-only, same minibatches in the same order):**
  - `S`: a3's size (d 64, 2 layers, 4 heads, ff 128), from scratch;
  - `B`: d 128, 4 layers, 4 heads, ff 512, from scratch;
  - `F`: a3's weights, value head fine-tuned with the rest (tells whether a3's value is undertrained).
  - Reference: a3's value head unchanged.
- **Expected delta:** `B` Brier 0.008 below a3's on held-out decks (copied to INDEX `predicted`).
- **Deployment mode:** none here. This is a screen deciding only whether to build the game test (judge inside
  play-out search vs the crowned bot at 1 s per move). Prediction error never decides a keep (AGENTS.md §3).
- **Screen rule (pre-stated):** build the game test if `B` beats a3 by >= 0.005 Brier (95% CI excluding 0) and beats
  `S` by >= 0.003. If `F` or `S` match `B`, the gain is training, not size: try the cheaper fix (a3 value
  fine-tune) in the game test instead. If nothing beats a3 by 0.005, park the judge.

## 2. Setup & Reproducibility
- **Data:** a3 (`organic/runs/055-wide/final.pt`) plays both seats with its raw sampled policy, mulligans by a3,
  on the 28,366 train-split decks; 1 in 4 decisions kept; target = result for the deciding seat (+1 win, -1 loss,
  0 draw/stall/cap); positions wait in RAM until their game ends, then enter a 200k-position buffer.
- **Held-out set:** 3,000 games on the 3,150 eval-split decks (never trained on), seed 7201, 1 in 8 decisions, with
  a3's own value recorded at the same forward pass.
- **Metric:** Brier score of p = (v + 1) / 2 vs result (1 / 0 / 0.5), overall and by turn (1-4, 5-8, 9-12, 13+);
  arm minus a3 paired by position, 95% CI by bootstrap over held-out games.
- **Training:** Adam, lr 3e-4 (`F`: 1e-4), minibatch 512 on MPS, MSE on tanh value (= 4 x Brier).
- **Stops:** 4 wall-h; plateau: `B`'s held-out Brier fails to improve by 0.001 over 6 evals; 20 CPU-h.
- **Hidden-information check:** the judge reads the same redacted view as a3 (tokens and globals from the env's
  observation; no options needed); the target is the game result only.
- **Exact command:** see the log below.

## 3. Compute Budget & Throughput
- **Wall time:** 3.05 h for the final run (stopped by the plateau rule, not the 4 h cap), plus 0.29 h for the aborted
  first launch. **CPU:** 2.21 CPU-h measured by the run (process CPU time; self-play on 3 threads, training on the
  Mac's GPU), plus 0.18 for the aborted launch.
- **Games:** 78,921 a3 self-play training games (10,994,432 decisions, 2,742,826 kept as training positions) plus
  3,000 held-out games (51,259 positions).
- **Training:** 5,358 updates of 512 positions per arm, so each arm saw about 2.7 M positions, roughly one pass over
  the data. Updates took ~0.74 s for all three arms; game generation sped up near the end, once 070 had finished
  (54k games at 2.65 h, 79k at 3.05 h).

## 4. Game-Play Evaluation Results
None by design (screen only).

## 5. Diagnostics & Mechanism Findings
**Final held-out Brier** (lower is better; 0.25 = a coin flip; 95% CI bootstrapped over the 3,000 held-out games):

| Model | Overall | Turns 1-4 | 5-8 | 9-12 | 13+ | Minus a3 (95% CI) |
|---|---:|---:|---:|---:|---:|---|
| a3's value head (reference) | 0.1447 | 0.2261 | 0.1953 | 0.1524 | 0.1098 | |
| `F` (a3, fine-tuned) | 0.1443 | 0.2267 | 0.1958 | 0.1512 | 0.1093 | -0.0004 [-0.0019, +0.0010] |
| `S` (a3's size, from scratch) | 0.1529 | 0.2384 | 0.2055 | 0.1575 | 0.1182 | +0.0082 [+0.0057, +0.0105] |
| `B` (~12x compute, from scratch) | 0.1542 | 0.2377 | 0.2063 | 0.1592 | 0.1199 | +0.0095 [+0.0070, +0.0119] |

**Over time** (every 12 min; Brier minus a3's):

| Hours | Games | `S` | `B` | `F` |
|---:|---:|---:|---:|---:|
| 0.24 | 5,753 | +0.0257 | +0.0256 | +0.0011 |
| 0.45 | 10,490 | +0.0199 | +0.0172 | +0.0007 |
| 0.85 | 14,623 | +0.0141 | +0.0163 | -0.0005 |
| 1.45 | 24,550 | +0.0145 | +0.0127 | +0.0004 |
| 1.85 | 33,076 | +0.0121 | **+0.0091** (B's best) | -0.0005 |
| 2.45 | 47,720 | +0.0169 | +0.0146 | -0.0012 |
| 3.05 | 78,921 | +0.0082 | +0.0095 | -0.0004 |

Full series in `organic/runs/072-judge/log.jsonl` (15 evals).

- **The bigger model was no better than the a3-sized one on the same data.** `B` and `S` trade places from one eval to
  the next, inside the ~0.004 swing between evals, and finish 0.0013 apart in `S`'s favour. Four times the width and
  depth bought nothing measurable at this amount of data.
- **Neither from-scratch model caught a3.** Both ended ~0.009 worse, flattening from about 1.9 h on. a3's value head
  learned from far more games (all of 055's training), so this part is a data gap, not evidence against size.
- **More of a3's own games did not improve a3's value head.** `F` stayed within ±0.0012 of a3 all run (final -0.0004,
  CI spans 0), at lr 1e-4 for ~2.7 M fresh positions. On game-result targets, a3's value head looks already as good
  as this kind of data makes it.
- **Where the error is:** early turns. At turns 1-4 every model sits near 0.23, close to a coin flip's 0.25; by turn
  13+ it is ~0.11. All arms rank the turn buckets the same way, and `B` is worse than a3 in every bucket.
- **First launch overfitted** (log above): with 1 in 2 decisions kept and up to 4 passes, `F` got worse than a3
  (0.1627). The relaunch at 1 in 4 and one pass fixed that.
- **Limit of this test:** "bigger doesn't help" holds only for ~79k games trained once. 044 found bigger models do
  learn more given enough data. A fair size test at a3's data volume would need either a much longer run or starting
  `B` from a copy of a3's value predictions (distillation) and then training on results.

## 6. Verdict & Follow-Up
- **Verdict: discard (park the judge),** by the pre-stated rule: nothing beat a3 by 0.005 (`B` was 0.0095 *worse*,
  CI excluding 0), and `B` did not beat `S`. `F` matched a3 rather than beating it, so the "cheaper fix" branch (a3
  value fine-tune in the game test) has nothing to test either.
- **Prediction calibration:** predicted `B` 0.008 *below* a3; observed 0.0095 *above*. Miss.
- **What it means for the bot:** training a separate judge on game results, at Mac-evening scale, does not give
  play-out search a better scorer. The value head is not short of size or of more of the same games.
- **Not started (would need the user's call):**
  - a size test at fair data, with `B` distilled from a3 first (an evening on the Mac);
  - training the value on the search's own estimates instead of only the result (068's idea), which changes the
    target rather than the model, and which helped the g line.

## Log

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-08 12:26 UTC: arm main started (pid 31191): draft-zero/.venv/bin/python organic/judge.py --out organic/runs/072-judge --keep 2 --threads 3 --hours 4 --cpu-hours 20
- 12:26 UTC: launched `nice -n 10 experiments/run_logged.sh 2026-12-08_072_a3-judge-offline main -- draft-zero/.venv/bin/python organic/judge.py --out organic/runs/072-judge --keep 2 --threads 3 --hours 4 --cpu-hours 20` (keep 1 in 2 and 3 threads instead of the registered 1 in 4 and 2: the smoke was generation-bound at ~140 positions/s on the loaded machine). Smoke (40 held games, 2 evals) ran clean: a3 held-out Brier 0.066 overall, 0.160 at turns 1-4, 0.002 at 13+.
- 2026-12-08 12:44 UTC: arm main-r1 started (pid 33297): draft-zero/.venv/bin/python organic/judge.py --out organic/runs/072-judge --keep 4 --ratio 1 --threads 3 --hours 4 --cpu-hours 20
- 12:44 UTC: **aborted the first launch after eval 1** (843 updates, 1,623 games): keep 1 in 2 with up to 4 passes over each position meant each game's result was trained on ~256 times, and the run was limited by the 4-pass rule, not by game generation. Held-out Brier: a3 0.1447; S 0.1933; B 0.2015; F 0.1627 (a3 fine-tuned got *worse*, the overfitting signature). Files kept in `organic/runs/072-judge/aborted-r4/`.
- 12:44 UTC: relaunched as arm `main-r1`: `--keep 4 --ratio 1` (each position trained on ~once; ~16 games per update), otherwise unchanged.
- 2026-12-08 15:48 UTC: arm main-r1 exited 0 after 3.05 wall-h
- 2026-12-08 15:48 UTC: last arm exited: INDEX status set to needs-writeup
