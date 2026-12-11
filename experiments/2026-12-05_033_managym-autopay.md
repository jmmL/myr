---
id: 2026-12-05_033_managym-autopay
date: 2026-12-05
agent: Claude
lane: managym-pg
status: discard
branch_or_commit: "manabot/ @ 9b7f9d32dff0d9b9d83ed45fe6de1fad8291fbdb (unmodified); managym-pilot/fdn_w64l2.py new field mana_payment (default manual = 029-032 behaviour) passed as SelfPlay.observation=ObservationConfig(mana_payment=...); job `autopay` in managym-pilot/fdn_w64l2_seeds.py; evaluator managym-pilot/eval_fdn.py"
seed: "run seeds 0 and 1 (deck_seed 0); eval 29 (vs heuristic), 33 (head-to-head)"
budget_wall_h: 1.5
budget_cpu_h: ~1.9 (training ~1.4 est. + evals 0.54)
games: 8672 self-play + 1600 eval
records: 1041275 learner transitions
artifacts: ~/.etude/track/fdn-w64l2-autopay/autopay@{0,1}; runs/managym-spellbench/eval-033
---

# manabot on FDN: engine-funded mana payment instead of manual taps

## 1. Pre-Stated Hypothesis & Expected Delta
- **Context:**
  - manabot's default `mana_payment="manual"` makes the policy fund each cost by choosing taps.
  - Our runs 029, 031 and 032 plateau at about 0.20 against the managym heuristic by u40–60.
  - manabot's `experiments/reports/mana_taps.md` counts 25% fewer surfaced decisions per game with
    `mana_payment="auto"` (floats off), but its training comparison kept manual payment. Training with auto payment
    is untested.
- **Hypothesis:** letting the engine fund payments shortens the credit-assignment chain and removes a class of
  losing mistakes (mis-tapped colours, unfunded casts). The same 60 updates should then learn a stronger policy.
- **Predicted:**
  - autopay i60 scores ≥ 0.30 against the managym heuristic. Manual i60 is 0.19 for 029 and 0.215 for 031, both seed 0.
  - autopay i60 scores ≥ 0.60 head-to-head against the manual compressed run of the same seed at i60: 029 for seed 0,
    032 `compressed@1` for seed 1. 100 pairs each.
- **Null:** the head-to-head CIs cover 0.5.
- **Single variable:** `mana_payment` auto vs manual. Everything else is 029's config: compressed schedule over 120
  steps, 64 streams, 256 decks, deck_seed 0. The MLX caps are 032's lower ones, which bound memory only. Runs stop at
  u60 with `etude --until updates=60`, so the schedule at i60 matches 029's.
- **Evaluation fairness:** each seat plays in the payment mode its checkpoint was trained in, as the evaluator reads
  it from the checkpoint. The managym heuristic plays manual, as in 029. Auto payment is engine help that an
  external engine (Spellbench/XMage) would have to supply for deployment; this is noted, not tested.

## 2. Setup & Reproducibility
```bash
cd manabot && uv run etude train ../managym-pilot/fdn_w64l2_seeds.py --job autopay --seed <0|1> \
  --experiment fdn-w64l2-autopay --until updates=60
```
- Orchestrated by `runs/managym-spellbench/eval-032/finish.sh` after 032's arms stop.
- Smoke checks (CPU torch, 1 update):
  - The checkpoint records `mana_payment='auto'`; 031's records `'manual'`.
  - Three eval pairs against the heuristic finished with no failures.
- **Hidden-information check:** PASS by configuration (closed decklists). Payment mode adds no opponent information.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 0.85 | 04:42–05:33 UTC including evals. Training 2,376 s (seed 0) and 2,590 s (seed 1), side by side |
| CPU time (h) | ~1.9 | Training not metered: about 1.4 estimated (as 029, per training second). Evals 0.54 (summed game seconds) |
| Games | 8,672 self-play (4,370 + 4,302); 1,600 eval | 0 dropped, 0 incomplete |
| Learner transitions | 1,041,275 (493,923 + 547,352) | |
| Footprint | 3.8 GB (seed 0) after the first update | 49% free before seed 1 started |
| Throughput | 8.2k and 10.3k games/h at the end | Ran alongside 032's evals and 034's arena arms |

