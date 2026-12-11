---
id: 2026-12-07_067_a4-search-targets-retry
date: 2026-12-07
agent: Claude
lane: search-az
status: planned
branch_or_commit: "TBD at launch"
seed: 2034
budget_wall_h: 8
budget_cpu_h: 60
games: 0
records: 0
artifacts: organic/runs/067-a4-search-targets/
---

# a4-search-targets-retry

Registered 2026-12-07 from a review of ideas in `dirac/search` and `gym/` that could carry over to the a line;
amended the same evening so that only the ideas carry over, not the code. Not launched: needs a free CPU slot and
its own lock.

**Stack rule (user, 2026-12-07):** a-line work reuses *ideas* from `dirac/search` and `gym/`, never their code: no dirac/search tree, options or bridge, no gym/ trainer, targets or gate code. Build on the a-line's own code (`organic/`, `gorge-organic/organic/`, 060's play-out search). Old-stack bots stay usable as *opponents* (g011 at 1 s). Open point: play-out search still borrows dirac/search's world dealer (`DealWorld`, closed list) to deal hidden cards.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** Does training on the a-line's own search help once PPO has plateaued? Roadmap proposal 3, rebuilt on a-line code only (no dirac/search tree, no gym/ trainer or targets). Three arms from a3 (055 final), equal CPU-hours: (a) PPO continues; (b) play-out search on ~25% of moves (playout-cap idea from gym), policy target = the search's anchored improvement p'(c) ∝ p(c)·exp(Q(c)/tau) (a Q-carrying target that does not stretch tiny gaps, search review F2), rest of moves played raw and trained by PPO; (c) PPO plus a pull toward the search's choice only where it disagrees with a3. Candidate names a4-ppo / a4-sq / a4-dis; the kept arm becomes a4.
- **Why it might work:** 054 B trained toward dirac/search visit shares at 16-64 sims, which echo the model; the play-out search compares every move with common deals and gives Q for each.
- **Expected delta:** (b) or (c) vs (a) 0.54 at 1 s
- **Deployment mode:** a3 with the a-line's own search at ~1 s per move decides any keep (AGENTS.md §2.5).
- **Primary metric:** (b), (c) each vs (a) at 1 s per move (both with play-out search), 300 held-out pairs; window over last 3 evals
- **Secondary (diagnostic):** raw-policy scores vs (a); agreement with a deep play-out search by decision kind; entropy; land drops
- **Decision rule:** An arm's CI lower bound > 0.50 vs (a) at 1 s → keep as a4 (replicate seed before crowning). All null → park search-guided training.
- **Organic rule:** no hand-written move rules enter the bot (memory `organic-learning`).

## 2. Setup & Reproducibility
- **Infra needed first:** New training path in `organic/` on play-out search (not `train_search.py`'s dirac/search bridge). Smoke: 2 updates per arm; print rows and CPU per update so arms match in CPU (035 lesson). Best after 065 (speed).
- **Exact command:** TBD at launch (via `experiments/run_logged.sh 2026-12-07_067_a4-search-targets-retry <arm> -- ...`).
- **Hidden-information check:** TBD (play-out search's own test, as 060).

## 3. Compute Budget & Throughput
Budget: 8 wall-h, 60 CPU-h, with a plateau or pair-count stop. Filled in at write-up.

## 4. Game-Play Evaluation Results
Not run.

## 5. Diagnostics & Mechanism Findings
Not run.

## 6. Verdict & Follow-Up
Pending.
