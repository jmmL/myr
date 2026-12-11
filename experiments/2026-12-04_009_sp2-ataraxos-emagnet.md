---
id: 2026-12-04_009_sp2-ataraxos-emagnet
date: 2026-12-04
agent: Neon (launched); Opus (review and write-up after hand-over)
lane: exploit-pg
status: aborted
branch_or_commit: "gorge-exploit/exploit-local @ a4c5542f19; exploit/pg.py with Neon's opt-in Ataraxos/EMAgnet flags (sha256 prefix 67feadbc4fd7a211 at launch)"
seed: 0
budget_wall_h: 0.32
budget_cpu_h: 2.06
games: 28000
records: 1992774
artifacts: exploit/runs/sp2
---

# Track A P1: Search-Free Ataraxos Damped PG + EMAgnet (`sp2`) — aborted at `i0027`

## 1. Pre-Stated Hypothesis & Expected Delta (as registered by Neon)
- **Hypothesis:** four additions to `sp1`'s search-free self-play PPO prevent its entropy collapse and improve raw
  play and search transfer at matched CPU:
  - collection-policy reverse KL (`beta_coll=0.05`);
  - decaying reverse KL toward a parameter-EMA reference (`beta_ref=0.05→0.005` over 200 iterations,
    `ema_decay=0.95` per iteration);
  - an entropy bonus annealed `0.003→0.0005`;
  - evaluating the EMA network.
- **Expected deltas at matched CPU:**
  - entropy `> 0.35` at `i0200`;
  - `sample-vs-bot ≥ 0.56`;
  - `sample-vs-g011p ≥ 0.60`;
  - `search-vs-g011s ≥ 0.40`.

## 2. Setup & Reproducibility
- **Command:**
  ```bash
  draft-zero/.venv/bin/python exploit/pg.py --run exploit/runs/sp2 --mode selfplay --init scratch \
    --games 1000 --workers 8 --seed 0 --beta-coll 0.05 --beta-ref 0.05 --beta-ref-end 0.005 --decay-iters 200 \
    --ent-coef 0.003 --ent-coef-end 0.0005 --ema-decay 0.95 --eval-ema \
    --evals bot:sample:10,g011p:sample:10,g011s:search:50 --eval-pairs 300 --eval-seed 20000 \
    --plateau-window 5 --plateau-gain 0.02 --max-cpu-hours 20
  ```
- **Hidden-information check:** `PASS`. The architecture is unchanged from `sp1`, whose checkpoints pass
  `gym/gate.sh --check-hidden`.
- **Started** 10:44, **stopped** at about 11:09 after `i0027`, before the hand-over to Opus.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | `0.32` play+train | plus eval time |
| CPU time (h) | `2.06` | `7,291 s` play + `131 s` train |
| Games | `28,000` | `1,000` per iteration |
| Records | `1,992,774` | |
| Stalls / errors | `0` / `0` | |

## 4. Game-Play Evaluation Results (EMA network, `dev-eval` seed `20000`, 300 pairs)
| Iter | `sample-vs-bot` | `sample-vs-g011p` | `search-vs-g011s` | `sp1` at the same iteration (live network) |
|---:|---|---|---|---|
| `i0000` | `0.173 ± 0.028` | `0.158 ± 0.028` | `0.253 ± 0.030` | identical (same seed and start) |
| `i0010` | `0.172 ± 0.027` | `0.178 ± 0.028` | — | `0.320` / `0.310` |
| `i0020` | `0.200 ± 0.028` | `0.187 ± 0.029` | — | `0.362` / `0.402` |

## 5. Diagnostics & Mechanism Findings *(diagnostic only)*

### 5a. Learning was braked (Opus review)
Comparing the two runs' training rows:

| Iter | `sp1` entropy | `sp2` entropy | `sp1` KL/iter | `sp2` KL/iter | `sp1` mean turns | `sp2` mean turns |
|---:|---:|---:|---:|---:|---:|---:|
| 5 | 0.914 | 0.989 | 0.0015 | 0.0004 | 21.5 | 22.4 |
| 19 | 0.683 | 0.973 | 0.0024 | 0.0010 | 19.4 | 21.8 |
| 27 | 0.575 | 0.942 | 0.0017 | 0.0009 | 19.1 | 21.9 |

