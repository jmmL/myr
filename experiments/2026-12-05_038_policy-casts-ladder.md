---
id: 2026-12-05_038_policy-casts-ladder
date: 2026-12-05
agent: Claude
lane: eval-pilot
status: discard
branch_or_commit: "tools/draftzero-eval/agent.go with new off-by-default -policy-casts and -tactical-only flags (installed as runs/draftzero-gnn/setup/dzgw-agent sha256 17ec147df91c2930; previous binary kept as dzgw-agent.pre-038); managym-pilot/spellbench/arena_smoke.py --dzgw-seat; tools/ladder/ladder.py (new)"
seed: "arena seed 40 for every matchup (same deal sequence)"
budget_wall_h: 1.5
budget_cpu_h: "0.40 used (summed arena self+children rusage)"
games: 1000
records: 0
artifacts: runs/ladder/; tools/ladder/games.jsonl
---

# Let the net choose casts in the Spellbench agent, and seed the shared ladder

## 1. Pre-Stated Hypothesis & Expected Delta
- **Context:**
  - Exp 030 found the Spellbench checkpoint agent never lets the policy choose casts.
    - Under auto-pay each payable cast is a payment action, and the tactical fallback answers those itself.
    - Every external number for our `.dzgw` nets (Spellbench, XMage, DraftZero GNN) is therefore partly the
      fallback's.
  - `-policy-casts` now scores each offered payment action as its plain cast option, appended after the decision's
    options. This is the form dirac's PriorTopK prior trains on (azmcts `priorsWith` payCasts).
  - Smoke test (8 games vs uniform, 0 invalid): 126 cast offers, of which the net cast 72.
- **Arms:** managym arena, seed 40.

  | Arm | Matchup | Pairs | Role |
  |---|---|---:|---|
  | A | `g011c` vs `g011l` (sampled; casts by net vs by fallback) | 100 | primary |
  | B | `g011cg` vs `g011lg` (greedy; the same) | 100 | primary |
  | C | `g011c` vs `mheur` | 50 | ladder |
  | D | `g011cg` vs `mheur` | 50 | ladder |
  | E | `sp1-i0410c` vs `mheur` | 50 | ladder: first exploit-lane net on the ladder |
  | F | `sp1-i0410c` vs `g011cg` | 50 | ladder |
  | G | `tact` vs `uniform` | 50 | ladder: tightens the `uniform` link |

- **Predicted (copied to INDEX):**
  - A = 0.45 and B = 0.47. The raw net is a weaker priority player than its tactical fallback (exp 030: the
    fallback alone beat `ckptl` 0.62), so it probably casts worse too. Greedy narrows the gap.
  - F = 0.50.
