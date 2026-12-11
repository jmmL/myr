---
id: 2026-12-04_019_nc-capacity-scratch
date: 2026-12-04
agent: Opus
lane: exploit-pg
status: inconclusive
branch_or_commit: "same code as 2026-12-04_017_nc-noise-warm (exploit-next promoted to exploit/ after sp2b; sha256 prefixes recorded at launch)"
seed: "1 and 2 (64-wide controls); 1 (128-wide)"
budget_wall_h: "1.41 (13:26:35-14:51:11; budget 1.5)"
budget_cpu_h: "10.35 used (play+train 9.64 + evals ~0.71); caps r1 4.0, r2 4.0, w128 5.5"
games: 711000
records: 49921861
artifacts: exploit/runs/nc-r1, nc-r2, nc-w128
---

# Does a wider network raise the search-free plateau? (`nc` capacity, from scratch)

Split from the 2×2 factorial first registered as `017` at 11:58, under the user's 1.5 h default budget. The noise
question is in `2026-12-04_017_nc-noise-warm`.

## 0. Why, and the trade-off this design accepts
If the 64-wide trunk (one residual block, about 70k parameters outside the 524k-parameter card-hash lookup) caps what
search-free PPO can learn, a 128-wide trunk (about 185k) should reach a higher level. A wider network cannot be
warm-started from `sp1`, so it trains from scratch.

`sp1` only reaches its level at about `i0180`:

| `sp1` window | Mean |
|---|---|
| `i0150–i0200` | `0.5415 ± 0.0094` |
| `i0200–i0250` | `0.5529 ± 0.0092` |

So the horizon has to be at least 200, and a horizon short of the plateau compares how fast each network learns, not
where it levels off. A null result here therefore means "no gain by iteration H", not "capacity does not matter".

This experiment also gives a second estimate of the spread between seeds, and the check of `--overlap` against `sp1`.

## 1. Pre-Stated Hypothesis, Expected Delta and Decision Rule

### Arms
Run side by side at 3 workers each, with plain `sp1` PPO:
- entropy bonus `0.003`;
- clip `0.2`, 3 epochs, Adam `1e-4`;
- 1,000 games and a 1,024-record minibatch;
- `--overlap`;
- from scratch.

| Arm | Width (`d`=`ff`=`head_hidden`) | Seed |
|---|---:|---:|
| `nc-r1` | 64 | 1 |
| `nc-r2` | 64 | 2 |
| `nc-w128` | 128 | 1 |

### Horizon
- **H**, provisionally **250**, the same for every arm.
- At launch, a 3-iteration benchmark of `nc-w128` with the others running sets H to the largest multiple of 10 for
  which `nc-w128` plus its evals finishes in 1.4 h. Width 128 runs `dplay`'s generic kernels, so it is slower per
  decision than its size suggests.
- If H comes out below 200, the experiment is not run as registered: it comes back here, or goes to the user as a
  budget exception.

### Primary metric
- For each arm: the live network's mean of `sample-vs-bot` and `sample-vs-g011p` over the last 6 evals, `H−50…H`
  (`≈ ±0.009` per arm).
- **Capacity effect W** = `w128` − mean(`r1`, `r2`)
- **Seed spread S** = |`r1` − `r2`|, pooled with `017`'s S when both exist.
- **Overlap check** = mean(`r1`, `r2`) − `sp1` on the same window (`0.5529` for H = 250; `0.5415` for H = 200).
- W counts as **real** if its lower bound (eval noise only) is above 0 **and** W > 2·`σ_seed`.

### Prediction
W = **+0.01** (about 20% real); S ≈ 0.01; overlap check within ±0.015.

Why so small: `sp1`'s plateau arrives early and stays flat while its entropy keeps falling, which looks more like a
limit of the learning signal than of capacity.

### Decision rule
| Outcome | Next |
|---|---|
| W real | Capacity binds. Run `sp5` scaling next (width and depth), and writing a 128-lane SIMD kernel becomes worthwhile. |
| W's upper bound < +0.01 | No capacity gain by H. Don't spend on scaling until something else moves the plateau. |
| Otherwise | `inconclusive`. |
| Overlap check below −0.02 and beyond `2·σ_seed` | Drop `--overlap` and re-run `017`'s controls without it before trusting `017`. |

**Verdict:** `diagnostic`. With `017`, this orders Track A's queue:

| `017` (noise) | `019` (capacity) | Next |
|---|---|---|
| real | not real | `sp3` (variance reduction) |
| not real | real | `sp5` (scaling) |
| real | real | both levers together |
| not real | not real | `sp4` (opponent pool) or exploration |

