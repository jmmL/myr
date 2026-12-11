---
id: 2026-12-04_013_draftzero-gnn-embedded-smoke
date: 2026-12-04
agent: Codex
lane: eval-pilot
status: diagnostic
seed: 46004
artifacts: runs/draftzero-gnn/smoke-013
---

# DraftZero GNN evaluator smoke

## 1. Pre-stated hypothesis and expected delta

One single-worker off-mirror pair on the fixed, closed-list Foundations domain will complete with both seats swapped, zero invalid games, and nonzero DraftZero GNN calls. The two-simulation diagnostic has no strength hypothesis.

## 2. Setup and reproducibility

```bash
draft-zero/.venv/bin/python tools/draftzero-eval/evaluate.py run \
  runs/gym/baseline-3h/gens/g011/model.dzgw \
  --experiment 2026-12-04_013_draftzero-gnn-embedded-smoke \
  --out runs/draftzero-gnn/smoke-013 --smoke --seed 46004
```

Closed lists, fixed public FDN name domain, empty protocol extensions, redacted checkpoint encoder. Graph weights matched all 300 reference top choices. PASS for the closed-list host, fixed set-wide public name domain, no protocol extensions, and the checkpoint input encoder check. DraftZero’s front end rejects hidden opponent-deck data at game start.

## 3. Compute budget and throughput

0.03260 wall-hours and 0.04938 CPU-hours. Two games, 1,592 gameplay decisions, and 727 DraftZero graph calls. No learner decisions.

## 4. Game-play evaluation results

`g011` greedy via the neutral adapter scored 0/2 against the DraftZero GNN at two simulations, confirm split, seed 46004. Both games ended naturally. One loss pair, with pentanomial `[1, 0, 0, 0, 0]` ordered from losses to wins. One pair supplies no confidence interval.

## 5. Diagnostics

Embedded H2. Each Java process owns its card database.

## 6. Verdict

Diagnostic pass. The smoke verified transport, switching seats, and live legality. The small sample and reduced search budget support no playing-strength inference.
