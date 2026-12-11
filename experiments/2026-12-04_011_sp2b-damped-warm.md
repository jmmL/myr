---
id: 2026-12-04_011_sp2b-damped-warm
date: 2026-12-04
agent: Opus
lane: exploit-pg
status: discard
branch_or_commit: "gorge-exploit/exploit-local @ a4c5542f19; exploit/ unversioned (pg.py sha256 prefix recorded at launch, §2)"
seed: 0
budget_wall_h: 2.09
budget_cpu_h: "7.60 play+train + 4.84 evals = 12.44 (cap 20 play+train)"
games: 250000
records: 16112549
artifacts: exploit/runs/sp2b
---

# Track A P1 (rerun): Ataraxos-style damping with a warm EMA reference (`sp2b`)

## 1. Pre-Stated Hypothesis & Expected Delta
- **Baseline:** `sp1` (`2026-12-04_008`): plain outcome-only PPO in search-free self-play, same network, seed, deals
  and evals.
- **Hypothesis:** damping the policy update makes outcome-only self-play learn a better search-free policy at equal
  data. The damping is two terms:
  - a reverse KL to the policy that collected the data (`beta_coll=0.05`);
  - a reverse KL to a parameter EMA of the learner, decaying `0.01→0.005` over 200 iterations. The EMA's decay is
    `min(0.95, (t+1)/(t+5))`, so it does not sit on the random start.

  The expected mechanism is slower entropy collapse, without the `sp2` brake toward random play.
- **Single change vs `sp1`:** the two KL terms above, plus the EMA they need.
  - Everything else is held: entropy bonus `0.003` constant, PPO clip 0.2, 3 epochs, Adam `1e-4`, 1,000 games per
    iteration, seed 0, train deals, eval deals.
  - Dropping the belief table from search-free games changes no game and no record (verified, see `009` §5b). It only
    cuts CPU.
- **Primary metric, fixed before launch:** the mean of the **live** network's `sample-vs-bot` and `sample-vs-g011p`
  over the 11 evals `i0150…i0250`. `sp1` scored **`0.5472 ± 0.0068`** on the same window.
- **Expected delta:** **`+0.02`** (hypothesis), giving `≥ 0.567`.
- **Decision rule** on the difference with its 95% interval (`≈ ±0.010`):

  | Outcome | Condition |
  |---|---|
  | `keep` | lower bound > 0 |
  | `discard` | upper bound < +0.01 |
  | `inconclusive` | otherwise |

- **Caveat added after launch (11:58; the rule above is unchanged):** the `±0.010` covers eval noise only, not the
  spread between seeds. `017` measures that spread. If it exceeds `0.02`, this verdict is reported with that caveat,
  and a keep needs a second seed before it is relied on.
- **Secondary (diagnostic, not deciding):**
  - entropy at `i0200` (`sp1` 0.286; hypothesis > 0.35);
  - live `search-vs-g011s` at `i0200` and `i0250` (`sp1` 0.315 and 0.295);
  - the EMA network's evals against the live ones;
  - results at matched CPU as well as matched iterations. Per game, this run's CPU is about 3× lower than `sp1`'s
    because of the belief-table fix, so CPU-matched comparisons with `sp1` favour it for reasons unrelated to the
    hypothesis.
- **Opus's prior:** about 40% `keep`. Even warm, the damping may mostly slow learning rather than improve where it
  plateaus.

## 2. Setup & Reproducibility
- **Code:** `exploit/pg.py` and `exploit/xp.py` as of 2026-12-04 11:30. Changes since `sp2`:
  - the belief table is passed only when a seat searches;
  - EMA warm-up (`--ema-warmup 4`);
  - the reference log-probs are computed once per iteration (equal to the per-minibatch values to 0.0 in a check);
  - evals of either network (`vs:mode:every[:ema]`);
  - `--plateau-min-iter`;
  - `--max-cpu-hours` counts play plus training;
  - the known iteration-0 search eval is skipped on a scratch start.
