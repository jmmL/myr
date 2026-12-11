---
id: 2026-12-05_030_managym-adapter-fidelity
date: 2026-12-05
agent: Claude
lane: eval-pilot
status: keep
branch_or_commit: "runs/managym-spellbench/fidelity-030/diag-src (copy of tools/draftzero-eval/agent.go + exp 028 diag counters + exp 030 input census and -tactical-only control; builds against local gorge-up 28d54c578e + exp 028 patch); managym-pilot/spellbench/arena_smoke.py adds the `tact` bot"
seed: "census 30; g011-vs-uniform 130/230; tact-vs-uniform 330; g011-vs-tact 430/530 (managym), 630/730 (gorge env)"
budget_wall_h: 0.75
budget_cpu_h: 1.35
games: 1174 Spellbench
records: 0
artifacts: runs/managym-spellbench/fidelity-030
---

# Does managym's observation projection cripple Gorge's neutral adapter, and what does the checkpoint decide there?

## 1. Pre-Stated Hypothesis & Expected Delta
- **Question (from exp 028):** g011 through Gorge's neutral adapter scored 0.344 ± 0.194 against uniform on managym
  (exp 026, 16 pairs) but 0.658 ± 0.089 on gorge's own env (exp 028, 60 pairs). 028 suspected fields the managym
  adapter leaves null.
- **Step 1, census (16 games per engine, seed 30):** an instrumented agent (`bin/dzgw-agent-diag3`) records what the
  policy is shown and picks: per-column non-zero rate and mean of the 92 dense state columns, sparse and entity
  counts, option encodings, and the option kind chosen against what was on offer.
- **Registered after the census, before any re-measure:**
  1. **A.** g011 neutral vs uniform on managym, 60 pairs: score ≥ 0.55, CI overlapping gorge's 0.658. That is, 026's
     0.344 was mostly small-sample noise.
  2. **B.** The agent's tactical fallback alone (`tact`, `-tactical-only`) vs uniform on managym, 60 pairs: about
     the same as A.
  3. **C.** g011 vs `tact`, 100 pairs on managym, then 100 on gorge env: 0.45–0.55. The census shows the policy
     never chooses which spell to cast (§5), so the checkpoint's own share of play is small.
- **Added after A came in at 0.433 ± 0.095 (A failed), before B and C finished:**
  - **D.** `tact` vs uniform on gorge env, 60 pairs (seed 331).
  - **E.** Spellbench `heuristic` vs uniform on gorge env, 30 pairs (seed 332).

  These separate an engine effect on the opponent (uniform stronger on managym) from an effect on the agent. If
  heuristic-vs-uniform is about 0.56 on gorge env, as on managym and XMage, and `tact` drops between engines like
  g011, the agent's fallback path is engine-sensitive.
- **Results so far:**

  | Arm | Score |
  |---|---|
  | B: `tact` vs uniform, managym | 0.892 ± 0.053 |
  | C: g011 vs `tact`, managym | 0.075 (both seeds) |
  | D: `tact` vs uniform, gorge env | 0.918 ± 0.052 |
  | E: `heuristic` vs uniform, gorge env | 0.640 ± 0.120 |

  The policy's own decisions are strongly harmful. Mechanism candidate:
  - g011 is trained on dirac candidates encoded at gorge's **native** priority-list positions (dirac
    `feat/listpos.go`): hand-walk options, one manual mana-tap slot per source, abilities, `pass`, `concede`, then
    synthetic casts. The option row includes `odIndex = idx/(n−1)`.
  - The neutral agent instead lists `pass` first, with no tap or concede slots.
  - `BotPick` is ruled out: g011's `ResidualW` is 0.
- **Registered before running F/G (agent `bin/dzgw-agent-diag4 -gorge-order`, bot `ckpto`):** the same agent, with
  priority options encoded at gorge-native positions. Untapped lands it controls stand in for the tap slots, plus one
  concede slot. Casts are still the fallback's.
  - **F.** `ckpto` vs `tact` on managym, 40 pairs (seed 830): ≥ 0.25, up from 0.075.
  - **G.** `ckpto` vs `ckpt` on managym, 40 pairs (seed 930): ≥ 0.60.
- **F/G results:** F 0.125 ± 0.076, G 0.550 ± 0.104. Both predictions failed; list position is at most a minor part.
- **Registered before running H/I (`bin/dzgw-agent-diag5 -policy-kinds`):** localise the harm by decision class, each
  vs `tact` on managym, 30 pairs.
  - **H.** `ckptp`: policy at priority only (seed 1030).
  - **I.** `ckptr`: policy for target/choose/attackers/blockers only (seed 1130).
  - Prediction: H carries most of the harm (H ≤ 0.2, I ≥ 0.35).
