---
id: 2026-12-04_023_oracle-aux-heads
date: 2026-12-04
agent: Claude (pre-registered; runner unassigned)
lane: gym-az
status: aborted
branch_or_commit: "gym/train.py (two training-only heads + loss), gorge-up dirac/cmd/dplay recorder (oracle labels in a separate shard column). Exported inference model drops the heads."
seed: 0 (as baseline-3h); eval dev 10000
budget_wall_h: 1.5 (cap)
budget_cpu_h: 12.0 (cap)
games: -
records: -
artifacts: runs/gym/arm-oracle-1h
---

# Training-only oracle value and Q heads distilled from a true-state search

## 1. Pre-Stated Hypothesis & Expected Delta
- **Source:** Playmat AI distils value and per-action Q (`act_q`) from a perfect-information "Oracle" teacher that
  sees the hidden hand (huggingface.co/nerijs/playmat-ai-checkpoints). Self-reported. The card does not isolate the
  oracle's contribution.
- **Rule:** AGENTS.md allows privileged targets only as training-only auxiliary heads. Inference inputs stay the
  redacted view.
- **Hypothesis:** Extra targets that know the true hidden state give the shared trunk a lower-variance value signal
  than game outcomes. This improves the deployed (redacted) network under search.
- **Arm:** at each recorded decision, run a cheap oracle search: 32 sims on the **true** state (real hands and
  library order, no determinization), same net and cpuct. Record:
  - `v_oracle`: its root value.
  - `q_oracle[a]`: its Q for each candidate. Unvisited candidates are masked.

  Two new heads on the trunk predict these: MSE for value, and visit-weighted MSE on visited candidates for Q. Weight
  `lambda = 0.25` each. The main policy and value targets are unchanged (CQ policy, `VALUE_BLEND 0.5`). The oracle
  search is never used to choose moves.
- **Expected delta:** **+0.01 to +0.02** equal-time vs the baseline at matched generation (real >= +0.02: about 25%).
  Arms 004-006 all failed, so the base rate for gym arms is low. The oracle search costs about +32% search CPU per
  recorded decision, so equal wall time means fewer games. That is a deliberate equal-CPU test.
- **Single variable changed:** the two auxiliary heads and their oracle labels.

## 2. Setup & Reproducibility
- **Prerequisites:**
  1. A recorder hook in dplay. On recorded decisions only, run the 32-sim search on a clone of the true state and
     write `v_oracle`/`q_oracle` to a separate shard array that the feature builder never reads.
  2. Heads and loss in `gym/train.py`.
  3. An export path that drops the heads, with a `gonet`/`netsimd` parity check showing the exported net's outputs
     equal the trunk + policy + value outputs.
- **Run:** follow the experiments 004-006 protocol. From scratch, seed 0, `GYM_BUDGET=3600 gym/run.sh
  runs/gym/arm-oracle-1h`. Then:
  ```bash
  gym/gate_v2.sh sprt runs/gym/arm-oracle-1h/gens/gNNN/model.dzgw runs/gym/baseline-3h/gens/gNNN/model.dzgw \
    --split dev --seed 10000 --equal-time --min-gain 0.02
  ```
  Compare at the last generation the arm completes (expected g003-g004).
- **Hidden-information check:** `--check-hidden` must pass on the exported net. Also do a code-level check that
  oracle arrays are absent from every inference feature path, plus a unit test: zeroing `v_oracle`/`q_oracle` changes
  no exported weight's forward output for a fixed checkpoint.

## 3. Compute Budget & Throughput
1 h self-play and training (8 workers) plus about 0.5 CPU-h SPRT. Log games/h and records/h against baseline-3h
g000-g004 (11,992 games/h). Gym and gorge-up are unlocked, but the run needs the CPU that `track-a-search-free` holds
(`exclusive-8w`). Launch only after that lock is released or the user coordinates.

## 4. Game-Play Evaluation Results
| Checkpoint | Opponent | Mode / Equal-Time | Split & Seed | Pairs | Paired Score (± 95% CI) | Breakdown |
|---|---|---|---|---:|---|---|
| arm-oracle gNNN | baseline-3h gNNN | search, equal-time SPRT | dev 10000 | <=1000 | pending | |

## 5. Diagnostics & Mechanism Findings
- Oracle-head R^2 on held-out records, and how far the main value head's Brier moves toward the oracle's (alarms only,
  never selection).
- The gap between `v_oracle` and the determinized root value by turn bucket. This shows how much hidden information
  matters, and where.
- Throughput penalty vs baseline.

## 6. Verdict & Follow-Up
- **Keep** on SPRT ACCEPT, then confirm on `--split confirm` and seed 1 as Tier 2 requires. **Discard** on REJECT.
- **Follow-ups:**
  1. Hidden-hand composition head (Playmat's "threat head"): a cheaper target with no oracle search.
  2. A separate omniscient teacher network for value distillation, if this arm's oracle heads show signal.

**Aborted 2026-12-05 before launch (user's call; no compute spent, no games played).** The user judged the g011
parent objectively weak, with the lane stuck in a high local minimum (042: g023 vs g011 0.5065 ± 0.0141 over 1,000
pairs, dev curve flat g014–g024). Incremental rungs layered on g011 are not worth running. Re-register under a new ID
if this idea is revived on a different parent.
