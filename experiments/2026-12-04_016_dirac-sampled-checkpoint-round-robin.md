---
id: 2026-12-04_016_dirac-sampled-checkpoint-round-robin
date: 2026-12-04
agent: Codex
lane: eval-pilot
status: diagnostic
seed: 46044
artifacts: runs/draftzero-gnn/pilot-016-dirac
---

# Native sampled checkpoint comparison

## 1. Pre-stated hypothesis and expected delta

Expect `sp1/i0410` to outscore `g011` by 5 to 10 percentage points and `sp2b/i0080` to trail `sp1/i0410` by about 5 points. The user coordinated a single-worker pilot alongside `sp2b`.

## 2. Setup and reproducibility

```bash
draft-zero/.venv/bin/python runs/draftzero-gnn/pilot-016-dirac/round_robin.py
```

All three agents sample their policy with zero tree search. The local Dirac evaluator runs 150 seat-swapped confirmation deals per matchup, seed 46044, with its two land-count mulligans. Inputs and binary hashes are recorded in the run directory. Hidden-information check PASS for every checkpoint. Per-seat receipts verify both sampled nets loaded with netsimd. The native adapter uses views, samples the candidate softmax and skips tree search.

## 3. Compute budget and throughput

92.96 wall seconds (0.02582 hours), 91.09 CPU seconds (0.02530 hours), 900 games attempted, 899 natural games, and 87,745 game decisions. Zero learner decisions.

## 4. Game-play evaluation results

| First policy | Opponent | Complete pairs | First policy score (95% CI) | Sweep / split / loss |
|---|---|---:|---:|---:|
| sp1/i0410 | g011 | 149 | 54.70% (50.59–58.80%) | 27 / 109 / 13 |
| sp1/i0410 | sp2b/i0080 | 150 | 55.00% (51.09–58.91%) | 26 / 113 / 11 |
| sp2b/i0080 | g011 | 150 | 52.33% (47.95–56.71%) | 26 / 105 / 19 |

The intervals use the repository's normal approximation over paired deal scores. All matches use sampled policy, confirmation split, and seed 46044.

## 5. Diagnostics

One game stalled in the g011–sp1 matchup. Its whole pair was excluded. The first aggregation attempted the wrong CPU field and stopped after the first completed matchup. The corrected command reused those two legs and played the remaining legs. The six dplay logs preserve the exact game commands.

## 6. Verdict

Diagnostic. Of these frozen snapshots, sp1/i0410 led both matches as a sampled native policy. The sp2b/i0080 snapshot is mid-run. AZ checkpoint promotion still uses the equal-time search gates.