- **H/I results:** H 0.150 ± 0.083, I 0.517 ± 0.099 (prediction met).
- **Disagreement log** (`bin/dzgw-agent-diag6`, `ckptp` vs `tact`, 10 pairs, seed 1230): at priority, when the
  fallback's answer is a land play, the policy passes 11.9 times per game and plays the land 4.1 times.
- **Why:** dirac never offers land plays to the network. `search/points.go` says "land plays are never candidates";
  a priority whose bot answer is a land play is played unsearched, land first, unless `LandSearch` is on. The gym and
  exploit recipes never set it, so g011 never learned to score a land against pass.
- **Registered before running J/K/L (`bin/dzgw-agent-diag7 -dirac-lands`, bot `ckptl`):** the agent plays the
  fallback's land drop unasked, as dirac does; everything else unchanged.
  - **J.** `ckptl` vs `tact`, managym, 40 pairs (seed 1330): 0.40–0.60, up from 0.075.
  - **K.** `ckptl` vs uniform, managym, 40 pairs (seed 1430): ≥ 0.80, up from 0.433.
  - **L.** `ckptl` vs `tact`, gorge env, 30 pairs (seed 1530): 0.40–0.60.

## 2. Setup & Reproducibility
- Spellbench arena runner, live validator, closed lists, no mulligans, engine auto-pay, as in 026/028. Seat-swapped
  off-mirror pairs from the first 64 admitted DraftZero FDN decks.
- **Command:** `runs/managym-spellbench/fidelity-030/arms.sh <engine> <left:right> <seed> <pairs>`, which wraps
  `managym-pilot/spellbench/arena_smoke.py --agent-bin .../dzgw-agent-diag<N>`. The agents are cumulative builds of
  `diag-src/agent.go`. Each adds an off-by-default flag; with no flags all are the 028 agent plus logging.
  - `diag3`: input census and `-tactical-only`.
  - `diag4`: `-gorge-order`.
  - `diag5`: `-policy-kinds`.
  - `diag6`: fallback-vs-policy log.
  - `diag7`: `-dirac-lands`.
- Bots in `arena_smoke.py`:
  - `ckpt`: the 028 agent.
  - `tact`: `-tactical-only`.
  - `ckpto`: `-gorge-order`.
  - `ckptp` / `ckptr`: `-policy-kinds`.
  - `ckptl`: `-dirac-lands`.
- **Hidden-information check:** PASS by protocol. Closed lists; the agent sees only the v2 observation of its own seat.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 0.75 | 01:43–02:27 UTC; 1.29 h summed over parallel runs |
| CPU time (h) | 1.35 | engines, agents and Python host; about 4 CPU-s per game |
| Games | 1,174 | 20 non-natural (gorge env V1 bugs, as in 028), pairs dropped |
| Machine | shared | exp 029 training on the GPU, its checkpoint evals, all arena runs at nice 10 |

## 4. Game-Play Evaluation Results
Sampled policy throughout. Scores are the left bot's, paired over seat-swapped pairs; closed lists, auto-pay.

| Arm | Left | Right | Engine | Seed(s) | Pairs | Paired score ± 95% CI | `[loss, split, sweep]` |
|---|---|---|---|---|---:|---|---|
| A | g011 (`ckpt`) | uniform | managym | 130, 230 | 60 | 0.433 ± 0.095 | pooled; 0.367 / 0.500 per seed |
| B | `tact` | uniform | managym | 330 | 60 | 0.892 ± 0.053 | [0, 13, 47] |
| C | g011 (`ckpt`) | `tact` | managym | 430, 530 | 100 | 0.075 ± 0.035 | [85, 15, 0] |
| D | `tact` | uniform | gorge env | 331 | 49 | 0.918 ± 0.052 | [0, 8, 41] |
| E | Spellbench `heuristic` | uniform | gorge env | 332 | 25 | 0.640 ± 0.120 | [2, 14, 9] |
| F | `ckpto` (gorge order) | `tact` | managym | 830 | 40 | 0.125 ± 0.076 | [31, 8, 1] |
| G | `ckpto` | `ckpt` | managym | 930 | 40 | 0.550 ± 0.104 | [7, 22, 11] |
| H | `ckptp` (policy at priority only) | `tact` | managym | 1030 | 30 | 0.150 ± 0.083 | [21, 9, 0] |
| I | `ckptr` (policy except priority) | `tact` | managym | 1130 | 30 | 0.517 ± 0.099 | [4, 21, 5] |
| **J** | **`ckptl` (dirac lands)** | `tact` | managym | 1330 | 40 | **0.381 ± 0.099** | [14, 21, 4] |
| **K** | **`ckptl`** | uniform | managym | 1430 | 40 | **0.900 ± 0.063** | [0, 8, 32] |
| **L** | **`ckptl`** | `tact` | gorge env | 1530 | 26 | **0.442 ± 0.157** | [10, 9, 7] |