**Decisions per game, mean over the run at equal updates:**

| Run | Payment | Run seed | Decisions per game |
|---|---|---|---|
| autopay@0 | auto | 0 | 113 |
| autopay@1 | auto | 1 | 127 |
| compressed@1 (032, u61) | manual | 1 | 153 |
| 029 (u120 mean, so ≤ its u60 mean) | manual | 0 | 137 |

Auto payment cut surfaced decisions by about 17% at seed 1 and at least 17% at seed 0, close to the 25% in
manabot's mana_taps report.

## 4. Game-Play Evaluation Results
Raw checkpoints, sampled, 100 pairs each. Each seat plays in the payment mode recorded in its checkpoint.

| Checkpoint | Seed 0, auto | Seed 0, manual | Seed 1, auto | Seed 1, manual |
|---|---|---|---|---|
| | autopay@0 | 029 | autopay@1 | 032 compressed@1 |
| i20 vs heuristic | 0.105 ± 0.040 | 0.100 | 0.120 ± 0.042 | — |
| i40 vs heuristic | 0.165 ± 0.046 | 0.190 | 0.200 ± 0.052 | 0.200 |
| i60 vs heuristic | **0.225 ± 0.056** | 0.190 | **0.220 ± 0.051** | 0.205 |

Against the heuristic, seed 29, the same deals as 029–032. Pair points at i60: seed 0 59 / 37 / 4; seed 1 57 / 42 / 1.

**Head-to-head at i60, auto vs manual, same run seed** (seed 33, 100 pairs each):

| Matchup | Score (auto's) | Pair points 0 / ½ / 1 |
|---|---|---|
| autopay@0 i60 vs 029 i60 | **0.500 ± 0.052** | 14 / 72 / 14 |
| autopay@1 i60 vs compressed@1 i60 | **0.515 ± 0.060** | 17 / 63 / 20 |

## 5. Diagnostics & Mechanism Findings
- **Both predictions refuted:**
  - vs the heuristic at i60: 0.225 and 0.22, predicted ≥ 0.30. That is +0.035 and +0.015 over manual at the same
    seed, inside the CI.
  - Head-to-head: 0.50 and 0.515, predicted ≥ 0.60. Both CI upper bounds (0.552, 0.575) exclude 0.60.
- **Auto payment buys nothing in strength per update.** Mana-tap decisions were not what held these policies at
  0.20. After 40–60 updates a manual policy has evidently learned to pay well enough that the engine's funding adds
  nothing measurable.
- **It is cheaper per game.** About 17% fewer surfaced decisions means less inference and less learner work per game
  at the same games per update (73 vs 68 games/update). Wall-clock times here are too contended to measure the
  saving cleanly.
- **Entropy ended lower:** 0.41 and 0.28 vs 0.51 for compressed@1. With payment steps gone, the remaining decisions
  are mostly strategic.
- **Deployment cost:** an auto-payment policy needs the host engine to fund payments the way managym does. A
  Spellbench or XMage bridge would have to replicate that.

## 6. Verdict & Follow-Up
- **Verdict:** `discard` as a strength lever. Auto payment equals manual head-to-head at two seeds (0.500 ± 0.052,
  0.515 ± 0.060) and against the heuristic (+0.015 to +0.035, inside the CI).
- Keep the `mana_payment` field (default manual) for throughput-bound runs, where about 17% fewer decisions per game
  may be worth it.
- **Next:** the plateau at about 0.20 survives schedule, seed and payment mode. Two levers remain:
  - Data per update: 9.4k transitions/update here vs about 48k in manabot's w64 trophy run.
  - Capacity, which manabot's own data say pays off only after many hours.
