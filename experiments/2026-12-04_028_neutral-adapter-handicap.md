---
id: 2026-12-04_028_neutral-adapter-handicap
date: 2026-12-04 (paused by the user at 164/300 + 148/300 games; completed 2026-12-05)
agent: Claude
lane: eval-pilot
status: diagnostic
branch_or_commit: "local gorge-up patch (never pushed): server/spellbench/env/server.go and cmd/spellbench-gorge-env/main.go gain -format / -decklists flags and drop terminal x_gorge in that mode (defaults unchanged); tools/draftzero-eval/agent.go gains -native (default off); managym-pilot/spellbench/arena_smoke.py --engine gorge"
seed: "h2h 28/128/228; native-vs-uniform 29; neutral-vs-uniform 129/229; dirac 28"
budget_wall_h: 0.75
budget_cpu_h: 0.9
games: 902 Spellbench + 300 dirac
records: 0
artifacts: runs/managym-spellbench/adapter-028
---

# How much does Gorge's neutral Spellbench adapter cost our checkpoint?

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis (from exp 026):** g011 through Gorge's neutral adapter scored below 0.5 against uniform random on
  managym (0.344) and XMage (0.375). The adapter's rebuild of a gorge view from the v2 observation was suspected to
  cripple the checkpoint.
- **Test:** on gorge's own Spellbench env, the same `dzgw-agent` (same g011, sampled, same tactical fallback) plays
  two ways:
  - **native**: it reads `x_gorge_view_v1`, gorge's own seat view and native decision;
  - **neutral**: it rebuilds from the v2 observation alone.
- **Predicted:** native beats neutral head-to-head at ≥ 0.60, and scores ≥ 0.70 against uniform while neutral scores
  about 0.35.
- **Context leg:** dirac-native g011 policy vs dirac's random seat.

## 2. Setup & Reproducibility
- **Engine:** `spellbench-gorge-env` (gorge-up `28d54c578e` plus the local patch above) with
  `-format fdn-limited-bo1 -decklists` and auto-pay. gorge's env only offered `pauper-bo1` catalog decks. Its
  terminal `x_gorge` diagnostics field is refused by our pinned Spellbench host (51fb9825), so the patch drops it in
  that mode.
- **Run:** Spellbench's own arena runner (`runner.play_one`), live validator, closed lists, no mulligans. Seat-swapped
  off-mirror pairs from the first 64 DraftZero FDN decks managym admits.
- **Commands:**
  ```bash
  draft-zero/.venv/bin/python managym-pilot/spellbench/arena_smoke.py --out runs/managym-spellbench/adapter-028/<run> \
    --engine gorge --pairs <P> --seed <S> --checkpoint runs/gym/baseline-3h/gens/g011/model.dzgw \
    --agent-bin runs/managym-spellbench/adapter-028/bin/dzgw-agent --matchups ckptn:ckpt | ckptn:uniform | ckpt:uniform
  cd exploit && ../draft-zero/.venv/bin/python ../managym-pilot/spellbench/dirac_vs_random.py \
    ../runs/managym-spellbench/adapter-028/dirac-vs-random 150 28
  ```
  The 2026-12-04 runs were stopped by the user mid-run. Completed pairs were kept and topped up on fresh seeds
  (`topup.sh`).
- **Hidden-information check:** PASS by protocol. Closed lists, and both modes see only their own seat's view.
  `x_gorge_view_v1` is gorge's per-seat view.

## 3. Compute Budget & Throughput
| Metric | Value |
|---|---|
| Wall | about 0.75 h across both days |
| CPU | about 0.9 h (gorge env, agents and Python host, about 4–5 CPU-s per game) |
| Games | 902 Spellbench (304 h2h, 148 native vs uniform, 150 neutral vs uniform, 300 earlier and diagnostic); 300 dirac |
| Invalid | 49 Spellbench games hit validator V1 (gorge env bugs, §5); their pairs are dropped |