### Secondary (diagnostic, not deciding)
- Iterations needed to reach 0.53, per arm.
- Throughput of width 128 against 64 (CPU-s per iteration and per decision).
- Alarms only: entropy, KL, value loss.

## 2. Setup & Reproducibility
- **Queued 13:05 (user: "queue up an experiment for after sp2b ends"):** `exploit-next/queue_019.sh`, run in the
  background, does the following without a further prompt:
  1. waits for `sp2b` to exit, and launches nothing if `sp2b` is still running after 4.5 h or a `nc-*` run folder
     already exists;
  2. archives `sp2b`'s scripts in `exploit/attic/2026-12-04_011-sp2b-scripts/` and promotes `exploit-next/` into
     `exploit/` (the binary stays `gorge-exploit-next/bin/dplay`);
  3. mounts a 6 GB RAM disk;
  4. benchmarks the three arms together for 7 iterations, with evals at iterations 0, 3 and 6, in
     `exploit/runs/nc-019-bench/`;
  5. sets H and the per-arm CPU caps (1.5× the measured CPU per iteration × (H+1)), writes them to
     `exploit/runs/nc-019-launch.json`, and launches the arms below. If H < 200 it exits without launching.
  
  Its log is `exploit/runs/nc-019-queue.log`, and the sha256 hashes of the promoted scripts are recorded there.
- **Code:** as `017`. A width-128 export passes the parity check against PyTorch on trained weights (2026-12-04 11:57:
  max logit difference `2.4e-9` over 2,048 records).
- **Shards:** all three arms on the RAM disk (`exploit/ramdisk.sh up 6`; about 1.7 GB per arm).
- **Launch record (2026-12-04 13:26:35):**
  - **Promotion (13:23:11).** sp2b's scripts are archived with hashes matching `011`'s registration. Promoted
    sha256:
    - `exploit/pg.py` c6005222a50ea891
    - `exploit/xp.py` b0da58ba58c987ca
    - `exploit/eval.py` 165bfb6f4771cec7 (unchanged)
    - `exploit/gaps.py` d217545ef0f09a27 (unchanged)
    - `exploit/ramdisk.sh` deecc9e4f59b3fd9
    - `gorge-exploit-next/bin/dplay` f35d8832db8913c2
  - **Benchmark** (3 arms together, 3 workers each, 7 iterations, `exploit/runs/nc-019-bench/`):

    | Arm | Wall-s / iteration | CPU-s / iteration | Max H |
    |---|---:|---:|---:|
    | `r1` | 15 | 35 | 318 |
    | `r2` | 15 | 35 | 317 |
    | `w128` | 15 | 53 | 312 |

    The resulting values are in `exploit/runs/nc-019-launch.json`:
    - **H = 250**, the pre-registered maximum;
    - **caps:** `r1` 4.0, `r2` 4.0, `w128` 5.5 CPU-h (play+train).
  - **Hiccup, no effect on the runs:** the queue's launch step failed at 13:26. macOS bash 3.2 strips braces from
    a heredoc nested in `<( )`, so the horizon script never ran and nothing launched. I computed the same values
    from the finished benchmark with `exploit-next/queue_019_horizon.py`, and launched the identical commands with
    `exploit-next/launch_019.sh`. The queue script now calls the file.
  - **Startup:** iteration-0 parity is exact in all three arms. The 6 GB RAM disk holds the shards.
  - **Expected finish:** about 14:35.
- **Commands:**
  ```bash
  exploit/ramdisk.sh up 6
  for a in "r1 1 64" "r2 2 64" "w128 1 128"; do set -- $a
    nohup draft-zero/.venv/bin/python exploit/gaps.py --run exploit/runs/nc-$1 --mode selfplay --init scratch \
      --games 1000 --minibatch 1024 --width $3 --workers 3 --seed $2 \
      --iters 251 --scratch /Volumes/exploit-scratch --overlap --ent-coef 0.003 \
      --evals bot:sample:10,g011p:sample:10 --eval-pairs 300 --eval-seed 20000 \
      --plateau-keys sample-vs-bot,sample-vs-g011p --plateau-window 5 --plateau-gain 0.02 --plateau-min-iter 250 \
      --hours 1.4 --max-cpu-hours 5 > /dev/null 2>&1 &
  done
  ```
  `251`, `250` and the caps are replaced by H+1, H and the benchmarked per-arm caps.
