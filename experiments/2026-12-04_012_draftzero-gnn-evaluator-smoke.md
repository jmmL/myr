---
id: 2026-12-04_012_draftzero-gnn-evaluator-smoke
date: 2026-12-04
agent: Codex
lane: eval-pilot
status: crash
seed: 46004
artifacts: runs/draftzero-gnn/smoke-012
---

# DraftZero GNN evaluator smoke

## 1. Pre-stated hypothesis and expected delta

One single-worker off-mirror pair on the fixed, closed-list Foundations domain will complete with both seats swapped, zero invalid games, and nonzero DraftZero GNN calls. The two-simulation diagnostic has no strength hypothesis.

## 2. Setup and reproducibility

```bash
draft-zero/.venv/bin/python tools/draftzero-eval/evaluate.py run \
  runs/gym/baseline-3h/gens/g011/model.dzgw \
  --experiment 2026-12-04_012_draftzero-gnn-evaluator-smoke \
  --out runs/draftzero-gnn/smoke-012 --smoke --seed 46004
```

Closed lists, fixed public FDN name domain, empty protocol extensions, redacted checkpoint encoder. The graph weights matched all 300 reference top choices, but checking the gameplay boundary was preempted by engine startup.

## 3. Compute budget and throughput

One pair, one worker, two DraftZero simulations per decision. 0.00083 wall-hours and 0.00140 CPU-hours. 0 games and 0 gameplay decisions.

## 4. Game-play evaluation results

No pair started. Score, interval and breakdown unavailable.

## 5. Diagnostics

H2 tried to bind a socket before the engine hello. Each process uses its own database, so the retry disables automatic server mode.

## 6. Verdict

Crash. Retained the failure summary for the zero-game attempt.