## 4. Game-Play Evaluation Results
| Left | Right | Engine | Seeds | Pairs | Paired score ± 95% CI | `[loss, split, sweep]` |
|---|---|---|---|---:|---|---|
| g011 native view | g011 neutral rebuild | gorge env | 28, 128, 228 | 138 | **0.283 ± 0.054** | [72, 54, 12] |
| g011 native view | uniform | gorge env | 29 | 54 | 0.333 ± 0.090 | [24, 24, 6] |
| g011 neutral rebuild | uniform | gorge env | 129, 229 | 60 | **0.658 ± 0.089** | [8, 25, 27] |
| g011 neutral rebuild | uniform | managym (exp 026) | 26 | 16 | 0.344 ± 0.194 | [8, 5, 3] |
| g011 neutral rebuild | uniform | XMage (exp 026) | 26 | 8 | 0.375 ± 0.245 | [3, 4, 1] |
| g011 dirac policy (sampled) | dirac `random` seat | dirac native | dev eval 28 | 150 | 0.853 ± 0.037 | [0, 44, 106] |

## 5. Diagnostics & Mechanism Findings
- **The hypothesis is refuted.** On gorge's own engine the neutral rebuild is the stronger mode: it beats native
  0.717 head-to-head, and beats uniform 0.66 where native manages 0.33.
- **Why native mode is weak here.** Native mode asks the policy once per gorge-native decision, then maps the plan
  onto the wire candidates.
  - About 25.5 plans per game match no wire candidate and are replaced by a fallback; neutral mode has 0.1.
  - Another 135 per game are "forced" plan misses.
  - The `x_gorge_view_v1` path does not round-trip cleanly with this Spellbench pin and auto-pay. It is not a clean
    native reference, so the clean isolation of the rebuild that this experiment aimed at was not obtained.
- **Decision coverage is not the mechanism.** An instrumented agent copy (`bin/dzgw-agent-diag`, 10 + 4 games)
  shows neutral mode's priority windows are mostly pass-only. Native lists them as "pass, concede" and counts them as
  scored. Real choices reach the policy in both modes at similar rates.
- **What the data do show.** The adapter path is engine-dependent:
  - On gorge's env, where the v2 observation is gorge's own export, neutral g011 is a solid player (0.66 vs uniform).
  - On managym and XMage it fails to beat uniform (0.34, 0.375), with almost no translation fallbacks (12 in 2,057
    on managym).
  - The likely loss is the fidelity of the rebuilt view on foreign engines: fields an engine leaves null or encodes
    differently, which the rebuild fills with defaults. That would make exp 018's XMage panel an understatement of
    our checkpoints, as exp 026 suspected, but for an engine-fidelity reason, not a flaw in the rebuild itself.
- **gorge env bugs against Spellbench 51fb9825** (V1, 5.4% of games): chosen colours are emitted as `R` or `U`
  instead of `red` or `blue`, and one subtype is not snake_case (`b.o.b.`).

## 6. Verdict & Follow-Up
- **Verdict:** `diagnostic`. The pre-stated prediction failed in direction. The neutral adapter is not inherently
  crippling: on gorge's engine it plays well. Its weakness on managym and XMage is engine-specific.
- **Next:**
  1. Diff the neutral rebuild's view against the true gorge view on the same states for a managym-hosted game, for
     example by replaying a managym game's v2 observations into the rebuild and comparing the policy features to
     dirac's encoding. That localises which observation fields cost the most.
  2. Fill the null observation flags in the managym adapter (exp 026 left everything but `keywords` null), then
     re-measure neutral g011 vs uniform on managym.
  3. Do not use `x_gorge_view_v1` native mode as a reference until its plan-to-candidate mapping is fixed.

## 7. Superseded mechanism (added 2026-12-05 by exp 030)
Exp `2026-12-05_030_managym-adapter-fidelity` found the cause of the weak managym and XMage numbers. It is not
rebuilt-view fidelity: the policy's encoded inputs have the same coverage on managym and gorge env. The agent asks
the gym net to score the fallback's land drops against pass, which dirac never trains (land plays are never
candidates), and the net mostly passes. With `-dirac-lands`, g011 vs uniform on managym rises from 0.43 to 0.90.
The same bug affects both modes compared here, so §5's native-vs-neutral reading is confounded.
