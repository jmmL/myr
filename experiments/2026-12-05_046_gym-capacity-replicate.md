---
id: 2026-12-05_046_gym-capacity-replicate
date: 2026-12-05
agent: Claude
lane: gym-az
status: diagnostic
branch_or_commit: "same nets and dplay as 044 (runs/gym/capacity-044/{L,S}/model.dzgw)"
seed: "gate dev 10000, pairs 200-599"
budget_wall_h: 1.5
budget_cpu_h: "~12"
games: 800
records: 0
artifacts: runs/gym/capacity-044/sprt-L-v-S-fixed-rep
---

# Replication: does L beat S at fixed sims on fresh deals?

## 1. Pre-Stated Hypothesis & Expected Delta
- 044 found L (d 256 × 3, 2.4 M) beat S (g011's size) 0.5525 ± 0.033 at 100 sims each, on dev pairs 0–199. L was the
  better of two arms (L, XL), so that estimate is mildly optimistic.
- This run plays the same two nets on **fresh deals**, pairs 200–599, never used in 044.
- **Predicted:** 0.535 (shrunk towards 0.5 for the best-of-two pick).
- **Rule:** SPRT ACCEPT, or a score ≥ 0.52 with the 600-pair pooled CI lower bound > 0.50, confirms that capacity pays
  at fixed sims. A score with CI upper bound < 0.52 means 044 was a fluke of selection and deal sample.
- No training. Same nets, same gate, fixed sims. Not a promotion test: at equal time on this machine L already failed
  (044).

## 2. Setup
`gym/gate_v2.sh sprt $PWD/runs/gym/capacity-044/L/model.dzgw $PWD/runs/gym/capacity-044/S/model.dzgw --split dev --first-pair 200 --min-gain 0.02 --max-pairs 400 --out $PWD/runs/gym/capacity-044/sprt-L-v-S-fixed-rep`

## 3. Results
- **Mode:** fixed sims, 100 each; dev split, seed 10000; paired seat-swapped deals; no stalls or errors.

| Deals | Pairs | Score ± 95% CI | [LL, LD, split, WD, WW] | SPRT (p1 = 0.52) |
|---|---|---|---|---|
| **Fresh, 200–599 (this run)** | 400 | **0.5162 ± 0.0231** | [38, 0, 311, 0, 51] | inconclusive (LLR 0.90 at the 400 cap) |
| 044's, 0–199 | 200 | 0.5525 ± 0.0329 | [13, 0, 153, 0, 34] | ACCEPT |
| Pooled | 600 | 0.5283 ± 0.0189 | [51, 0, 464, 0, 85] | ACCEPT (LLR 3.94) |

- Batches on fresh deals: 0.530, 0.525, 0.513, 0.516 (cumulative).
- **Cost:** 800 games, 17:37–18:16 UTC (0.65 wall-h), machine otherwise idle; about 5 CPU-h.

## 4. Verdict
- **diagnostic: capacity pays at fixed sims, but about half as much as 044 suggested.**
- The pre-registered rule is met on the pooled 600 pairs (0.528, CI lower bound 0.509 > 0.50). On fresh deals alone
  the gain is +0.016 ± 0.023, which includes zero. 044's 0.5525 was inflated by the best-of-two pick and its deal
  sample, as feared.
- **Best estimate:** L is worth about +0.02 to +0.03 over S at equal search. That is less than 4× search (045:
  +0.048), and L costs about 17× per decision on CPU against search's 4×.
- **Predicted** 0.535, observed 0.516 on fresh deals (miss, low).

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-05 17:28 UTC: arm sprt-L-v-S-rep started (pid 70479): nice -n 10 gym/gate_v2.sh sprt runs/gym/capacity-044/L/model.dzgw runs/gym/capacity-044/S/model.dzgw --split dev --first-pair 200 --min-gain 0.02 --max-pairs 400 --out runs/gym/capacity-044/sprt-L-v-S-fixed-rep
- 2026-12-05 18:16 UTC: arm sprt-L-v-S-rep exited 0 after 0.80 wall-h
- 2026-12-05 18:16 UTC: last arm exited: INDEX status set to needs-writeup