- **Rule** (A and B each, paired score, 95% CI):

  | Outcome | Reading |
  |---|---|
  | Lower bound > 0.5 | `-policy-casts` is the default for that mode in external panels |
  | Upper bound < 0.5 | The net casts worse than the fallback; keep casts with the fallback |
  | Otherwise | Inconclusive. Keep the fallback (the published panels' setting) |

  The DraftZero re-run (exp 039) uses the cast mode chosen here.
- **Deployment mode:** raw nets, no search. The Spellbench agent has no search; this measures the deployed external
  agent.
- **Single variable (A/B):** `-policy-casts`. Net, mode, lands, engine and deals are identical.

## 2. Setup & Reproducibility
- `runs/ladder/run-038.sh`: seven `ladder.py play` arms in parallel, each through `experiments/run_logged.sh`.
- Pre-launch smoke: 2–4 pairs each of `ckptc` vs uniform / tact / `ckptl` on managym. 0 invalid games, and casts are
  offered and taken (§1).
- **Hidden-information check:** PASS by protocol.
  - Closed lists.
  - The agent sees only its own seat's v2 observation.
  - Payment actions come from gorge's planner on the neutral session's shadow, rebuilt from that observation.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 0.10 | 10:24–10:30 UTC, seven arms in parallel |
| CPU time (h) | 0.40 | 1,455 CPU-s summed over arms (arena host, engine and agents); about 1.5 CPU-s per game |
| Games | 1,000 | 0 invalid, 0 forced; about 0.6 translation fallbacks per game |
| Throughput | about 3,400 games/h | 7 arms; no manabot or native-policy seat, so much faster than 034 |

The pre-registered 1.5 h budget was far more than needed. Ladder arms without an `mpol` seat cost about 1.5 CPU-s
per game.

## 4. Game-Play Evaluation Results
managym arena, seed 40, sampled unless stated otherwise. The score is the first player's, paired by deal; pair
points are loss / split / sweep.

| Arm | Matchup | Pairs | Score ± 95% CI | Pair points |
|---|---|---:|---|---|
| **A** | `g011c` vs `g011l` (sampled: casts by net vs fallback) | 100 | **0.395 ± 0.064** | 34 / 53 / 13 |
| **B** | `g011cg` vs `g011lg` (greedy: casts by net vs fallback) | 100 | **0.495 ± 0.072** | 27 / 47 / 26 |
| C | `g011c` vs `mheur` | 50 | 0.250 ± 0.090 | 29 / 17 / 4 |
| D | `g011cg` vs `mheur` | 50 | 0.370 ± 0.100 | 21 / 21 / 8 |
| E | `sp1-i0410c` vs `mheur` | 50 | 0.270 ± 0.080 | 25 / 23 / 2 |
| F | `sp1-i0410c` vs `g011cg` | 50 | 0.470 ± 0.103 | 15 / 23 / 12 |
| G | `tact` vs `uniform` | 50 | 0.910 ± 0.054 | 0 / 9 / 41 |

**Ladder after 038** (`tools/ladder/ladder.py fit`, mheur = 0, Bradley–Terry; 2,200 games, including 034's
1,300 imported; 300 bootstrap draws over pairs):

| Player | Elo | 95% CI |
|---|---:|---|
| mheur | 0 | — |
| g011lg | −101 | [−139, −63] |
| g011cg | −108 | [−157, −65] |
| sp1-i0410c | −148 | [−204, −99] |
| tact | −149 | [−198, −112] |
| g011l | −158 | [−203, −113] |
| mpol-ap0-i60g | −183 | [−246, −117] |
| mpol-ap0-i60 | −203 | [−260, −159] |
| g011c | −221 | [−272, −167] |
| uniform | −574 | [−699, −499] |

## 5. Diagnostics & Mechanism Findings
- **Cast routing works.** Per game, from the agents' audit logs:

  | Player | Cast offers | Casts chosen by the net |
  |---|---:|---:|
  | `g011c` (sampled) | 15.3 | 8.3 |
  | `g011cg` (greedy) | 30.2 | 7.8 |
  | `sp1-i0410c` | 20.0 | 8.2 |

  - The greedy net turns down most offered casts. It reaches more cast decisions because it passes on them.
  - 0 invalid games and 0 forced answers across all arms.
- **Predictions:**
  - A = 0.45: the direction held, and the result was worse: 0.395, with an upper bound of 0.459 < 0.5.
  - B = 0.47: 0.495, within its CI.
  - F = 0.50: 0.47, within its CI.
- **Reading.** The raw g011 policy chooses casts worse than gorge's tactical bot when sampled (−0.105), and about as
  well when greedy.
  - The same pattern as lands (030): dirac scores casts only as a search prior, beside the bot's pick (BotPick).
    The raw sampled distribution over casts is not a trained decision rule.
- **Ladder facts:**
  - g011 greedy is still the strongest net. It sits about 100 Elo below mheur, about a 0.36 score.
  - sp1 i0410, the exploit lane's best raw policy, rates level with gorge's tactical bot, below g011 greedy
    (0.47 head-to-head, n.s.).
  - manabot self-play (`mpol-ap0-i60`) is about 100 Elo below g011 greedy.

## 6. Verdict & Follow-Up
- **Verdict:** `discard` for `-policy-casts` as an evaluation default.
  - Sampled: the net casts worse than the fallback. The upper bound is below 0.5.
  - Greedy: inconclusive, so by rule the fallback keeps casts.
  - The flag stays available, off by default.
  - The ladder is seeded and kept as infrastructure (`tools/ladder/`).
- **Exp 039** (DraftZero re-run) uses `--dirac-lands`, greedy, with fallback casts: the ladder's best g011 form.
- **Next:** a net trained to choose casts directly (dirac `LandSearch`/cast search, or the manabot lane) is the only
  way the policy would add value at casts.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-05 10:24 UTC: arm D started (pid 54153): python3 tools/ladder/ladder.py play g011cg mheur --pairs 50 --seed 40
- 2026-12-05 10:24 UTC: arm C started (pid 54152): python3 tools/ladder/ladder.py play g011c mheur --pairs 50 --seed 40
- 2026-12-05 10:24 UTC: arm B started (pid 54151): python3 tools/ladder/ladder.py play g011cg g011lg --pairs 100 --seed 40
- 2026-12-05 10:24 UTC: arm E started (pid 54154): python3 tools/ladder/ladder.py play sp1-i0410c mheur --pairs 50 --seed 40
- 2026-12-05 10:24 UTC: arm F started (pid 54155): python3 tools/ladder/ladder.py play sp1-i0410c g011cg --pairs 50 --seed 40
- 2026-12-05 10:24 UTC: arm A started (pid 54150): python3 tools/ladder/ladder.py play g011c g011l --pairs 100 --seed 40
- 2026-12-05 10:24 UTC: arm G started (pid 54156): python3 tools/ladder/ladder.py play tact uniform --pairs 50 --seed 40
- 2026-12-05 10:27 UTC: arm C exited 0 after 0.03 wall-h
- 2026-12-05 10:27 UTC: arm E exited 0 after 0.03 wall-h
- 2026-12-05 10:27 UTC: arm D exited 0 after 0.04 wall-h
- 2026-12-05 10:27 UTC: arm G exited 0 after 0.04 wall-h
- 2026-12-05 10:27 UTC: arm F exited 0 after 0.05 wall-h
- 2026-12-05 10:29 UTC: arm A exited 0 after 0.08 wall-h
- 2026-12-05 10:30 UTC: arm B exited 0 after 0.08 wall-h
- 2026-12-05 10:30 UTC: last arm exited: INDEX status set to needs-writeup
