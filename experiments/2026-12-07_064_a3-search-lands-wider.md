---
id: 2026-12-07_064_a3-search-lands-wider
date: 2026-12-07
agent: Claude
lane: search-az
status: aborted
branch_or_commit: "TBD at launch"
seed: 2034
budget_wall_h: 0
budget_cpu_h: 0
games: 0
records: 0
artifacts: -
---

# a3-search-lands-wider

Registered 2026-12-07 from a review of ideas in `dirac/search` and `gym/` that could carry over to the a line;
amended the same evening so that only the ideas carry over, not the code. Not launched: needs a free CPU slot and
its own lock.

**Stack rule (user, 2026-12-07):** a-line work reuses *ideas* from `dirac/search` and `gym/`, never their code: no dirac/search tree, options or bridge, no gym/ trainer, targets or gate code. Build on the a-line's own code (`organic/`, `gorge-organic/organic/`, 060's play-out search). Old-stack bots stay usable as *opponents* (g011 at 1 s). Open point: play-out search still borrows dirac/search's world dealer (`DealWorld`, closed list) to deal hidden cards.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** WITHDRAWN before launch (user, 2026-12-07: no old-stack code). Was: turn on dirac/search's land switches and a wider candidate cap for a3's tree. The a-line's own play-out search (060) already weighs every legal move, land plays included, so the idea is already in a-line code.
- **Why it might work:** -
- **Expected delta:** -
- **Deployment mode:** a3 with the a-line's own search at ~1 s per move decides any keep (AGENTS.md §2.5).
- **Primary metric:** -
- **Secondary (diagnostic):** -
- **Decision rule:** -
- **Organic rule:** no hand-written move rules enter the bot (memory `organic-learning`).

## 2. Setup & Reproducibility
- **Infra needed first:** -
- **Exact command:** TBD at launch (via `experiments/run_logged.sh 2026-12-07_064_a3-search-lands-wider <arm> -- ...`).
- **Hidden-information check:** TBD (play-out search's own test, as 060).

## 3. Compute Budget & Throughput
Budget: 0 wall-h, 0 CPU-h, with a plateau or pair-count stop. Filled in at write-up.

## 4. Game-Play Evaluation Results
Not run.

## 5. Diagnostics & Mechanism Findings
Not run.

## 6. Verdict & Follow-Up
Withdrawn before launch: withdrawn: superseded by 060 (play-out search weighs every move incl. lands); old-stack tree not used.
