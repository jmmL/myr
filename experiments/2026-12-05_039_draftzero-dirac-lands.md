---
id: 2026-12-05_039_draftzero-dirac-lands
date: 2026-12-05
agent: Claude
lane: eval-pilot
status: planned
branch_or_commit: "tools/draftzero-eval (evaluate.py run; agent sha256 17ec147df91c2930, flags as exp 038); DraftZero FDN GNN as in 018"
seed: "schedule seeds 39001-39003 for both arms (paired by seed and pair)"
budget_wall_h: 1.5
budget_cpu_h: "~4 expected"
games: 240
records: 0
artifacts: runs/draftzero-gnn/eval-039/
---

# DraftZero GNN panel re-run with the land-drop fix

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why:**
  - Exp 018 (g011 1–0–3 against the DraftZero GNN at 8 simulations, 2 pairs) ran with the land-drop bug found in
    030. Every external number for our nets understates them.
  - 030 recommended a re-run with `--dirac-lands`, and 038 chose fallback casts.
- **Arms:** g011 greedy against the frozen DraftZero FDN GNN at 8 PIMC simulations (018's budget) on the XMage
  panel. Three processes per arm, schedule seeds 39001–39003, the same deals in both arms.

  | Arm | Agent flags | Ladder name |
  |---|---|---|
  | `lands` | `--dirac-lands` | g011lg |
  | `nolands` | none, the pre-030 agent behaviour (018's setting) | — |

- **Primary:**
  - g011lg's paired score against DraftZero, with its 95% CI.
  - D = `lands` − `nolands`, paired by deal.
- **Predicted:**
  - `lands` 0.30 vs DraftZero. It is a raw net about 100 Elo below mheur, and DraftZero won 9–3 in 018.
  - `nolands` 0.10; D = +0.20.
- **Rule:**
  - D's lower bound > 0: every published external panel run without the flag understates our nets. The flag
    becomes the evaluator's default, with a version note.
  - The `lands` score is the new external reference for g011. It is reported, not decided on.
- **Deployment mode:** raw greedy net, no search (the external agent).

## 2. Setup & Reproducibility
```bash
draft-zero/.venv/bin/python tools/draftzero-eval/evaluate.py run runs/gym/baseline-3h/gens/g011/model.dzgw \
  --experiment 2026-12-05_039_draftzero-dirac-lands --out runs/draftzero-gnn/eval-039/<arm>-s<seed> \
  --pairs <n> --seed <seed> --sims 8 --mode greedy [--dirac-lands]
```
- **Hidden-information check:** PASS by protocol, as in 018: closed lists, a public card-name domain, and no
  privileged extensions.
- **Deviation:**
  - Two schedule seeds (39001, 39002) × 30 pairs per arm, not three processes: CPU was shared with 040 and 041.
  - `--skip-invalid` added: a smoke run hit a DraftZero Java NullPointerException forfeit that would have aborted
    the run (evaluate.py change, exp 039).

## 3. Compute Budget & Throughput
- **Wall:** four arms side by side at nice 10, 10:43–12:16 UTC, so 1.56 wall-h. Load was about 20 on 10 cores,
  shared with 040 and 041.
- **CPU:** 8.1 CPU-h (2.14 + 2.11 + 1.94 + 1.93).
- **Volume:**
  - 240 games, 231 natural.
  - 99,000 DraftZero inferences.
  - 83,000 decisions.
- **Per game:** about 35 s per game per process.
  - The lands games run longer: about 25.5k decisions per 60 games, against about 16k without lands.
  - Without land drops, g011 loses fast.

## 4. Game-Play Evaluation Results
**g011 greedy (raw net, no search) vs DraftZero FDN GNN, 8 PIMC sims, XMage panel.**
- Scores are paired by deal over the 53 pairs complete in both arms (seeds 39001 + 39002).
- Breakdown is [sweep / split / loss] pairs.

| Arm | Score ± 95% CI | Pairs [1 / ½ / 0] |
|---|---|---|
| `lands` (`--dirac-lands`) | **0.538 ± 0.074** | 10 / 37 / 6 |
| `nolands` (pre-030 behaviour, 018's setting) | **0.000 ± 0.000** | 0 / 0 / 53 |
| **D = lands − nolands** | **+0.538 ± 0.074** | |

- **Per seed** (lands, the evaluator's own complete-pair score): 39001 0.500 (26 pairs), 39002 0.574 (27 pairs).
  nolands: 0.000 in both.
- **Invalid games:**
  - 9 of 240, all DraftZero `forfeit:agent_error` (the Java `useAction` NPE): 7 in `lands`, 2 in `nolands`.
  - Every forfeit was a game DraftZero lost by crashing, and their pairs are dropped.
  - Counting them as g011 wins would raise `lands`, so the reported number is conservative.

## 5. Diagnostics & Mechanism Findings
- **Without the flag, g011 did not win one game in 106.**
  - The policy is asked to score the fallback's land drop against passing. Gym nets never trained on that choice:
    dirac plays lands unasked.
  - So it mostly passes and falls behind on mana every game. 030 found the same on managym (0.43 → 0.90 vs uniform).
- **Every pre-030 external number for gym nets was wrong.**
  - That includes 018's "DraftZero sweeps sp1 4–0" and g011's 1–0–3.
  - It measured the adapter, not the net.
- **With lands played as in training, g011 is level with or slightly ahead of DraftZero's GNN at 8 sims.**
  - It does this as a raw greedy net, without search.
  - DraftZero was trained on gorge for 9 h (its E1 lineage scored 0.634 vs `nonet` under search; g011 0.593).
- **DraftZero's own crash rate** with this agent is 3.8% of games (9/240). It is concentrated in longer games, so
  more of them come with lands.

## 6. Verdict & Follow-Up
- **Verdict: `keep`**, an evaluator change.
  - The rule fired: D's lower bound +0.464 > 0.
  - `--dirac-lands` is now the default in `tools/draftzero-eval/evaluate.py` (`BooleanOptionalAction`;
    `--no-dirac-lands` reproduces pre-039 panels). Version note added to `tools/draftzero-eval/README.md`.
- **Prediction:** lands 0.30, nolands 0.10, D +0.20. Observed 0.538 / 0.000 / +0.538.
  - Pessimistic for once: the bug was worse and the net better than assumed.
- **New external reference for g011:** 0.538 ± 0.074 vs DraftZero GNN at 8 sims, raw greedy. Reported, not decided
  on.
- **Follow-ups:**
  - Rate the 042 (g012+) incumbent on this panel at the end of its run, the end-of-run external evaluation in AGENTS.md.
  - 018's round-robin conclusions are superseded; its INDEX row already cites the adapter bug.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-05 10:43 UTC: arm nolands-s39001 started (pid 58586): nice -n 10 draft-zero/.venv/bin/python tools/draftzero-eval/evaluate.py run runs/gym/baseline-3h/gens/g011/model.dzgw --experiment 2026-12-05_039_draftzero-dirac-lands --out runs/draftzero-gnn/eval-039/nolands-s39001 --pairs 30 --seed 39001 --sims 8 --mode greedy --skip-invalid
- 2026-12-05 10:43 UTC: arm lands-s39002 started (pid 58585): nice -n 10 draft-zero/.venv/bin/python tools/draftzero-eval/evaluate.py run runs/gym/baseline-3h/gens/g011/model.dzgw --experiment 2026-12-05_039_draftzero-dirac-lands --out runs/draftzero-gnn/eval-039/lands-s39002 --pairs 30 --seed 39002 --sims 8 --mode greedy --skip-invalid --dirac-lands
- 2026-12-05 10:43 UTC: arm nolands-s39002 started (pid 58587): nice -n 10 draft-zero/.venv/bin/python tools/draftzero-eval/evaluate.py run runs/gym/baseline-3h/gens/g011/model.dzgw --experiment 2026-12-05_039_draftzero-dirac-lands --out runs/draftzero-gnn/eval-039/nolands-s39002 --pairs 30 --seed 39002 --sims 8 --mode greedy --skip-invalid
- 2026-12-05 12:08 UTC: arm nolands-s39002 exited 0 after 1.42 wall-h
- 2026-12-05 12:09 UTC: arm nolands-s39001 exited 0 after 1.43 wall-h
- 2026-12-05 12:15 UTC: arm lands-s39002 exited 0 after 1.53 wall-h
- 2026-12-05 12:16 UTC: arm lands-s39001 exited 0 after 1.56 wall-h
- 2026-12-05 12:16 UTC: last arm exited: INDEX status set to needs-writeup