- **Stops:** as `017`. If pauses push past 1.5 h, the arms are scored at the last iteration all three reached.
- **Hidden-information check:** the same feature inputs and redacted view; only the width changes. `PASS` by
  construction; `gym/gate.sh --check-hidden` will be run on the final `nc-w128` checkpoint.

## 3. Compute Budget & Throughput
Wall time 1.41 h (13:26:35–14:51:11), all three arms side by side on 10 cores (4 performance, 6 efficiency).

| Arm | Stopped at | Wall (h) | CPU (h) play+train | CPU (h) evals | Games | Records | CPU-s / iteration |
|---|---|---:|---:|---:|---:|---:|---:|
| `nc-r1` | `i0250`, horizon | 1.35 | 2.92 | ~0.21 | 250,000 | 18,025,400 | 42 |
| `nc-r2` | `i0250`, horizon | 1.30 | 2.83 | ~0.22 | 250,000 | 16,836,710 | 41 |
| `nc-w128` | `i0210`, `--hours 1.4` | 1.41 | 3.89 | ~0.28 | 211,000 | 15,059,751 | 66 |
| **Total** | | **1.41** | **9.64** | **~0.71** | **711,000** | **49,921,861** | |

- **CPU, play+train:** `play_cpu_s` plus `train_s` from each `status.json`, as in `011`.
- **CPU, evals:** the evals' recorded wall time × 3 workers, an approximation; 300-pair sample evals take about 5 s
  each.
- **Per game:** self-play costs about **0.025 CPU-s per game** at width 64 (0.04 with training), against 0.08 before
  the evaluator-reuse change. Width 128 costs about 0.047 for play alone; per iteration it is 1.6× the 64-wide arms.

**The horizon benchmark was too optimistic.** It measured iterations 0–6 at 15 s per iteration for every arm. Later
iterations took about 19 s at width 64 and about 25 s at width 128. So `nc-w128` reached the 1.4 h wall limit at
`i0210`, not `i0250`. There were two causes:
- later iterations cost more: records per game rise from about 72 to 78, and training is the serial step with
  `--overlap`;
- Neon's arena server (`playbots`) paused every arm about 11 times for 23 s, about 4 min in all.

**Lesson for the queue:** scale benchmarked iteration times by about 1.6 before setting H, or benchmark later
iterations. This is now noted for `017` below.

## 4. Game-Play Evaluation Results
**Deviation from the registration:** the registered window is `H−50…H` with H = 250. `nc-w128` stopped at `i0210`.
Applying the registered fallback ("scored at the last iteration all three reached"), the primary window is
**`i0160–i0210`**: the last 6 evals all three arms share. The registered fallback names pauses as the cause, not a
benchmark underestimate, but the rule is the same. The controls' own `i0200–i0250` window is reported as a secondary.

Opponents `bot` and `g011p` (`g011` raw prior); `sample` mode; dev-eval split, seed 20000; 300 seat-swapped pairs per
eval. Values are the live network's mean of the two opponents over 6 evals (12 scores), ± 95% CI from eval noise only.

### Primary, window `i0160–i0210`
| Arm | Score |
|---|---|
| `nc-r1` (64, seed 1) | `0.5601 ± 0.0094` |
| `nc-r2` (64, seed 2) | `0.5675 ± 0.0093` |
| `nc-w128` (128, seed 1) | `0.5638 ± 0.0093` |
| controls' mean | `0.5638 ± 0.0066` |
| `sp1` on the same window, for reference | `0.5444 ± 0.0094` |

- **Capacity effect W = `+0.0001 ± 0.0114`**, range `[−0.0114, +0.0115]`.
- **Seed spread S = 0.0074**, so `σ_seed` = 0.007 (the floor) and 2·`σ_seed` = 0.014.
- With the seed spread added to the interval, W is `[−0.020, +0.020]`.

**Pre-registered rule:**
- "real" needs a lower bound above 0 and W > 0.014. Neither holds.
- "upper bound < +0.01" misses by 0.0015 (+0.0115).
- So the outcome is **`inconclusive`**, with the point estimate at zero.

Per opponent (`i0160–i0210`):

| Opponent | `r1` | `r2` | `w128` | `sp1` |
|---|---:|---:|---:|---:|
| `bot` | 0.539 | 0.551 | 0.541 | 0.530 |
| `g011p` | 0.582 | 0.584 | 0.587 | 0.559 |

