---
id: 2026-12-05_045_gym-search-budget
date: 2026-12-05
agent: Claude
lane: gym-az
status: diagnostic
branch_or_commit: "gym @ 6f9b9a7 + new gym/sims_probe.py (imports gate_v2 unmodified); dplay sha256 89ab591e7229c44a"
seed: "gate dev 10000, pairs 0-299 (400v100) and 0-199 (200v100)"
budget_wall_h: 1.0
budget_cpu_h: "~8"
games: 1000
records: 0
artifacts: runs/gym/sims-045
---

# What does more search per move buy? g011 at 400 / 200 sims vs g011 at 100 sims

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why:** the user asked, by 20:00 today, whether to keep training small models slowly on this machine or move to
  better hardware.
  - Self-play here is engine-bound (about 95% of CPU in the Go engine), so more cores buy more games and more
    simulations per move. GPUs do not help self-play.
  - 044 asks whether a bigger *net* helps. This experiment asks whether more *search* helps the same net.
  - If 4× search buys a lot, a bigger machine can train with sharper search targets (AlphaZero's policy target
    improves with sims), and play stronger. If it buys little, extra compute has to go into data or capacity instead.
- **Design:** the same net (g011, `runs/gym/baseline-3h/gens/g011/model.dzgw`) on both seats, fixed sims, paired
  seat-swapped deals from the dev split (`gym/sims_probe.py`, which calls gate_v2's `run_paired_match` and
  `pentanomial_stats` unchanged).
  - Arm A: 400 sims vs 100 sims, 300 pairs.
  - Arm B: 200 sims vs 100 sims, 200 pairs (slope).
- **Predicted:** 400 v 100 = 0.58; 200 v 100 = 0.54.
- **Reading:**
  - ≥ 0.56 with CI lower bound > 0.52: search compute buys clear strength. Bigger hardware has a direct use
    (higher-sims self-play and play).
  - CI upper bound < 0.53: search is saturated at 100 sims for this net. Extra compute must go to data or capacity.
- **Not a promotion test.** No checkpoint is kept. The result says what compute buys, not which net is better.

## 2. Setup
- Command (per arm):
  `experiments/run_logged.sh 2026-12-05_045_gym-search-budget <arm> -- nice -n 10 draft-zero/.venv/bin/python gym/sims_probe.py --net-a $PWD/runs/gym/baseline-3h/gens/g011/model.dzgw --sims-a <400|200> --sims-b 100 --pairs <300|200> --out $PWD/runs/gym/sims-045/<arm>`
- Fixed sims, so it can share the CPU with 044's fixed-sims gates without biasing results. Timing per decision is
  logged but not used for the score.
- Hidden-information check: same net as g011 (passes gate_v2's `check_hidden`).

## 3. Results
- **Mode:** fixed sims, the same net (g011) in both seats, paired seat-swapped deals from the dev split (seed 10000),
  cpuct 0.5, RootLCB, 28,366-deck belief.

| Arm | Pairs | Score ± 95% CI | Pentanomial [LL, LD, split, WD, WW] | Decisive pairs won | Time per decision vs 100 sims |
|---|---|---|---|---|---|
| 400 v 100 sims | 300 (0–299) | **0.548 ± 0.021** | [8, 0, 255, 0, 37] | 37 of 45 (82%) | 4.3× |
| 200 v 100 sims | 200 (0–199) | **0.508 ± 0.026** | [12, 0, 173, 0, 15] | 15 of 27 (56%) | 2.1× |

- **Paired, on the 200 common deals:** 400 sims minus 200 sims = **+0.038 ± 0.033**.
- **85–87% of pairs split:** each deck won its game whichever seat held it. The deal decides most games at this skill
  level. Only about one pair in seven can show a difference between players, so every score in this lane is
  compressed towards 0.5.
  - For scale: 042's g023 v g011 split 79% of pairs; g011 v nonet at 100 sims (002) split 69%.
  - In decisive pairs, 4× search wins 82%. g011 v network-free search wins 80% (247 vs 61). Measured per decisive pair,
    4× search is worth about as much as everything g011's training bought; measured by score, about half (0.048 vs
    0.093), because g011 v nonet has more decisive pairs.
- **Cost:** 1,000 games. Wall 16:13–16:39 UTC (0.43 h), run alongside 044's training and gates, so ms per decision are
  inflated in absolute terms; the ratios are reliable. About 3 CPU-h.

## 4. Verdict
- **diagnostic.** No checkpoint was trained or kept.
- **Predictions:** 400 v 100 predicted 0.58, observed 0.548 (inside the "clear" band's lower edge: ≥ 0.56 missed, CI
  lower bound 0.527 > 0.52). 200 v 100 predicted 0.54, observed 0.508 (missed).
- **Reading:** extra search buys real but modest strength. Doubling does nothing measurable; quadrupling gives about
  +5 points. The curve is not saturated at 100 sims, but each point of score costs a lot of compute.
- **For the hardware question:** a machine about 4× faster would let the same net play about 0.05 better at play time,
  and could run self-play at 400 sims for sharper targets. Whether sharper targets train a stronger net is untested
  (it is the natural next experiment on bigger hardware, or locally at a quarter of the games per hour).

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-05 16:13 UTC: arm s400v100 started (pid 68882): nice -n 10 draft-zero/.venv/bin/python gym/sims_probe.py --net-a runs/gym/baseline-3h/gens/g011/model.dzgw --sims-a 400 --sims-b 100 --pairs 300 --out runs/gym/sims-045/s400v100
- 2026-12-05 16:31 UTC: arm s400v100 exited 0 after 0.30 wall-h
- 2026-12-05 16:31 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 16:31 UTC: arm s200v100 started (pid 69567): nice -n 10 draft-zero/.venv/bin/python gym/sims_probe.py --net-a runs/gym/baseline-3h/gens/g011/model.dzgw --sims-a 200 --sims-b 100 --pairs 200 --out runs/gym/sims-045/s200v100
- 2026-12-05 16:44 UTC: arm s200v100 exited 0 after 0.21 wall-h
- 2026-12-05 16:44 UTC: last arm exited: INDEX status set to needs-writeup