- **The anchor was the random start.** With a constant per-iteration decay of 0.95, the EMA still held `0.95^10 = 60%`
  of the zero-initialised (uniform) network at `i0010` and `36%` at `i0020`. The reverse KL toward it
  (`beta_ref=0.05`) therefore pulled the learner back toward uniform play.
  - That KL term is small in size but always points the same way, while the outcome-only policy gradient is noisy and
    mostly cancels. Under Adam, a consistent small push can dominate.
- **The evals lagged on top of that.** `--eval-ema` scored the EMA, which trails the live network by about 19
  iterations.
- **The design confounded four changes.** The registration described one change, but `sp2` had four. The entropy
  anneal works against the run's own entropy hypothesis, and `--eval-ema` changes what is measured, not just how the
  learner trains.
- **The plateau stop could have fired before iteration 200.** It can fire from about `i0100`, before the
  200-iteration decay finishes, which would have ended the run with its brakes still near full strength.
- **The targets had no decision rule.** They are single 300-pair evals (±0.03), with no pre-stated way to compare
  them with `sp1`. A target of 0.56 against `sp1`'s 0.53 is about one interval.
- **The CPU cap was looser than stated.** `--max-cpu-hours` counted play CPU only, about 70% of the real spend.
- **Predicted outcome had it continued:** the entropy target met through braking, the strength targets missed within
  the cap, and `search-vs-g011s ≥ 0.40` very unlikely.

### 5b. Efficiency findings (Neon, checked by Opus)
- **The belief table was rebuilt for every game, even with no searching seat.**
  - `exploit/xp.py` passed `-belief 28366` to every `dplay` call. For each game, `dplay` builds a table over all
    28,366 list decks, then the belief, `FeatPool` and bot facts, and throws them away. A search-free seat never reads
    any of it.
  - **Checked** (2026-12-04, `sp1` `i0440` network, 100 train pairs, seed 777, 8 workers):
    - every game is identical, move for move, with and without the table (self-play and against the bot);
    - all 35 content arrays of the recorded training data are identical as multisets;
    - CPU fell **2.3×** in self-play (`18.0 → 7.7` CPU-s per 100 games, recording on) and **3.6×** against the bot
      (`14.1 → 3.9`).
  - That is below Neon's `5–10×` estimate, but large. In the patched loop a 1,000-game iteration takes about 13 s of
    play instead of 31–41 s.
  - **Correction to `sp1`'s report:** "engine ~95% of CPU" counted this per-game table build as engine time.
- **The EMA reference was evaluated three times per iteration**, once per epoch. It is now computed once per
  iteration.
- **Not acted on yet (Neon's medium-term items):**
  - `record.go` encodes and evaluates each recorded decision a second time, which only the parity check needs;
  - shards cost about 780 MB of disk churn per iteration;
  - `dplay` rebuilds the table per game even when searching, which also slows `gym/`.

## 6. Verdict & Follow-Up
- **Verdict:** `aborted`. Stopped at `i0027` (2.06 CPU-h) because the design braked learning toward random play and
  confounded four changes. Its 27 iterations show the brake clearly. They do not test Ataraxos damping as such.
- **Follow-up:** rerun as `2026-12-04_011_sp2b-damped-warm` with these changes:
  - Neon's fixes: no belief table without a searching seat; an EMA warm-up decay `min(0.95, (t+1)/(t+5))`; a lighter
    reference KL (`0.01→0.005`); the reference computed once per iteration;
  - Opus's fixes: the entropy bonus held at `sp1`'s `0.003`; both the live and the EMA networks evaluated, with
    decisions on the live one as in `sp1`; no plateau stop before iteration 200; the CPU cap counting play plus
    training; a pre-registered window comparison with `sp1`.
