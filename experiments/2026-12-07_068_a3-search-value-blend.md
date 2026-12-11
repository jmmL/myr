---
id: 2026-12-07_068_a3-search-value-blend
date: 2026-12-07
agent: Claude
lane: search-az
status: planned
branch_or_commit: "TBD at launch"
seed: 2034
budget_wall_h: 5
budget_cpu_h: 25
games: 0
records: 0
artifacts: organic/runs/068-value-blend/
---

# a3-search-value-blend

Registered 2026-12-07 from a review of ideas in `dirac/search` and `gym/` that could carry over to the a line;
amended the same evening so that only the ideas carry over, not the code. Not launched: needs a free CPU slot and
its own lock.

**Stack rule (user, 2026-12-07):** a-line work reuses *ideas* from `dirac/search` and `gym/`, never their code: no dirac/search tree, options or bridge, no gym/ trainer, targets or gate code. Build on the a-line's own code (`organic/`, `gorge-organic/organic/`, 060's play-out search). Old-stack bots stay usable as *opponents* (g011 at 1 s). Open point: play-out search still borrows dirac/search's world dealer (`DealWorld`, closed list) to deal hidden cards.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** Roadmap proposal 4, on a-line code only: train a3's value head toward half the play-out search's estimate for the move played and half the game result, instead of the result alone (idea from gym's VALUE_BLEND, which helped the g line: removing it lost, 004: 0.405; no gym code). From a3 vs a matched continuation with result-only value targets, same games and CPU.
- **Why it might work:** Results are noisy targets in a luck-heavy game; play-out search scores with a3's value head, so a better value helps both.
- **Expected delta:** 0.53 at 1 s; Brier -5%
- **Deployment mode:** a3 with the a-line's own search at ~1 s per move decides any keep (AGENTS.md §2.5).
- **Primary metric:** blend arm vs matched continuation at 1 s per move (both with play-out search), 300 held-out pairs
- **Secondary (diagnostic):** value error (Brier) on a fixed held-out game set; raw-policy score; calibration curve
- **Decision rule:** CI lower bound > 0.50 → adopt for a4 training. Value error improves but play doesn't → reported as a skill that doesn't pay yet.
- **Organic rule:** no hand-written move rules enter the bot (memory `organic-learning`).

## 2. Setup & Reproducibility
- **Infra needed first:** Shares 067 arm (b)'s searched-move path; run after it.
- **Exact command:** TBD at launch (via `experiments/run_logged.sh 2026-12-07_068_a3-search-value-blend <arm> -- ...`).
- **Hidden-information check:** TBD (play-out search's own test, as 060).

## 3. Compute Budget & Throughput
Budget: 5 wall-h, 25 CPU-h, with a plateau or pair-count stop. Filled in at write-up.

## 4. Game-Play Evaluation Results
Not run.

## 5. Diagnostics & Mechanism Findings
Not run.

## 6. Verdict & Follow-Up
Pending.
