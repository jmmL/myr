---
id: YYYY-MM-DD_NNN_slug
date: YYYY-MM-DD
agent: Neon | Opus | Astra | Claude | Human
lane: gym-az | exploit-pg | managym-pg | draftzero | bench | eval-pilot
status: planned | running | needs-writeup | keep | discard | inconclusive | diagnostic | aborted | crash
branch_or_commit: "<repo/branch @ commit or diff summary>"
seed: 0
budget_wall_h: 0.00
budget_cpu_h: 0.00
games: 0
records: 0
artifacts: runs/... | exploit/runs/...
---

# Title

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** ...
- **Expected delta:** ... (copy the headline number into INDEX's `predicted` column)
- **Deployment mode:** raw sampled / greedy / search: the mode the verdict is decided in (AGENTS.md §2.5).
- **Pre-launch smoke:** the matched quantity per arm from 1–2 updates (rows, records, lr/tau), plus the learning
  signal (value-target mean, retained rows, |advantage|).
- **Single variable changed (vs baseline/control):** ...

## 2. Setup & Reproducibility
- **Code / Config:** ...
- **Exact command** (each arm launched via `experiments/run_logged.sh <exp_id> <arm> -- ...`):
  ```bash
  ...
  ```
- **Hidden-information check:** `PASS` / `N/A` (state how verified).

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | | |
| CPU time (h) | | |
| Games | | |
| Decisions / records | | |
| Throughput | | games/h, dec/s |
| Stalls / errors | | |

## 4. Game-Play Evaluation Results
| Checkpoint | Opponent | Mode / Equal-Time | Split & Seed | Pairs | Paired Score (± 95% CI) | Breakdown (`[sweep, split, loss]` or pentanomial) |
|---|---|---|---|---:|---|---|
| | | | | | | |

## 5. Diagnostics & Mechanism Findings *(diagnostic only — never used for selection)*
- Entropy, KL, value calibration / Brier, Search Q-gain, failure modes, etc.

## 6. Verdict & Follow-Up
- **Verdict:** `keep` / `discard` / `inconclusive` / `diagnostic` / `aborted` / `crash` — concise justification.
- **Next steps / open questions:** ...