Census (seed 30, 16 games per engine, `ckpt` vs uniform) scored 0.625 on both engines and is not used for strength.

## 5. Diagnostics & Mechanism Findings
- **Input fidelity is not the problem.** The policy's encoded inputs have the same coverage on managym and gorge env.
  - Sparse features: 161.8 vs 161.9 per state. Entity cards: 18.2 vs 17.6. Option slots: 7.3 vs 7.5.
  - All 92 dense columns have similar non-zero rates. The one visible gap is stack depth (column 21): non-zero in 2%
    of managym decisions vs 10% on gorge env, because managym poses fewer priority windows with a non-empty stack.
- **Routing.** In both engines the policy never chooses which spell to cast. Under auto-pay the neutral decision lists
  almost no cast options. Gorge's tactical fallback answers casts with a payment plan, which bypasses the policy
  (`skip_payment`, about 8 per game). The policy answers about 22–40 decisions per game: pass vs land drop vs ability,
  discards and choices, attacks and blocks.
- **The deployed checkpoint is far weaker than its own fallback.**
  - The tactical fallback alone beats uniform 0.89–0.92 on both engines.
  - Adding g011's decisions drops that to 0.43 (managym) and 0.66 (gorge env, exp 028), and to 0.075 head-to-head
    against the fallback alone.
  - The harm is all at priority (H 0.15, I 0.52).
- **Mechanism: land drops.**
  - When the fallback's answer is a land play, the policy passes 11.9 times per game and plays the land 4.1 times.
  - Dirac never shows land plays to the network. `search/points.go`: "land plays are never candidates"; a land-play
    bot answer is played unsearched, land first, unless `LandSearch` is set.
  - No gym or exploit recipe sets it (`exploit/xp.py` `LEARNER_OPT`/`TARGET`, `gym/`). So the land-vs-pass score is
    untrained, and a sampled policy mostly passes.
- **Fix:** play the fallback's land unasked, as dirac does (`-dirac-lands`).
  - It raises g011 from 0.433 to 0.900 vs uniform on managym (K), and from 0.075 to 0.381 vs `tact` (J).
  - On gorge env it reaches 0.442 vs `tact` (L).
  - The remaining gap to the fallback is in line with the dirac-native evidence that g011's sampled policy is
    roughly level with, or a little below, the dirac bot (exp 008: sp1 i0440 sampled 0.528 vs bot and 0.577 vs g011p).
- **Option-list positions** (`odIndex`, F/G) are a minor effect at most. F stays at 0.125, and G's 0.55 is not
  significant.
- **Uniform is stronger on managym than on gorge env** (E 0.640 here vs 0.56 on managym in 026; `tact` 0.892 vs
  0.918). Those differences are within CIs; A vs 028's gorge figure is mostly the land bug amplified by different
  game flow, not opponent strength.

## 6. Verdict & Follow-Up
- **Verdict:** `keep`. Exp 026/028's "weak adapter" was not observation fidelity. It is a deployment bug in our
  Spellbench checkpoint agent (`tools/draftzero-eval/agent.go`): it asks the gym net to score land drops the net was
  never trained on. Playing the fallback's land unasked, as dirac does, takes g011 from 0.43 to 0.90 vs uniform.
- **Consequences:**
  - Every Spellbench / DraftZero-GNN / XMage number for a `.dzgw` checkpoint so far was produced with this handicap.
    That includes exp 018's panel, 026 and 028. Those numbers understate our checkpoints and should not be compared
    with results from the fixed agent.
  - Exp 028's "native vs neutral" comparison is confounded by the same bug.
- **Next:**
  1. Port `-dirac-lands` to `tools/draftzero-eval/agent.go`. Decide with the user whether it becomes the default; it
     changes the evaluator's identity, so prior panels stay comparable only with it off.
  2. Re-run the exp 018 DraftZero-GNN panel with the fix.
  3. For a training-side fix, set `LandSearch` (and maybe `LandPick`) in a gym arm so the net learns land timing,
     or keep land-first in every deployment.
  4. The policy still never chooses casts in Spellbench. Scoring planner-paid casts would need gorge's
     `priorsWith(..., payCasts=true)` logic with a neutral-session planner.
