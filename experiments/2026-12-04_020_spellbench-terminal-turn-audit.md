---
id: 2026-12-04_020_spellbench-terminal-turn-audit
date: 2026-12-04
agent: Codex
lane: eval-pilot
status: diagnostic
seed: 46044
artifacts: runs/draftzero-gnn/turn-audit-020
---

# Recover Spellbench pilot game lengths

## 1. Pre-stated hypothesis and expected delta

Replaying the saved DraftZero decisions and regenerating frozen local policy choices will reproduce all 24 engine digests. Log the final XMage turn in the existing engine-side diagnostic stream. No strength delta expected.

## 2. Setup and reproducibility

```bash
draft-zero/.venv/bin/python runs/draftzero-gnn/turn-audit-020/recover_turns.py
```

Exact pilot snapshots, seeds, seat orders, tournament config and card domain from experiment 018. A run-local Java class adds only a terminal-turn stats field outside the engine protocol. The only serial engine replays prerecorded DraftZero decisions, with no GNN inference. The local policy seats receive the same closed-list view as in experiment 018.

## 3. Compute budget and throughput

42.87 wall seconds (0.01191 hours), 66.90 CPU seconds (0.01858 hours), 24 original games replayed and 11,660 total gameplay decisions. Zero learner decisions and zero DraftZero inference calls.

## 4. Game-play evaluation results

All 24 full engine digests match the original panel, reproducing its results and validation status. There is no new strength sample. Final turns are 11–33, with median 18.5 and mean 19.625. See the original experiment for paired win rates and intervals.

## 5. Diagnostics

The archived turn table includes each game, the winner, terminal turn, and matching digest. The native Dirac turn table exports all 900 attempted games and marks the one stalled game invalid. Across the 899 natural Dirac games the median is 17, the middle half is 14–21, and the range is 9–52.

## 6. Verdict

Diagnostic pass. All final turn counts were recovered without rerunning DraftZero inference.