- **Script sha256 prefixes at launch:** 8e3dbf5e746a9c96 exploit/pg.py; 00b5b9bd2077c4c6 exploit/xp.py; 165bfb6f4771cec7 exploit/eval.py; d217545ef0f09a27 exploit/gaps.py;
- **Exact command:**
  ```bash
  nohup draft-zero/.venv/bin/python exploit/gaps.py --run exploit/runs/sp2b --mode selfplay --init scratch \
    --games 1000 --workers 8 --seed 0 \
    --beta-coll 0.05 --beta-ref 0.01 --beta-ref-end 0.005 --decay-iters 200 \
    --ema-decay 0.95 --ema-warmup 4 --ent-coef 0.003 \
    --evals bot:sample:10,g011p:sample:10,bot:sample:10:ema,g011p:sample:10:ema,g011s:search:50,g011s:search:100:ema \
    --eval-pairs 300 --eval-seed 20000 \
    --plateau-keys sample-vs-bot,sample-vs-g011p --plateau-window 5 --plateau-gain 0.02 --plateau-min-iter 250 \
    --max-cpu-hours 20 > /dev/null 2>&1 &
  ```
- **Hidden-information check:** `PASS` by construction (same architecture as `sp1`). `gym/gate.sh --check-hidden`
  will be run on the final checkpoint.
- **Concurrent load (logged for the record):**
  - **11:40–11:54:** Opus ran verification jobs for the prepared pipeline (`exploit-next/`,
    `gorge-exploit-next/bin/dplay`) at 2–4 workers and lowest priority. In total, a few CPU-minutes of `dplay` and
    `pg.py`, a Go build, and a 3 GB RAM disk that was mounted and then removed.
  - These jobs never touched `sp2b`'s files or binary. They slow its wall time slightly but cannot change its games or
    records: those are seeded per deal, and `dplay`'s `cpu_s` counts only its own process.
- **Stops:**
  - the plateau stop, not before `i0250`, so the primary window is always complete;
  - 20 CPU-h of play plus training, about 600 iterations at the measured rate;
  - `gaps.py` pauses the run if a `gym/` or `gorge-up/` process starts.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | `2.09` in total (11:17:25–13:22:45) | `1.33` play+train; the rest is evals and 19 short `gaps.py` pauses (about 23 s each, for `play/bin/playbots`) |
| CPU time (h) | `7.60` play+train + `4.84` evals = `12.44` | play `26,336 s`, train `1,010 s`. Of the eval CPU, about 3.1 h is the 7 search evals (about 0.45 h each) and 1.7 h the sample evals |
| Games | `250,000` | 250 iterations of 1,000 games (`i0000–i0249`) |
| Records (learner decisions) | `16,112,549` | |
| Throughput | `0.105` CPU-s per game (play, recording on) | Above the `~0.08` smoke figure: this binary still built the evaluator per game, and the machine was shared with Codex's `016` and Opus's pipeline tests |
| Stalls / errors | `25` / `0` | |

- **Stopped at the user's request** at 13:22:45, once the `i0250` evals completed. The primary window was complete;
  the pre-registered plateau stop and the 20 CPU-h cap had not fired. This brought the run in line with the
  1.5-hour default budget the user set after launch (it ran 2.1 h).
- **Scripts:** the sha256 prefixes of `exploit/attic/2026-12-04_011-sp2b-scripts/` match the ones registered at
  launch (pg.py `8e3dbf5e746a9c96`, xp.py `00b5b9bd2077c4c6`, eval.py `165bfb6f4771cec7`, gaps.py
  `d217545ef0f09a27`). Binary: `gorge-exploit/bin/dplay`.
- **Hidden-information check:** `gym/gate.sh --check-hidden` **passes** on the final `learner.dzgw` and `ema.dzgw`
  (DENSE_W 92, RAW_W 100, OPT_DENSE_W 28).

## 4. Game-Play Evaluation Results (dev-eval seed 20000, 300 pairs per eval)
**Primary (pre-registered):** the live network's mean of `sample-vs-bot` and `sample-vs-g011p` over the 11 evals
`i0150…i0250` (22 scores).

| Run | Window mean ± 95% CI |
|---|---|
| `sp2b` | `0.5381 ± 0.0067` |
| `sp1` | `0.5472 ± 0.0068` |
| **Difference** | **`−0.0091 ± 0.0096` → `[−0.0187, +0.0005]`** |

The interval covers eval noise only, not the spread between seeds (see §1).

**By opponent, same window:**

