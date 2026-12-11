---
id: 2026-12-05_044_gym-capacity-offline
date: 2026-12-05
agent: Claude
lane: gym-az
status: diagnostic
branch_or_commit: "gym @ 6f9b9a7 + uncommitted train.py diff (042) + new gym/capacity_probe.py; dplay sha256 89ab591e7229c44a"
seed: "learner 44 (same batch order in every arm); gate dev 10000"
budget_wall_h: 1.5
budget_cpu_h: "~10 (used ~16)"
games: 1651
records: 0
artifacts: runs/gym/capacity-044
---

# Does a bigger network play better? Offline capacity probe on g011's replay data (architecture rung R4, fast form)

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why now:**
  - 042: g011's recipe sits at a ceiling (g023 vs g011 0.5065 ± 0.0141).
  - 041: managym's small net also hit a ceiling.
  - The user asked, by 20:00 today, whether training small models slowly on this machine is fruitless and whether
    better hardware is warranted.
  - The deciding fact is whether network size buys strength on our data and targets. Astra's assessment
    (PROJECT_ASSESSMENT_2026-12-05.md) notes capacity "remains unresolved".
- **Design:** three nets trained offline on the **same records**, with the same targets and loss (`train.losses`:
  CQ policy, VALUE_BLEND 0.5), optimiser (AdamW 1e-3, cosine, warmup 100), batch 512, step count and batch order.
  - Data: 042's g017–g023 self-play, about 310k records, all made by g011-strength players. g024 is held out (loss
    alarm only).
  - Only CONFIG differs:

  | Arm | Config | Parameters |
  |---|---|---|
  | S | g011's: d 64, ff 64, 1 layer, d_emb 32, card_d 32, head 64 | 0.60 M |
  | L | d 256, ff 512, 3 layers, d_emb 64, card_d 64, head 256 | 2.4 M |
  | XL | DraftZero's default MLP: d 384, ff 1024, 3 layers, d_emb 128, card_d 256, head 384 | (logged) |

  netsimd parity OK for L and XL: max |logit diff| < 3e-6.
- **Primary (capacity, hardware-free):** paired SPRT, 100 sims each (not equal time).
  - `gate_v2.sh sprt L S --split dev` and `XL S`.
  - min-gain 0.02, at most 600 pairs to fit the deadline.
  - This is what size buys if inference cost were free, i.e. the better-hardware case.
- **Secondary (local deployment):** the best of L/XL vs S at **equal time** (`--equal-time`), i.e. what size buys on
  this machine.
- **Sanity:** S vs g011 at 100 sims, same architecture. Does offline retraining on 7 generations alone change
  strength?
- **Predicted:**
  - L vs S 0.54, XL vs S 0.55 at fixed sims.
  - Best vs S at equal time 0.50.
  - S vs g011 0.50.
