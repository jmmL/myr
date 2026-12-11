---
id: 2026-12-05_047_gym-one-second-ladder
date: 2026-12-05
agent: Claude
lane: gym-az
status: inconclusive
branch_or_commit: "gym @ 6f9b9a7 + gym/sims_probe.py (gate_v2 unmodified); dplay sha256 89ab591e7229c44a"
seed: "gate dev 10000; arm A pairs 0-99, arm B pairs 0- (50-pair batches)"
budget_wall_h: 1.5
budget_cpu_h: "~15"
games: 200
records: 0
artifacts: runs/gym/budget-047
---

# Strongest player at about 1 s per move

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why:** the user accepts about 1 s per move (2026-12-05; AGENTS.md §2.5). Every equal-time gate so far used g011's
  100 sims, about 35 ms per move. At that budget the bigger L net lost (044: 0.4575), although it wins at equal search
  (044/046 pooled: 0.528). 045 showed search gains shrink as sims grow (2× nothing, 4× +0.048).
- **Budget measured** (quiet M4, one game, one worker; `runs/gym/budget-047/timing/`):

  | Net | Sims | ms per decision |
  |---|---|---|
  | g011 | 1,000 | 172 |
  | g011 | 5,000 | 934 |
  | L (044, d 256 × 3) | 100 | 323 |
  | L | 300 | 1,153 |

  1 s per move ≈ **g011 at 5,000 sims** or **L at 260 sims**.
- **Arms** (fixed sims set from that measurement, so the two arms may share the CPU; `gym/sims_probe.py`):
  - **A, what the budget buys:** g011 at 5,000 v g011 at 100. Up to 100 pairs.
  - **B, capacity at the real budget:** L at 260 v g011 at 5,000. 50-pair batches.
- **Stopping rule (time, not results):** both arms stop at the last finished batch when 047 reaches 1.5 wall-h.
- **Predicted:** A 0.60; B 0.47 (g011 gets 19× L's sims; L's capacity gain, +0.025, is smaller than what 4× search
  bought at 100 sims).
- **Reading for B:**
  - CI lower bound > 0.50: L is the stronger 1 s player. Capacity becomes the main lever at this budget.
  - CI upper bound < 0.50: g011 with deep search is the stronger 1 s player.
  - Otherwise inconclusive at this pair count.
- **Hidden information:** both nets passed gate_v2's `check_hidden` in 044.

## 2. Setup
```bash
P=draft-zero/.venv/bin/python; G11=$PWD/runs/gym/baseline-3h/gens/g011/model.dzgw; L=$PWD/runs/gym/capacity-044/L/model.dzgw
$P gym/sims_probe.py --net-a $G11 --sims-a 5000 --sims-b 100 --pairs 100 --batch-pairs 50 --workers 4 --out $PWD/runs/gym/budget-047/A
$P gym/sims_probe.py --net-a $L --net-b $G11 --sims-a 260 --sims-b 5000 --pairs 300 --batch-pairs 50 --workers 6 --out $PWD/runs/gym/budget-047/B
```

## 3. Results
- Stopped at the pre-registered 1.5 wall-h cap (22:38 UTC) with each arm one 50-pair batch in. The second batches
  were part-played and are excluded (`b01.stopped-at-cap`). Dev split, seed 10000, pairs 0–49. No stalls or errors.

| Arm | Sims (a / b) | Pairs | Score ± 95% CI | [LL, LD, split, WD, WW] | ms per decision in play (a / b) |
|---|---|---|---|---|---|
| A: g011 v g011 | 5,000 / 100 | 50 | 0.550 ± 0.064 | [3, 0, 39, 0, 8] | 2,483 / 40 |
| B: L v g011 | 260 / 5,000 | 50 | 0.490 ± 0.059 | [5, 0, 41, 0, 4] | 1,586 / 2,452 |

- **Timing under load:** the arms shared the machine (10 workers on 10 cores), so moves took about 2.5× the quiet
  single-game time. L's 260 sims then took 0.65× g011's 5,000-sim time, so B was slightly unfavourable to L. On a
  quiet machine with one game the two were equal (§1).
- **Cost:** 200 paired games plus part-played batches; 1.5 wall-h; about 15 CPU-h.

## 4. Verdict
- **inconclusive.** 50 pairs per arm can't separate the outcomes this experiment was built to tell apart.
- **A:** 0.550 is the same as 045's 400 v 100 (0.548 ± 0.021). No sign yet that 5,000 sims beats 400, consistent with
  search saturating somewhere between 400 and 5,000 for g011. Not established.
- **B:** L at the 1 s budget is level with deep-searching g011 so far (0.49 ± 0.06). It doesn't lose as it did at
  35 ms (044: 0.4575), but nothing shows it winning either.
- **Predictions:** A 0.60, observed 0.55 (low); B 0.47, observed 0.49 (inside the CI).
- **What it teaches:**
  - Evaluating at 1 s per move costs about 30× a 100-sim gate. On this Mac one arm gets about 50–70 pairs per
    1.5 h, and a decision needs 300–600. Deployment-budget evaluation is itself a reason for more cores.
  - Cheaper next step: locate g011's saturation point at fixed sims (1,600 v 400 sims, about 4× cheaper per move
    than 5,000). If g011 saturates near 1,000 sims, a 1 s budget is mostly spare for g011, and that spare time is
    what a bigger net can use.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-05 21:07 UTC: arm A started (pid 72170): nice -n 10 draft-zero/.venv/bin/python gym/sims_probe.py --net-a runs/gym/baseline-3h/gens/g011/model.dzgw --sims-a 5000 --sims-b 100 --pairs 100 --batch-pairs 50 --workers 4 --out runs/gym/budget-047/A
- 2026-12-05 21:07 UTC: arm B started (pid 72171): nice -n 10 draft-zero/.venv/bin/python gym/sims_probe.py --net-a runs/gym/capacity-044/L/model.dzgw --net-b runs/gym/baseline-3h/gens/g011/model.dzgw --sims-a 260 --sims-b 5000 --pairs 300 --batch-pairs 50 --workers 6 --out runs/gym/budget-047/B
- 2026-12-05 22:38 UTC: arm A exited 143 after 1.50 wall-h
- 2026-12-05 22:38 UTC: arm B exited 143 after 1.50 wall-h
- 2026-12-05 22:38 UTC: last arm exited: INDEX status set to needs-writeup
- 2026-12-05 22:38 UTC: last arm exited: INDEX status set to needs-writeup