### Secondary, controls on the registered window `i0200–i0250`
- `r1` `0.5542 ± 0.0094`; `r2` `0.5667 ± 0.0093`; S = 0.0124.
- Overlap check: controls − `sp1` (`0.5529`) = **`+0.0075 ± 0.0113`**.
- On `i0160–i0210`, the overlap check is `+0.0193 ± 0.0114`.
- Neither is below −0.02, so `--overlap` does not cost strength, and `017` can use it.
- The new pipeline's controls sit at or a little above `sp1`, a single seed on the old pipeline. The gap is within
  about two seed spreads.

### Trajectory (mean of the two opponents)
| Iteration | `r1` | `r2` | `w128` | `sp1` |
|---|---:|---:|---:|---:|
| 0 | 0.166 | 0.166 | 0.166 | 0.166 |
| 40 | 0.438 | 0.436 | 0.444 | 0.479 |
| 80 | 0.511 | 0.508 | 0.494 | 0.511 |
| 120 | 0.537 | 0.531 | 0.548 | 0.520 |
| 160 | 0.558 | 0.566 | 0.558 | 0.536 |
| 200 | 0.563 | 0.574 | 0.563 | 0.547 |
| 240 | 0.556 | 0.572 | – | 0.545 |

- First eval at or above 0.53: `w128` at `i0100`, `r1` at `i0110`, `r2` at `i0120`, `sp1` at `i0100`.
- The wider network learns no faster and levels off at the same place.
- Iteration-0 evals are identical across arms, as they must be with zero-initialised heads.

No search evals were run. This screen was registered on sample evals only.

## 5. Diagnostics
- **Entropy stays higher in the wider network:** at `i0200` it is 0.438 for `w128` against 0.280 (`r1`) and 0.357
  (`r2`); 0.377 at `i0209`. The extra entropy does not show up as strength.
- **KL per iteration** 0.007–0.011, with `w128` at the top of that range. Clip fraction about 0.08.
- **Value loss** 0.37–0.41 in all arms. No divergence.
- **Plateau stops:** both controls finished at `i0250` with the window gain at or below zero (`r1` −0.0099, upper
  bound +0.0046; `r2` −0.0020, upper bound +0.0123). Both had levelled off by about `i0180`, as `sp1` did.
- **Stalls and errors:** `r1` 7 stalls, `r2` 18, `w128` 58; 0 errors.
- **Hidden-information check:** `gym/gate.sh --check-hidden` passes on all three final networks
  (`DENSE_W` 92, `RAW_W` 100, `OPT_DENSE_W` 28).

  | Network | sha256 prefix |
  |---|---|
  | `nc-r1/learner.dzgw` | `d6de414ff870e664` |
  | `nc-r2/learner.dzgw` | `023b1b3dd84604c0` |
  | `nc-w128/learner.dzgw` | `04b1ad6fb46232d8` |

  The script hashes match the launch record.

## 6. Verdict & Follow-Up
**Verdict: `inconclusive` under the pre-registered rule; the point estimate is zero.**

Doubling the trunk width (about 70k to about 185k parameters outside the hashed card table) did not raise the level
search-free PPO reaches by iteration 210: W = `+0.0001`, range `[−0.011, +0.012]`.
- A capacity gain of +0.02 or more by this horizon is ruled out, even with the seed spread included.
- A gain of +0.01 is not ruled out.
- The wider network keeps more entropy and learns about as fast.

As registered, a null at this horizon says "no gain by iteration 210", not "capacity never matters". In particular it
cannot speak to longer training or to a different training signal.

**What it means for the queue (decision table with `017`):**
- `019` reads as "capacity is not real", or at best a small effect. That leaves the rows where `017` decides: `sp3`
  (variance reduction) if noise binds, otherwise `sp4` (opponent pool) or exploration.
- `sp5` scaling and a 128-lane SIMD kernel are **not** worth spending on now.
- A bigger network overnight is not justified by this result.

**Seed spread, measured for the first time on Track A:** S = 0.007 (`i0160–i0210`) and 0.012 (`i0200–i0250`), so
`σ_seed` ≈ 0.007–0.009. A single-seed difference under about 0.02 cannot be told from seed noise. Every Track A keep
needs at least 2 seeds, or a predicted effect above 0.02.

**Consequences for `017` as registered:** with these measured times, `nc-g4` (4,000 games and 4× the training
records per iteration) costs about 60–75 s per iteration. Training is the serial step: about 0.24 ms per record
across 3 epochs, against about 78k records per 1,000 games. That puts its 1.4 h horizon near 70 iterations, below the
registered minimum of 100. So `017` cannot run as registered inside 1.5 h. It needs one of:
- a budget exception (about 3 h for H = 150);
- a smaller arm (2,000 games; less noise reduction);
- or a replacement.