| Opponent | `sp2b` | `sp1` | Difference |
|---|---|---|---:|
| bot | `0.5209 ± 0.0093` | `0.5318 ± 0.0096` | −0.011 |
| `g011p` | `0.5552 ± 0.0097` | `0.5626 ± 0.0097` | −0.007 |

**Neighbouring windows:**

| Window | `sp2b` | `sp1` | Difference |
|---|---|---|---|
| `i0100–i0150` | `0.5247` | `0.5306` | `−0.006 ± 0.013` |
| `i0200–i0250` | `0.5448` | `0.5529` | `−0.008 ± 0.013` |

`sp2b` trails `sp1` slightly and consistently, without a separate interval excluding zero.

**EMA network:** its window mean is `0.5413 ± 0.0067`, `+0.003` over the live network. That is not significant.

**`search-vs-g011s`** (100 sims, RootLCB, `[sweep, split, loss]`):

| Iter | `sp2b` live | `sp2b` EMA | `sp1` |
|---:|---|---|---|
| 50 | `0.355 ± 0.030` [11,191,98] | — | `0.332 ± 0.029` |
| 100 | `0.322 ± 0.031` [11,171,118] | `0.355 ± 0.030` | `0.328 ± 0.032` |
| 150 | `0.332 ± 0.030` [8,183,109] | — | `0.355 ± 0.031` |
| 200 | `0.315 ± 0.030` [8,173,119] | `0.313 ± 0.031` | `0.315 ± 0.032` |
| 250 | `0.330 ± 0.030` [9,180,111] | — | `0.295 ± 0.031` |

Search transfer is indistinguishable from `sp1`. Both sit about 0.17–0.20 below 0.5 against the searched `g011`.

## 5. Diagnostics (alarms only, not deciding)
- **Entropy (sp2b vs sp1):**

  | Iter | `sp2b` | `sp1` |
  |---:|---:|---:|
  | 50 | 0.505 | 0.421 |
  | 100 | 0.366 | 0.361 |
  | 150 | 0.317 | 0.314 |
  | 200 | 0.304 | 0.286 |
  | 249 | 0.270 | 0.263 |

  The secondary target (> 0.35 at `i0200`) was **missed**. Damping slowed the early collapse, but by `i0100` entropy
  had joined `sp1`'s path.
- **The pull toward the EMA reference grew weaker as the run went on.** The reverse KL to the EMA network rose
  steadily (0.015 at `i0050`, 0.022 at `i0100`, 0.025 at `i0150`, 0.028 at `i0200`) while its coefficient decayed
  from 0.01 to about 0.006. The learner kept drifting away from its own average, which pulled toward no particular
  kind of play.
- **No pipeline faults:** 0 errors, 25 stalls in 250,000 games; every parity check `ok`.

## 6. Verdict & Follow-Up
- **Verdict: `discard`** under the pre-registered rule: the difference's upper bound, `+0.0005`, is below `+0.01`.
  Damping toward the collection policy (`0.05`) and toward a warm-started parameter EMA (`0.01→0.005`) does not
  raise where search-free outcome-only PPO levels off. The point estimate is slightly negative (`−0.009`). It also
  doesn't improve search transfer or hold entropy up past `i0100`.
- **Caveats:**
  - **Single seed.** `−0.009` may be within the spread between seeds, which `019` and `017` measure. The rule's
    outcome would only change if that spread were large *and* the true effect positive, which nothing here
    suggests.
  - **This is not a test of Ataraxos.** It shares only the reverse KL to the collection policy and ratio clipping.
    It differs from Ataraxos in five ways:
    1. its reference is the learner's own EMA, where Ataraxos uses a fixed near-uniform "magnet";
    2. its learning rate is constant, not power-law annealed;
    3. it runs 3 epochs per batch, not 1;
    4. it has no advantage filtering;
    5. it uses Monte Carlo returns, not λ-returns.

    Ataraxos also runs about 70× more transitions per iteration. The result says "damping toward a self-EMA doesn't
    help". It says nothing about the Ataraxos recipe.
- **Follow-up:**
  - Damping toward a self-EMA leaves the Track A queue.
  - Future runs drop the EMA network, which saves CPU and eval time.
  - Candidate for registration (not yet registered): a faithful Ataraxos-update screen (annealed magnet over
    candidate actions, power-law learning rate, 1 epoch, advantage filtering, λ-returns) against plain PPO, 2 seeds
    each, in one 1.5-hour slot.
