# Experiment Log

Every experiment run during the development of **Myr** is preserved here—including retired approaches (search-guided `g`-line, search-free `exploit`, and `managym` comparisons) whose code and checkpoints were pruned from the lean public repository. Failed, null, and aborted runs are kept alongside wins.

## Summaries & Interactive Views

- **[Crowned Bot](../CROWNED_BOT.md)** — Current strongest bot (`a4 + play-out search`) and promotion history.
- **[Interactive Dials Map](dials/index.html)** — Visual map of every design knob tested and what worked.
- **[Project Overview](overview/index.html)** — High-level interactive walkthrough of the project.
- **[Machine-Readable Index](INDEX.tsv)** — Full tab-separated registry with predictions, compute budgets, and observations.

### Design Reviews & Milestones (`reviews/`)

| Document | Topic |
|---|---|
| [META_REVIEW_2026-12-05.md](reviews/META_REVIEW_2026-12-05.md) | First 3-day meta-review (consolidating onto `dirac`, 1 s/move deployment budget) |
| [PROJECT_ASSESSMENT_2026-12-05.md](reviews/PROJECT_ASSESSMENT_2026-12-05.md) | Assessment of early search-guided and search-free approaches |
| [ARCHITECTURE_PLAN_2026-12-05.md](reviews/ARCHITECTURE_PLAN_2026-12-05.md) | Network architecture options across engines |
| [HARDWARE_VERDICT_2026-12-05.md](reviews/HARDWARE_VERDICT_2026-12-05.md) | Local Mac vs. cloud compute bottleneck analysis |
| [ORGANIC_PLAN_2026-12-06.md](reviews/ORGANIC_PLAN_2026-12-06.md) | Design of the `a`-line all-decisions policy on `dirac` |
| [ORGANIC_ROADMAP_2026-12-06.md](reviews/ORGANIC_ROADMAP_2026-12-06.md) | Follow-up roadmap from `a1` through `a4` |
| [SEARCH_REVIEW_2026-12-07.md](reviews/SEARCH_REVIEW_2026-12-07.md) | Why play-out search beat tree search on `a3` |
| [ELO_DESIGN_2026-12-07.md](reviews/ELO_DESIGN_2026-12-07.md) | Cross-line Elo rating ladder design |
| [FIVE_DOLLAR_PLAN_2026-12-08.md](reviews/FIVE_DOLLAR_PLAN_2026-12-08.md) | Low-budget cloud GPU/CPU options for search-guided data |
| [EXPERIMENT_LOG_EARLY.md](reviews/EXPERIMENT_LOG_EARLY.md) | Early narrative log for `g000–g011` and `gym/` calibration |
| [gym-results.tsv](reviews/gym-results.tsv) | Raw screening table for retired `gym/` Arms 1–3 |

## All Experiments (86 logged)

