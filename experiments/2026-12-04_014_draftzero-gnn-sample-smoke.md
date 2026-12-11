---
id: 2026-12-04_014_draftzero-gnn-sample-smoke
date: 2026-12-04
agent: Codex
lane: eval-pilot
status: diagnostic
seed: 46004
artifacts: runs/draftzero-gnn/smoke-014
---

# Final DraftZero evaluator smoke

## 1. Pre-stated hypothesis and expected delta

One closed-list pair will complete with the prepared local runtime. Each side will report real model decisions in both games. No playing-strength delta expected from setup validation.

## 2. Setup and reproducibility

```bash
draft-zero/.venv/bin/python tools/draftzero-eval/evaluate.py run \
  runs/gym/baseline-3h/gens/g011/model.dzgw \
  --experiment 2026-12-04_014_draftzero-gnn-sample-smoke \
  --out runs/draftzero-gnn/smoke-014 --smoke --mode sample --seed 46004
```

The config receipt records the pinned GNN revision, engine and adapter hashes, local database and exact decks. Closed lists, fixed set-wide name domain, no protocol extensions, and redacted checkpoint encoder checks.

## 3. Compute budget and throughput

One worker and two GNN simulations. 0.01546 wall-hours and 0.02852 CPU-hours for two games. There were 734 decisions, 287 GNN calls and 79 scored checkpoint decisions. No learner decisions.

## 4. Game-play evaluation results

`g011` sampled via the neutral adapter scored 2/2 at two DraftZero simulations, confirm split, seed 46004. One sweep, zero splits or losses, pentanomial `[0, 0, 0, 0, 1]` from losses to wins. One pair supplies no confidence interval.

## 5. Diagnostics

The prepared database is copied into a private directory for each engine and GNN bridge process. Game completion also requires one scoring receipt per bot in each game.

## 6. Verdict

Diagnostic pass. Both seats returned receipts in every game and the live validator found no violations. Audit receipts show that the initial closed-list opponent sampled cards from the public name domain. The follow-up smoke introduces a fixed training-deck prior.
