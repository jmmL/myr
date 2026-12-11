---
id: 2026-12-04_003_gym-tier1-eval-pilots
date: 2026-12-04
agent: Neon
lane: eval-pilot
status: diagnostic
branch_or_commit: "gym @ 6f9b9a7"
seed: "dev-eval pairs 500..779 / 850..969"
budget_wall_h: -
budget_cpu_h: -
games: -
records: -
artifacts: runs/gym/baseline-3h/diverge_validation.json; runs/gym/baseline-3h/puzzle_pilot_results.json; gym/puzzles/pilot_fdn.json
---

# Tier 1 Evaluation Pilots: `djudge` Divergence Adjudication & 40-Position FDN Tactical Suite

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** (a) Across-turn CRN redeal adjudication (`djudge` + `gym/diverge.py`) ranks `g000–g011` and detects regressions like Arm #1; (b) a frozen 40-position FDN tactical puzzle suite (`gym/puzzles/pilot_fdn.json`) surfaces tactical blunders invisible to aggregate game gates.

## 2. Setup & Reproducibility
- **`djudge` / `diverge.py`:** `126` multi-stage positions (`42` early, `42` mid, `42` late; `dev-eval` pairs `500..779`), adjudicated over `10` CRN redeals per disagreement with a `120`-sim `nonet` continuation judge (`play/cmd/djudge/main.go`, `go test -v ./cmd/djudge` 3/3 pass).
- **`pilot_fdn.json`:** `40` frozen positions (`10` each in `lethal`, `blocks`, `stack_interaction`, `open_mana`; `16` `gorge-start-1` scenarios + `14` `high_q_span` replays + `10` `control` replays from `dev-eval` pairs `850..969`), evaluated at `100` sims across `6` models (`240` evaluations, `0` errors).

## 3. Compute Budget & Throughput
- Diagnostic runs only; zero training compute.

## 4. Results

### 4.1 Divergence Adjudication vs Game Gate (`vs anchor`)
| Comparison | Disagree Rate | `E[wrA - wrB \| disagree]` | Net Delta (all 126) | Indistinguishable Rate | Gate `vs anchor` |
|---|---|---|---|---|---|
| `g000 vs g011` | `0.357` (`45/126`) | `-0.004 ± 0.036` | `-0.0016` | `0.911` (`exact_tie=0.578`) | `0.4150 ± 0.0341` |
| `g001 vs g011` | `0.333` (`42/126`) | `+0.010 ± 0.034` | `+0.0032` | `0.952` (`exact_tie=0.571`) | `0.4250 ± 0.0309` |
| `g003 vs g011` | `0.325` (`41/126`) | `+0.020 ± 0.026` | `+0.0063` | `1.000` (`exact_tie=0.634`) | `0.4375 ± 0.0318` |
| `g005 vs g011` | `0.262` (`33/126`) | `+0.012 ± 0.034` | `+0.0032` | `0.970` (`exact_tie=0.545`) | `0.4475 ± 0.0281` |
| `g008 vs g011` | `0.183` (`23/126`) | `+0.035 ± 0.034` | `+0.0063` | `0.957` (`exact_tie=0.696`) | `0.4700 ± 0.0316` |
| `arm1 g004 vs base g004` | `0.317` (`40/126`) | `-0.015 ± 0.032` | `-0.0048` | `0.950` (`exact_tie=0.650`) | `0.4050` (SPRT) |

- Correlation with `dev_vs_anchor` (`g000–g008`): Spearman $\rho = 0.900$ / Pearson $r = 0.921$ for `mean_diff_given_disagree`.

### 4.2 Frozen 40-Position FDN Tactical Puzzle Pilot
| Evaluator (`100` sims) | Total (`40`) | `lethal` | `blocks` | `stack` | `open_mana` | `gorge-start-1` (`16`) | `high_q_span` (`14`) | `control` (`10`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `nonet` | `32/40` (`0.800`) | `9/10` | `9/10` | `8/10` | `6/10` | `8/16` | `14/14` | `10/10` |
| `baseline_g000` | `33/40` (`0.825`) | `9/10` | `9/10` | `8/10` | `7/10` | `10/16` | `13/14` | `10/10` |
| `baseline_g011` | `30/40` (`0.750`) | `8/10` | `8/10` | `8/10` | `6/10` | `8/16` | `12/14` | `10/10` |
| `arm1_g004` | `31/40` (`0.775`) | `9/10` | `8/10` | `7/10` | `7/10` | `8/16` | `13/14` | `10/10` |
| `arm2_g006` | `32/40` (`0.800`) | `8/10` | `9/10` | `8/10` | `7/10` | `9/16` | `13/14` | `10/10` |
| `arm3_g003` | `32/40` (`0.800`) | `10/10` | `9/10` | `7/10` | `6/10` | `8/16` | `14/14` | `10/10` |

## 5. Diagnostics & Mechanism Findings
- `10` CRN redeals with a `120`-sim `nonet` judge correlates with cross-generation trends (`ρ=0.900`) and detects `arm1` negatively (`-0.015`), but leaves `91.1%–100.0%` of individual position disagreements statistically indistinguishable (`±0.15–0.20` per position).
- In the puzzle pilot, `baseline_g011` committed genuine `high_q_span` blunders on `fdn_lethal_rp_04` and `fdn_blocks_rp_02` (`score=0.12` on CRN adjudication), while 6 `gorge-start-1` scenarios scored `0/6` across all evaluators due to `max_turns=4` being too short for terminal wins.

## 6. Verdict & Follow-Up
- **Verdict:** `diagnostic` — Both tools operational; widen `max_turns=10` (or test root choice directly) on future `gorge-start-1` puzzles and increase CRN redeals when adjudicating individual positions.