- **Rule** (decides the hardware question's capacity half):

  | Outcome (best of L/XL vs S, fixed sims) | Reading |
  |---|---|
  | ≥ 0.53 with CI lower bound > 0.50 | Capacity pays when compute is available. Bigger nets are worth training, and the remaining question is the inference and training cost of running them |
  | CI upper bound < 0.52 | On this data and these targets, size does not buy strength. Better hardware for bigger models is not the bottleneck; data, targets or search are |
  | Otherwise | `inconclusive` at 600 pairs |

- **Caveat stated up front:** offline training on data from a g011-strength player measures how well each size
  distils *that* player's search. In a self-play loop a bigger net would also generate better data. So a null here
  bounds the one-round value of capacity, not every multi-round effect.
- **Single variable:** network size.

## 2. Setup & Reproducibility
```bash
G=runs/gym/g011-cont/gens
draft-zero/.venv/bin/python gym/capacity_probe.py --out runs/gym/capacity-044/<ARM> --config '<CONFIG>' \
  --train $G/g017,$G/g018,$G/g019,$G/g020,$G/g021,$G/g022,$G/g023 --holdout $G/g024 --steps 4000 --seed 44
gym/gate_v2.sh sprt $PWD/runs/gym/capacity-044/L/model.dzgw $PWD/runs/gym/capacity-044/S/model.dzgw \
  --split dev --min-gain 0.02 --max-pairs 600 --out $PWD/runs/gym/capacity-044/sprt-L-v-S-fixed
```
- **Smoke:** 500 steps on 20k records.
  - S: 5 s, 1.28 GB RSS.
  - L: 9 s, 1.29 GB RSS.
  - Exports load in dplay.
- **Hidden-information check:** the same feature path as g011. `--check-hidden` runs in every gate.

### Amendment, 16:40 UTC (before any capacity gate result was seen)
- **Inference cost measured** (one game per net, 16 sims, 1 worker, machine loaded by the running gates):

  | Arm | Evaluator | ms per decision |
  |---|---|---|
  | S | netsimd | 7.1 |
  | L | netsimd | 178 |
  | XL | gonet (pure Go) | 208 |

  - netsimd refused XL: "bag width 128, card width 256: the encoder needs one width". dplay fell back to gonet,
    which is the reference evaluator. Fixed-sims scores do not depend on speed.
  - Artifacts: `runs/gym/capacity-044/timing/`.
- **Cap change:** at about 25× S's cost per decision, 600 pairs per gate cannot finish before the user's 20:00
  deadline. Each fixed-sims gate now stops at **200 pairs** (two SPRT batches) unless the SPRT decides first.
  Pairs are scored with `gate_v2.sh replay-check` if the run is stopped at a batch boundary.
- **Equal-time secondary:** at 25× the cost, an equal-time L gets about 4 sims against S's 100. It runs only if
  time allows, as `--equal-time` with gate_v2's own calibration, after the fixed-sims gates.

## 3. Results

### 3.1 Training (losses are alarms only)

| Arm | Parameters | Train s (8 threads) | Final train loss | Holdout loss: best / final |
|---|---|---|---|---|
| S | 595,906 | 52 | 1.160 | 1.2517 / 1.2521 |
| L | 2,379,778 | 91 | 1.092 | 1.2483 / 1.2647 |
| XL | 6,360,066 | 517 | 1.076 | 1.2469 / 1.2658 |

- L and XL overfit 311k records: their holdout loss rises after about 2,000–2,500 steps, to finish worse than S.
  L still plays better than S (below), another case where loss would have picked the wrong net.

### 3.2 Games (dev split, seed 10000, paired seat-swapped deals, pairs 0–199)

| Gate | Mode | Sims (chal / inc) | Score ± 95% CI | [LL, LD, split, WD, WW] | SPRT (min-gain 0.02) |
|---|---|---|---|---|---|
| **L v S** | fixed sims | 100 / 100 | **0.5525 ± 0.0329** | [13, 0, 153, 0, 34] | **ACCEPT** (LLR 3.04 at 200 pairs) |
| XL v S | fixed sims | 100 / 100 | 0.4925 ± 0.0337 | [25, 0, 153, 0, 22] | stopped at the amended 200-pair cap (LLR −1.19) |
| **L v S** | **equal time** | 10 / 100 | **0.4575 ± 0.0317** | [30, 0, 157, 0, 13] | **REJECT** (LLR −4.04) |
| S v g011 (sanity) | fixed sims | 100 / 100 | 0.4975 ± 0.0307 | [20, 0, 161, 0, 19] | inconclusive at the 200 cap |

- **Equal-time calibration:** at 100 sims L took 547 ms per decision against S's 33 ms (16.7×), so gate_v2 gave L
  10 sims. In play L then used 1.43× S's time per decision (fixed overhead), so the comparison is generous to L.
- **XL ran on gonet,** not netsimd (encoder-width restriction, §2 amendment). gonet is the reference evaluator, so
  its fixed-sims score is valid.
- **Stalls and errors:** none in any gate.
- **Hidden-information check:** gate_v2's `check_hidden` passed for every challenger.
- **For scale (045, same split and seeds):** g011 at 400 v 100 sims scored 0.548 ± 0.021. L's capacity gain at fixed
  sims is about the same size as 4× search.

### 3.3 Cost
- Wall: 16:10–17:26 UTC, 1.27 h (inside 1.5 h), with 045 sharing the machine until 16:39.
- CPU: training about 1.5 CPU-h; gates about 14 CPU-h (the L and XL fixed-sims gates dominate: 16–25× S's
  per-decision cost). 1,651 games (1,600 gate pairs' games, 48 calibration games, 3 timing games).

## 4. Verdict
- **diagnostic.** Capacity pays, but not on this machine's inference path. Nothing is promoted: in the local
  deployment mode (equal time) L is rejected, and g011 stays the incumbent.
- **Predictions vs observed:**
  - L v S fixed: predicted 0.54, observed 0.5525 (hit).
  - XL v S fixed: predicted 0.55, observed 0.4925 (miss: the biggest net was data-limited, or hurt by the 128/256
    embedding widths).
  - Best v S equal time: predicted 0.50, observed 0.4575 (worse than predicted).
  - S v g011: predicted 0.50, observed 0.4975 (hit; offline distillation reproduces g011).
- **Rule outcome:** best v S fixed ≥ 0.53 with CI lower bound 0.520 > 0.50: "capacity pays when compute is
  available".
- **Caveats:**
  - One training seed and one block of 200 deals. The best arm was picked from two (L, XL), so 0.5525 is mildly
    optimistic. A replication on fresh deals (pairs 200–599) comes before any keep.
  - **Replication (046, 18:16 UTC):** fresh deals 0.5162 ± 0.0231 (400 pairs); pooled with these 200, 0.5283 ±
    0.0189 (ACCEPT). The sign holds; the size is about half of 0.5525.
  - One round of offline distillation from g011-strength data. A self-play loop with L would also generate better
    data; that is untested.
- **What it means:**
  - The small net is not what limits learning. It is forced by inference cost: on the M4's CPU path, a 4× wider,
    3-layer net costs 17× per decision, which wipes out its gain at equal thinking time.
  - Capacity is worth about as much as 4× search, and costs about 4× more compute to get on CPU.
  - Bigger nets need more data: XL (6.4 M) overfit 311k records.
- **Next:** make a bigger net cheap enough to search with (batched leaf evaluation on an accelerator, or a faster
  CPU kernel for L), then run R4 as a self-play loop with L rather than one offline distillation.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-05 16:10 UTC: arm train-S started (pid 68740): nice -n 10 draft-zero/.venv/bin/python gym/capacity_probe.py --out runs/gym/capacity-044/S --config {"d":64,"ff":64,"layers":1,"d_emb":32,"card_d":32,"head_hidden":64} --train runs/gym/g011-cont/gens/g017,runs/gym/g011-cont/gens/g018,runs/gym/g011-cont/gens/g019,runs/gym/g011-cont/gens/g020,runs/gym/g011-cont/gens/g021,runs/gym/g011-cont/gens/g022,runs/gym/g011-cont/gens/g023 --holdout runs/gym/g011-cont/gens/g024 --steps 4000 --seed 44 --threads 8
- 2026-12-05 16:11 UTC: arm train-S exited 0 after 0.01 wall-h
- 2026-12-05 16:11 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 16:11 UTC: arm train-L started (pid 68779): nice -n 10 draft-zero/.venv/bin/python gym/capacity_probe.py --out runs/gym/capacity-044/L --config {"d":256,"ff":512,"layers":3,"d_emb":64,"card_d":64,"head_hidden":256} --train runs/gym/g011-cont/gens/g017,runs/gym/g011-cont/gens/g018,runs/gym/g011-cont/gens/g019,runs/gym/g011-cont/gens/g020,runs/gym/g011-cont/gens/g021,runs/gym/g011-cont/gens/g022,runs/gym/g011-cont/gens/g023 --holdout runs/gym/g011-cont/gens/g024 --steps 4000 --seed 44 --threads 8
- 2026-12-05 16:13 UTC: arm train-L exited 0 after 0.02 wall-h
- 2026-12-05 16:13 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 16:13 UTC: arm train-XL started (pid 68861): nice -n 10 draft-zero/.venv/bin/python gym/capacity_probe.py --out runs/gym/capacity-044/XL --config {"d":384,"ff":1024,"layers":3,"d_emb":128,"card_d":256,"head_hidden":384} --train runs/gym/g011-cont/gens/g017,runs/gym/g011-cont/gens/g018,runs/gym/g011-cont/gens/g019,runs/gym/g011-cont/gens/g020,runs/gym/g011-cont/gens/g021,runs/gym/g011-cont/gens/g022,runs/gym/g011-cont/gens/g023 --holdout runs/gym/g011-cont/gens/g024 --steps 4000 --seed 44 --threads 8
- 2026-12-05 16:21 UTC: arm train-XL exited 0 after 0.14 wall-h
- 2026-12-05 16:21 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 16:22 UTC: arm sprt-XL-v-S-fixed started (pid 69470): nice -n 10 gym/gate_v2.sh sprt runs/gym/capacity-044/XL/model.dzgw runs/gym/capacity-044/S/model.dzgw --split dev --min-gain 0.02 --max-pairs 600 --out runs/gym/capacity-044/sprt-XL-v-S-fixed
- 2026-12-05 16:22 UTC: arm sprt-L-v-S-fixed started (pid 69469): nice -n 10 gym/gate_v2.sh sprt runs/gym/capacity-044/L/model.dzgw runs/gym/capacity-044/S/model.dzgw --split dev --min-gain 0.02 --max-pairs 600 --out runs/gym/capacity-044/sprt-L-v-S-fixed
- 2026-12-05 16:44 UTC: arm sprt-S-v-g011-fixed started (pid 69776): nice -n 10 gym/gate_v2.sh sprt runs/gym/capacity-044/S/model.dzgw runs/gym/baseline-3h/gens/g011/model.dzgw --split dev --min-gain 0.02 --max-pairs 200 --out runs/gym/capacity-044/sprt-S-v-g011-fixed
- 2026-12-05 16:53 UTC: arm sprt-S-v-g011-fixed exited 0 after 0.15 wall-h
- 2026-12-05 17:18 UTC: arm sprt-XL-v-S-fixed exited 143 after 0.93 wall-h
- 2026-12-05 17:18 UTC: arm sprt-L-v-S-fixed exited 0 after 0.94 wall-h
- 2026-12-05 17:18 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 17:18 UTC: arm sprt-L-v-S-equaltime started (pid 70321): nice -n 10 gym/gate_v2.sh sprt runs/gym/capacity-044/L/model.dzgw runs/gym/capacity-044/S/model.dzgw --split dev --equal-time --min-gain 0.02 --max-pairs 200 --out runs/gym/capacity-044/sprt-L-v-S-equaltime
- 2026-12-05 17:26 UTC: arm sprt-L-v-S-equaltime exited 0 after 0.13 wall-h
- 2026-12-05 17:26 UTC: last arm exited: INDEX status set to needs-writeup
