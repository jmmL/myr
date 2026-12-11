---
id: 2026-12-07_063_a3-playout-prior-temp
date: 2026-12-07
agent: Claude
lane: search-az
status: planned
branch_or_commit: "TBD at launch"
seed: 2034
budget_wall_h: 2
budget_cpu_h: 5
games: 0
records: 0
artifacts: organic/runs/063-playout-ptemp/
---

# a3-playout-prior-temp

Registered 2026-12-07 from a review of ideas in `dirac/search` and `gym/` that could carry over to the a line;
amended the same evening so that only the ideas carry over, not the code. Not launched: needs a free CPU slot and
its own lock.

**Stack rule (user, 2026-12-07):** a-line work reuses *ideas* from `dirac/search` and `gym/`, never their code: no dirac/search tree, options or bridge, no gym/ trainer, targets or gate code. Build on the a-line's own code (`organic/`, `gorge-organic/organic/`, 060's play-out search). Old-stack bots stay usable as *opponents* (g011 at 1 s). Open point: play-out search still borrows dirac/search's world dealer (`DealWorld`, closed list) to deal hidden cards.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** Idea from dirac/search's PriorTemp (no old code): soften a3's own odds inside the a-line's play-out search (060). Choice becomes argmax log p(c)/T + Q(c)/tau instead of log p(c) + Q(c)/tau. Arms T = 1.5 and 2.0 vs T = 1, all at 060's tau and play-outs per candidate. cpuct is dropped: it has no counterpart in play-out search.
- **Why it might work:** PPO-trained odds tend to be sharp; with a strong anchor, Q can rarely overrule the model's top move.
- **Expected delta:** best arm 0.52 (0.49-0.55)
- **Deployment mode:** a3 with the a-line's own search at ~1 s per move decides any keep (AGENTS.md §2.5).
- **Primary metric:** each T arm vs a3 + play-out search at T 1, equal play-outs, 200 held-out pairs, seed 2034
- **Secondary (diagnostic):** share of moves that change vs T 1, by decision kind; ms per decision
- **Decision rule:** CI lower bound > 0.50 → make it play-out search's default; else close.
- **Organic rule:** no hand-written move rules enter the bot (memory `organic-learning`).

## 2. Setup & Reproducibility
- **Infra needed first:** `gorge-organic/organic/playout.go`: a PlayoutPriorTemp config field (T=1 bit-identical to today, tested); a flag in `organic/playout_eval.py`.
- **Exact command:** TBD at launch (via `experiments/run_logged.sh 2026-12-07_063_a3-playout-prior-temp <arm> -- ...`).
- **Hidden-information check:** TBD (play-out search's own test, as 060).

## 3. Compute Budget & Throughput
Budget: 2 wall-h, 5 CPU-h, with a plateau or pair-count stop. Filled in at write-up.

## 4. Game-Play Evaluation Results
Not run.

## 5. Diagnostics & Mechanism Findings
Not run.

## 6. Verdict & Follow-Up
Pending.