| # | Date | Approach | Outcome | Summary & Key Result |
|---|---|---|---|---|
| [001](2026-12-03_001_dirac-bench-and-local-e1.md) | 2026-12-03 | bench+draftzero+gym-az | `diagnostic` | **dirac bench and local e1** — - |
| [002](2026-12-03_002_gym-baseline-3h.md) | 2026-12-03 | g-line (search-guided, retired) | `keep` | **gym baseline 3h** — - |
| [003](2026-12-04_003_gym-tier1-eval-pilots.md) | 2026-12-04 | evaluation / tooling | `diagnostic` | **gym tier1 eval pilots** — - |
| [004](2026-12-04_004_gym-tier2-arms-1-to-3.md) | 2026-12-04 | g-line (search-guided, retired) | `discard` | **gym arm1 vblend0** — 0.405 (SPRT reject) |
| [005](2026-12-04_004_gym-tier2-arms-1-to-3.md) | 2026-12-04 | g-line (search-guided, retired) | `inconclusive` | **gym arm2 decoupled windows** — -0.0025 (SPRT inconclusive) |
| [006](2026-12-04_004_gym-tier2-arms-1-to-3.md) | 2026-12-04 | g-line (search-guided, retired) | `discard` | **gym arm3 pcr** — - |
| [007](2026-12-04_007_exploit-x1-and-sp1-ppo.md) | 2026-12-04 | exploit (search-free, retired) | `aborted` | **exploit x1 aborted** — - |
| [008](2026-12-04_007_exploit-x1-and-sp1-ppo.md) | 2026-12-04 | exploit (search-free, retired) | `discard` | **exploit sp1 ppo** — 0.34-0.36 vs g011s |
| [009](2026-12-04_009_sp2-ataraxos-emagnet.md) | 2026-12-04 | exploit (search-free, retired) | `aborted` | **sp2 ataraxos emagnet** — - |
| [010](2026-12-04_010_sp3-gae-vrpo.md) | 2026-12-04 | exploit (search-free, retired) | `aborted` | **sp3 gae vrpo** — withdrawn before launch: exploit lane paused by user 2026-12-05 (gym-only training) |
| [011](2026-12-04_011_sp2b-damped-warm.md) | 2026-12-04 | exploit (search-free, retired) | `discard` | **sp2b damped warm** — -0.009, entropy 0.30 |
| [012](2026-12-04_012_draftzero-gnn-evaluator-smoke.md) | 2026-12-04 | evaluation / tooling | `crash` | **draftzero gnn evaluator smoke** — - |
| [013](2026-12-04_013_draftzero-gnn-embedded-smoke.md) | 2026-12-04 | evaluation / tooling | `diagnostic` | **draftzero gnn embedded smoke** — - |
| [014](2026-12-04_014_draftzero-gnn-sample-smoke.md) | 2026-12-04 | evaluation / tooling | `diagnostic` | **draftzero gnn sample smoke** — - |
| [015](2026-12-04_015_draftzero-gnn-belief-smoke.md) | 2026-12-04 | evaluation / tooling | `diagnostic` | **draftzero gnn belief smoke** — - |
| [016](2026-12-04_016_dirac-sampled-checkpoint-round-robin.md) | 2026-12-04 | evaluation / tooling | `diagnostic` | **dirac sampled checkpoint round robin** — +0.047 |
| [017](2026-12-04_017_nc-noise-warm.md) | 2026-12-04 | exploit (search-free, retired) | `diagnostic` | **nc noise warm** — +0.035 |
| [018](2026-12-04_018_spellbench-draftzero-round-robin.md) | 2026-12-04 | evaluation / tooling | `diagnostic` | **spellbench draftzero round robin** — DraftZero 4-0 vs sp1 (adapter bug, 030) |
| [019](2026-12-04_019_nc-capacity-scratch.md) | 2026-12-04 | exploit (search-free, retired) | `inconclusive` | **nc capacity scratch** — +0.000 |
| [020](2026-12-04_020_spellbench-terminal-turn-audit.md) | 2026-12-04 | evaluation / tooling | `diagnostic` | **spellbench terminal turn audit** — - |
| [021](2026-12-04_021_checkpoint-soup.md) | 2026-12-04 | evaluation / tooling | `discard` | **checkpoint soup** — -0.018 / 0.000 |
| [022](2026-12-04_022_belief-seen-card-prior.md) | 2026-12-04 | g-line (search-guided, retired) | `aborted` | **belief seen card prior** — - |
| [023](2026-12-04_023_oracle-aux-heads.md) | 2026-12-04 | g-line (search-guided, retired) | `aborted` | **oracle aux heads** — - |
| [024](2026-12-04_024_managym-w64l2-smoke.md) | 2026-12-04 | benchmark | `diagnostic` | **managym w64l2 smoke** — - |
| [025](2026-12-04_025_managym-idle-throughput.md) | 2026-12-04 | benchmark | `diagnostic` | **managym idle throughput** — - |
| [026](2026-12-04_026_managym-spellbench-engine.md) | 2026-12-04 | benchmark | `diagnostic` | **managym spellbench engine** — - |
| [027](2026-12-04_027_g2-confirm.md) | 2026-12-04 | exploit (search-free, retired) | `diagnostic` | **g2 confirm** — A: +0.039/+0.035; B: -0.004 |
| [028](2026-12-04_028_neutral-adapter-handicap.md) | 2026-12-04 | evaluation / tooling | `diagnostic` | **neutral adapter handicap** — refuted in direction |
| [029](2026-12-05_029_managym-w64l2-fdn-train.md) | 2026-12-05 | managym (benchmark, retired) | `diagnostic` | **managym w64l2 fdn train** — 0.20; 0.935 |
| [030](2026-12-05_030_managym-adapter-fidelity.md) | 2026-12-05 | evaluation / tooling | `keep` | **managym adapter fidelity** — - |
| [031](2026-12-05_031_managym-trophy-schedule.md) | 2026-12-05 | managym (benchmark, retired) | `discard` | **managym trophy schedule** — 0.515 h2h; -0.005 vs heuristic |
| [032](2026-12-05_032_managym-schedule-seed1.md) | 2026-12-05 | managym (benchmark, retired) | `diagnostic` | **managym schedule seed1** — met (0.505; +0.015/+0.010) |
| [033](2026-12-05_033_managym-autopay.md) | 2026-12-05 | managym (benchmark, retired) | `discard` | **managym autopay** — 0.225/0.22 vs heuristic; 0.500/0.515 h2h |
| [034](2026-12-05_034_managym-cross-lane-bridge.md) | 2026-12-05 | benchmark | `diagnostic` | **managym cross lane bridge** — - |
| [035](2026-12-05_035_managym-batch-size.md) | 2026-12-05 | managym (benchmark, retired) | `discard` | **managym batch size** — 0.11, 0.34 |
| [036](2026-12-05_036_managym-epochs2.md) | 2026-12-05 | managym (benchmark, retired) | `discard` | **managym epochs2** — 0.145/0.205 vs heuristic; 0.520/0.540 h2h |
| [037](2026-12-05_037_managym-streams128.md) | 2026-12-05 | managym (benchmark, retired) | `discard` | **managym streams128** — 0.22 vs heuristic; 0.535 h2h |
| [038](2026-12-05_038_policy-casts-ladder.md) | 2026-12-05 | evaluation / tooling | `discard` | **policy casts ladder** — A 0.395, B 0.495, F 0.47 |
| [040](2026-12-05_040_managym-vs-mheur-capacity.md) | 2026-12-05 | managym (benchmark, retired) | `diagnostic` | **managym vs mheur capacity** — vsm i60 0.010 vs heuristic, D -0.215 (cold-start reward collapse) |
| [039](2026-12-05_039_draftzero-dirac-lands.md) | 2026-12-05 | evaluation / tooling | `keep` | **draftzero dirac lands** — lands 0.538, nolands 0.000, D +0.538 |
| [041](2026-12-05_041_managym-warm-vs-mheur.md) | 2026-12-05 | managym (benchmark, retired) | `discard` | **managym warm vs mheur** — warm-vsm 0.230, sp-cont 0.225, D +0.005 (capacity/representation-bound at this scale) |
| [042](2026-12-05_042_g011-continue.md) | 2026-12-05 | g-line (search-guided, retired) | `discard` | **g011 continue** — g023 vs g011 0.5065 (ceiling at g011, not budget) |
| 043 | 2026-12-05 | g-line (search-guided, retired) | `aborted` | **gym belief aux head** — not run; superseded 2026-12-06 by 056 (organic guesser): its training-only target, hidden-info export check, leave-own-deck-out a… |
| [044](2026-12-05_044_gym-capacity-offline.md) | 2026-12-05 | g-line (search-guided, retired) | `diagnostic` | **gym capacity offline** — L v S fixed 0.5525±0.033 ACCEPT; XL v S fixed 0.4925±0.034; L v S equal-time (10 v 100 sims) 0.4575±0.032 REJECT; S v g011 0.4975… |
| [045](2026-12-05_045_gym-search-budget.md) | 2026-12-05 | g-line (search-guided, retired) | `diagnostic` | **gym search budget** — 400v100 0.548±0.021; 200v100 0.508±0.026; 85-87% pairs split |
| [046](2026-12-05_046_gym-capacity-replicate.md) | 2026-12-05 | g-line (search-guided, retired) | `diagnostic` | **gym capacity replicate** — fresh 200-599: 0.5162±0.0231 (inconclusive); pooled 600: 0.5283±0.0189 ACCEPT |
| [047](2026-12-05_047_gym-one-second-ladder.md) | 2026-12-05 | g-line (search-guided, retired) | `inconclusive` | **gym one second ladder** — A g011@5000 v @100 0.550±0.064 (50 pairs); B L@260 v g011@5000 0.490±0.059 (50 pairs) |
| [048](2026-12-05_048_gym-search-saturation.md) | 2026-12-05 | g-line (search-guided, retired) | `diagnostic` | **gym search saturation** — R2 1600v400 0.526±0.017 (600); R3 5000v1600 0.518±0.020 (400); not saturated by 1600 |
| [049](2026-12-06_049_engine-bakeoff.md) | 2026-12-06 | benchmark | `diagnostic` | **engine bakeoff** — dirac 1.7 ms/game & 13 us/decision, 80/80 decks; managym 5x slower, no mulligans; mtg-kernel 140x slower per game (rules-only-all… |
| [050](2026-12-06_050_organic-narrow.md) | 2026-12-06 | a-line (Myr policy) | `keep` | **organic narrow** — window vs hbot 0.643 (5 ckpts x 300 pairs, sampled), final greedy 0.688+-0.030; vs random 0.957; land drops 0.995; 221,587 games… |
| [051](2026-12-06_051_organic-narrow-continue.md) | 2026-12-06 | a-line (Myr policy) | `keep` | **organic narrow continue** — hbot window 0.706 (300 pairs); h2h vs 050 0.542 +-0.025 |
| [052](2026-12-06_052_organic-effect-fingerprint.md) | 2026-12-06 | a-line (Myr policy) | `aborted` | **organic effect fingerprint** — not run: closed unrun by the user 2026-12-07 |
| [053](2026-12-06_053_organic-vs-g011.md) | 2026-12-06 | a-line (Myr policy) | `diagnostic` | **organic vs g011** — closed list: raw 0.710 +-0.032; 100 sims 0.408 +-0.032 (open list 0.403) |
| [054](2026-12-06_054_organic-search.md) | 2026-12-06 | g-line (search-guided, retired) | `inconclusive` | **organic search** — step A (SeqDecl): 051+search vs g011@100: 8 sims 0.562, 32 0.585, 100 0.635; vs own raw 0.578/0.600/0.620. Step B (expert iterati… |
| [055](2026-12-06_055_organic-wide-decks.md) | 2026-12-06 | a-line (Myr policy) | `keep` | **organic wide decks** — 0.593 window vs start (300 pairs x5); hbot 0.733; old decks 0.483; g011 raw 0.762, g011@100 0.442 |
| [056](2026-12-06_056_organic-guesser-offline.md) | 2026-12-06 | g-line (search-guided, retired) | `diagnostic` | **organic guesser offline** — held-out: hand xent 4.07 v list 5.31 (-23%); removal Brier 0.228 v 0.271 (-15.7%); colours t1-3 0.633 v seen-count 0.588; random… |
| [057](2026-12-07_057_search-hidden-info-probes.md) | 2026-12-07 | g-line (search-guided, retired) | `diagnostic` | **search hidden info probes** — A clairvoyant 0.505±0.047; B oppfair 0.415±0.040; depth 100 sims 0.64 turns ahead, 5000 sims 1.42 |
| [058](2026-12-07_058_a3-search-vs-g011-100.md) | 2026-12-07 | g-line (search-guided, retired) | `diagnostic` | **a3 search vs g011 100** — 0.592 +-0.035 [89,177,34], 300 pairs held-out (first 100 = 1 s deals: 0.575); 0.28 wall-h, 0.9 CPU-h |
| [059](2026-12-07_059_a3-search-sims-scaling.md) | 2026-12-07 | g-line (search-guided, retired) | `diagnostic` | **a3 search sims scaling** — 0.585 +-0.040 [18,81,1], 100 pairs held-out (prediction 0.54 missed: a3's search is not saturated); 0.72 wall-h, 1.55 CPU-h |
| [060](2026-12-07_060_a3-playout-search.md) | 2026-12-07 | g-line (search-guided, retired) | `keep` | **a3 playout search** — 0.550+-0.024 vs a3 tree 1x560 at equal time (300 pairs, [43,244,13]); stage 3 vs g011 @5,000 (1 s): 0.545+-0.033 (300 pairs, [64,… |
| [061](2026-12-07_061_a3-vs-g011-560.md) | 2026-12-07 | g-line (search-guided, retired) | `diagnostic` | **a3 vs g011 560** — 0.555 +-0.057 [23,65,12], 100 pairs held-out (same deals: 100v100 0.575, 560v5000 0.510); 0.84 wall-h, 2.14 CPU-h |
| [062](2026-12-07_062_a3-rootpar-search.md) | 2026-12-07 | g-line (search-guided, retired) | `discard` | **a3 rootpar search** — C 0.440 +-0.065 [0,22,3] (25 pairs, stopped by hand); B 0.473 +-0.061 [9,53,13] (75 pairs, 3 h cap; 1 tree 0.494 on these deals).… |
| [063](2026-12-07_063_a3-playout-prior-temp.md) | 2026-12-07 | g-line (search-guided, retired) | `planned` | **a3 playout prior temp** — Idea from dirac/search's PriorTemp (no old code): soften a3's own odds inside the a-line's play-out search (060). Choice becomes… |
| [064](2026-12-07_064_a3-search-lands-wider.md) | 2026-12-07 | g-line (search-guided, retired) | `aborted` | **a3 search lands wider** — withdrawn: superseded by 060 (play-out search weighs every move incl. lands); old-stack tree not used |
| [065](2026-12-07_065_a3-go-inference.md) | 2026-12-07 | g-line (search-guided, retired) | `diagnostic` | **a3 go inference** — stopped at the speed rule: Go 8 goroutines only 1.20x faster than Python (307 vs 368 ms per decision at 144/cand; engine stepping… |
| [066](2026-12-07_066_a3-playout-halving.md) | 2026-12-07 | g-line (search-guided, retired) | `discard` | **a3 playout halving** — 0.495+-0.017 (200 pairs, [5,188,7]) a4+search halving vs equal allocation at the same play-outs: no gain; search choice saturated… |
| [067](2026-12-07_067_a4-search-targets-retry.md) | 2026-12-07 | g-line (search-guided, retired) | `aborted` | **a4 search targets retry** — never run; superseded by 2026-12-08_074 (its arms B/C carry this idea) |
| [068](2026-12-07_068_a3-search-value-blend.md) | 2026-12-07 | g-line (search-guided, retired) | `aborted` | **a3 search value blend** — never run; superseded by 2026-12-08_074 (its arms B/C carry this idea) |
| [069](2026-12-07_069_a3-speed-trainer-go.md) | 2026-12-07 | benchmark | `keep` | **a3 speed trainer go** — (A) update 1.56x (one MPS epoch 74.0 -> 47.5 s, loaded machine, same outputs); (B) Go a3 + tree search 3.2x per game at 100 sims,… |
| [070](2026-12-08_070_a3-playout-fill-budget.md) | 2026-12-08 | g-line (search-guided, retired) | `aborted` | **a3 playout fill budget** — 0.51 +-0.034 over 50 pairs [2,47,1] (stopped by the user; 47 of 50 pairs split) |
| [071](2026-12-08_071_a3-playout-par-step.md) | 2026-12-08 | benchmark | `keep` | **a3 playout par step** — Go 8 216 ms/decision (1.74x Python 4 at 376; old Go 8 360); not ~130: model work scales only 5.4x on 8 goroutines (4 fast + 6 slo… |
| [072](2026-12-08_072_a3-judge-offline.md) | 2026-12-08 | g-line (search-guided, retired) | `discard` | **a3 judge offline** — B minus a3 +0.0095 [+0.0070,+0.0119] (worse); S +0.0082; F (a3 fine-tuned) -0.0004 [-0.0019,+0.0010]; B no better than S at equal… |
| [073](2026-12-08_073_a3-neural-engine.md) | 2026-12-08 | benchmark | `diagnostic` | **a3 neural engine** — a3 ANE 60 us/pos (T32) / 118 (T64) at batch 128 vs Go one core ~320 (~4.7x routed); Go on 8 cores ~40 us wall, so ANE alone 0.6x;… |
| [074](2026-12-08_074_a4-search-targets.md) | 2026-12-08 | a-line (Myr policy) | `discard` | **a4 search targets** — B vs A 0.458+-0.027, C vs A 0.472+-0.026 (raw, 300 pairs): both fail; B window vs a3 0.489 falling. Control A (plain PPO 194k mor… |
| [075](2026-12-08_075_a4-deploy-check.md) | 2026-12-08 | a-line (Myr policy) | `keep` | **a4 deploy check** — 0.560+-0.032 (200 pairs, [35,154,11]) vs crowned a3+search at equal settings: keep; 074-A final named a4, crowned as a4 + play-ou… |
| [076](2026-12-09_076_trainer-full-machine.md) | 2026-12-09 | a-line (Myr policy) | `keep` | **trainer full machine** — 2.9x (30k -> 86k games/h plain; hunter 156k): GPU alone (074 A shared it) + 8 length chunks; GPU+CPU split +4%, half precision/co… |
| [077](2026-12-09_077_a4-hunter.md) | 2026-12-09 | a-line (Myr policy) | `diagnostic` | **a4 hunter** — 0.533+-0.027 vs a4 raw (300 pairs, [45,230,25]); window 0.514; vs a3 0.562; plateau stop 1.85 h: a4 hard to exploit at this budge… |
| [078](2026-12-10_078_a4-part-swap.md) | 2026-12-10 | a-line (Myr policy) | `planned` | **a4 part swap** — Which half of a4 made the a3->a4 gain inside play-out search? Component swap (user-approved 2026-12-10): PlayoutJudge lets one mo… |
| [079](2026-12-10_079_a4-playout-turns.md) | 2026-12-10 | a-line (Myr policy) | `planned` | **a4 playout turns** — Do imagined games that look 4 turns ahead beat the crowned 2 turns at equal time (1 s per move)? Crowned bot (a4, 144 per candida… |
| [080](2026-12-10_080_a5-train.md) | 2026-12-10 | a-line (Myr policy) | `running` | **a5 train** — REFRESHED 2026-12-11 (user: 'try a refreshed 080'; first launch aborted, no results). a5 from a4, three arms trained ONE AT A TIM… |
| [081](2026-12-10_081_gemma-vs-a4.md) | 2026-12-10 | benchmark | `diagnostic` | **gemma vs a4** — Gemma 0.10 ± 0.20 (5 pairs: 1 split, 4 a4 sweeps; 1 win in 10 games) |
| [082](2026-12-10_082_gemma-think-vs-a4.md) | 2026-12-10 | benchmark | `diagnostic` | **gemma think vs a4** — Gemma (thinking) 0.33 ± 0.33 (3 pairs: 2 splits, 1 a4 sweep) vs 0.17 without thinking on the same pairs: one game apart; 96% of d… |
| [083](2026-12-10_083_aline-size.md) | 2026-12-10 | a-line (Myr policy) | `discard` | **aline size** — W vs a4 raw 0.478 +- 0.029 (window 0.490); W+search at 14 vs a4+search at 144 0.490 +- 0.044 (100/200 pairs; K too low, fair ~36)… |
| [084](2026-12-11_084_aline-loop.md) | 2026-12-11 | a-line (Myr policy) | `aborted` | **aline loop** — never run: 083 showed no gain from a bigger/deeper network (launch bar not met) |
| [085](2026-12-11_085_searchgen-box.md) | 2026-12-11 | a-line (Myr policy) | `planned` | **searchgen box** — Infra + speed test (user, 2026-12-11: 'start building pre-reqs' of FIVE_DOLLAR_PLAN option P, now for a4). Build: (1) searchgen.p… |
| [086](2026-12-11_086_second-opinion.md) | 2026-12-11 | a-line (Myr policy) | `planned` | **second opinion** — Cheap screens for 079 and 078 (user, 2026-12-11: 'Yes, build it'). A bot can only score differently if it plays different moves:… |
