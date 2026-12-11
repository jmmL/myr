---
id: 2026-12-04_018_spellbench-draftzero-round-robin
date: 2026-12-04
agent: Codex
lane: eval-pilot
status: diagnostic
seed: 46044
artifacts: runs/draftzero-gnn/pilot-017-spellbench
---

# Closed-list Spellbench round robin with DraftZero

## 1. Pre-stated hypothesis and expected delta

Expect `sp1/i0410` to lead the three local policies by roughly five points and the eight-simulation DraftZero GNN to score at least 50% overall. Two seat-swapped pairs per matchup provide a cost-bounded diagnostic. The user coordinated a single worker alongside `sp2b`.

## 2. Setup and reproducibility

- `g011` is the strongest validated AZ checkpoint from the baseline run.
- `sp1/i0410` led the completed sampled evaluations on the equal-weight average against the local bot and `g011p`, at 56.25%.
- `sp2b/i0080` was the highest-scoring live snapshot available when the roster was fixed, at 49.83% on the same metric. It was still in training.
- DraftZero is the frozen public FDN GNN with eight PIMC simulations and the same 256-deck public training prior as the evaluator.

```bash
draft-zero/.venv/bin/python tools/draftzero-eval/round_robin.py \
  --checkpoint g011=runs/gym/baseline-3h/gens/g011/model.dzgw \
  --checkpoint sp1-i0410=exploit/runs/sp1/snapshots/i0410/model.dzgw \
  --checkpoint sp2b-i0080=exploit/runs/sp2b/snapshots/i0080/model.dzgw \
  --experiment 2026-12-04_017_spellbench-draftzero-round-robin \
  --coordinated-with 2026-12-04_011_sp2b-damped-warm \
  --out runs/draftzero-gnn/pilot-017-spellbench --pairs 2 --sims 8 --seed 46044
```

XMage BO1, mulligans disabled, 17lands Foundations confirmation split. Every matchup uses the same two different decklists. The second pair reverses their play/draw assignment. Each leg has its own seeded shuffle. The three checkpoints play their sampled policy through the neutral adapter. Closed lists, fixed public card-name domain, no privileged protocol extensions, and redacted checkpoint header checks. The run receipt binds every checkpoint and runtime artifact by SHA-256. The launch used 2026-12-04_017_spellbench-draftzero-round-robin. The completed registry entry uses 2026-12-04_018_spellbench-draftzero-round-robin after a concurrent allocation reused counter 017.

## 3. Compute budget and throughput

795.94 wall seconds (0.22109 hours) and 1335.00 CPU seconds (0.37083 hours). One concurrent game, with 24 natural games, 11,660 gameplay decisions, 12,392 GNN inference calls and zero learner decisions.

## 4. Game-play evaluation results

| First entrant | Opponent | First entrant W–D–L | Pairs | Score (95% CI) | Loss-to-win pentanomial |
|---|---|---:|---:|---:|---:|
| g011 | draftzero-fdn-gnn | 1–0–3 | 2 | 25% (0%–100%) | [1, 0, 1, 0, 0] |
| sp1-i0410 | draftzero-fdn-gnn | 0–0–4 | 2 | 0% (0%–96%) | [2, 0, 0, 0, 0] |
| sp2b-i0080 | draftzero-fdn-gnn | 2–0–2 | 2 | 50% (0%–100%) | [1, 0, 0, 0, 1] |
| g011 | sp1-i0410 | 0–0–4 | 2 | 0% (0%–96%) | [2, 0, 0, 0, 0] |
| g011 | sp2b-i0080 | 1–0–3 | 2 | 25% (0%–100%) | [1, 0, 1, 0, 0] |
| sp1-i0410 | sp2b-i0080 | 3–0–1 | 2 | 75% (0%–100%) | [0, 0, 1, 0, 1] |

Intervals are conservative bounds over the two paired scores in each matchup. All local checkpoints sample their policy. DraftZero uses eight simulations. The confirm split and seed 46044 apply throughout.

## 5. Diagnostics

The live validator recorded zero violations. Each checkpoint produced a scoring receipt in all 12 of its games and reported zero neutral translation fallbacks. The GNN ran in all 12 of its games. Its audited deck sampling used a compatible prior in 293 decisions and the public name-domain fallback in 932. The longest game took 111.96 wall seconds. sp2b continued through its i0100 search evaluation during this pilot.

## 6. Verdict

Diagnostic. DraftZero led the small local panel at 9–3. sp1/i0410 led the three local entrants at 7–1 in their matches with each other. The four games per matchup support descriptive results. Native Dirac corroboration over 149 or 150 complete pairs per matchup is recorded in experiment 016.
