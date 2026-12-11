---
id: 2026-12-04_015_draftzero-gnn-belief-smoke
date: 2026-12-04
agent: Codex
lane: eval-pilot
status: diagnostic
seed: 46004
artifacts: runs/draftzero-gnn/smoke-015
---

# DraftZero evaluator smoke with public training-deck belief

## 1. Pre-stated hypothesis and expected delta

The sampler will find a compatible deck in the fixed 256-deck training prior in both games. Both seats will score decisions, and both games will finish with zero validator violations. No playing-strength delta expected.

## 2. Setup and reproducibility

```bash
draft-zero/.venv/bin/python tools/draftzero-eval/evaluate.py run \
  runs/gym/baseline-3h/gens/g011/model.dzgw \
  --experiment 2026-12-04_015_draftzero-gnn-belief-smoke \
  --out runs/draftzero-gnn/smoke-015 --smoke --seed 46004
```

See the run's config receipt for exact code, build, prior and checkpoint hashes. Closed lists, fixed public domain, no protocol extensions, and redacted checkpoint input encoding.

## 3. Compute budget and throughput

One pair, one worker and two GNN simulations per decision. 0.01649 wall-hours and 0.03071 CPU-hours. Two natural games and 1,592 gameplay decisions. The GNN made 727 inference calls and the local checkpoint scored 105 decisions. No learner decisions.

## 4. Game-play evaluation results

`g011` greedy versus the two-simulation DraftZero GNN scored 0/2 on the confirm split at seed 46004. The complete pair had zero sweeps, zero splits and one loss. Its loss-to-win pentanomial was `[1, 0, 0, 0, 0]`. One pair supplies no confidence interval.

## 5. Diagnostics

The 256 lists all come from the training split. The fixed public card domain covers all 500 confirmation decks. The bridge searched from a compatible training deck on 34 audited decisions, including in both seat assignments. It fell back to the public card-name domain on 205 audited decisions. Both games scored with both models and had zero live validation violations or reported checkpoint translation fallbacks.

## 6. Verdict

Diagnostic pass. This qualifies the local setup and the scoring receipts. Standard 100-simulation evaluation can run when the CPU lock is available.
