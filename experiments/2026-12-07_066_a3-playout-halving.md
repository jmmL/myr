---
id: 2026-12-07_066_a3-playout-halving
date: 2026-12-07
agent: Claude
lane: search-az
status: discard
branch_or_commit: "gorge-organic organic-local @ fbceb6d050 (halving); organic/playout_eval.py --halving"
seed: 2037
budget_wall_h: 8
budget_cpu_h: 70
games: 400
records: 0
artifacts: organic/runs/066-playout-halving/
---

# a3-playout-halving

Registered 2026-12-07 from a review of ideas in `dirac/search` and `gym/` that could carry over to the a line;
amended the same evening so that only the ideas carry over, not the code. Not launched: needs a free CPU slot and
its own lock.

**Stack rule (user, 2026-12-07):** a-line work reuses *ideas* from `dirac/search` and `gym/`, never their code: no dirac/search tree, options or bridge, no gym/ trainer, targets or gate code. Build on the a-line's own code (`organic/`, `gorge-organic/organic/`, 060's play-out search). Old-stack bots stay usable as *opponents* (g011 at 1 s). Open point: play-out search still borrows dirac/search's world dealer (`DealWorld`, closed list) to deal hidden cards.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** AMENDED before launch (user, 2026-12-07: no old-stack code). Tree reuse has no counterpart in play-out search, so this now tests the idea behind dirac/search's RootSH: sequential halving. Instead of equal play-outs per candidate, spend play-outs in rounds and drop the worse half of candidates each round (Gumbel-AlphaZero style), same total play-outs per decision.
- **Why it might work:** Most candidates are clearly bad; equal allocation wastes play-outs on them that the top few need.
- **Expected delta:** 0.53
- **Deployment mode:** a3 with the a-line's own search at ~1 s per move decides any keep (AGENTS.md §2.5).
- **Primary metric:** a3 + play-out search with halving vs equal allocation, same total play-outs per decision, 200 held-out pairs, seed 2034
- **Secondary (diagnostic):** play-outs on the chosen move; share of decisions where the choice changes; ms per decision
- **Decision rule:** CI lower bound > 0.50 → default; else close.
- **Organic rule:** no hand-written move rules enter the bot (memory `organic-learning`).

## Amendment before launch (2026-12-08, Claude; queued by the user)
- **Queued:** the user asked on 2026-12-08 for 066 to start automatically once 074 (and 075, if it runs) frees the
  machine: `organic/queue_066.sh`. It waits until both are written up and no lock is active.
- **Built:** `playout.go` sequential halving (gorge-organic `fbceb6d050`, `Config.PlayoutHalving` /
  `OppPlayoutHalving`).
  - Same total play-outs per decision (K × C), spent in ceil(log2 C) rounds. Each round gives every surviving
    candidate equal new play-outs on its next worlds, so survivors keep common deals, then keeps the better half by
    the choice score log p + Q/τ. The final pick is among the last survivors.
  - Decisions with fewer than 3 candidates are unchanged. 58% of searched decisions have only 2 options (074
    timing), so halving can only matter on the rest.
  - Equal allocation is unchanged (`TestPlayout`'s repeat check passes).
  - `TestPlayoutHalving`: 19.2 vs 18.9 play-outs per decision, never over budget; 7.7 vs 6.0 play-outs on the move
    played; same picks on 1 and 3 workers; hidden-information leaf check passes; `-race` passes.
- **Setup (replaces the TBD above):**
  - a3 + play-out search at the crowned settings (144 per candidate, 128 rows, τ 0.02, turns 2, depth 40, cap 16)
    with halving as model 0, against the same bot with equal allocation as model 1;
  - fresh held-out deals: seed 2037, 200 pairs;
  - two processes (pairs 0–99 and 100–199), each 5 Go threads.
- **Budget raised** from 1.5 h / 3 CPU-h, which was far too low for crowned-settings games on both seats. 070 played
  50 pairs in 4.3 h (at 340 vs 144) on a shared machine. The run now has an 8 h time cap, and whatever pairs are
  done count.
- **Decision rule (unchanged):** the CI's lower bound above 0.50 makes halving the default; otherwise close.
- **Equal time:** same play-outs per decision, so the same time per move up to rounding. ms per decision is
  reported for both seats together.
- **Exact command:** see `organic/queue_066.sh`.

## 2. Setup & Reproducibility
- **Code:** gorge-organic `organic-local` @ fbceb6d050 (`playout.go` halving: survivors keep their world sequence,
  so the comparison between candidates stays on common deals; equal allocation unchanged when off, tested in
  `TestPlayoutHalving`). Library `organic/liborganic-066.dylib`.
- **Command:** `organic/queue_066.sh` (two processes, GOMAXPROCS 5, nice 5):
  `organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs playout --opp-playout 144 --halving
  --ckpt organic/runs/074-a4/A/final.pt --go organic/runs/074-a4/A/final.orgw --go-threads 1 --threads 1 --pairs 200
  --chunk 25 --seed 2037 --hours 8`, pairs 0–99 and 100–199. Model 0 = a4 + search with halving; model 1 = a4 +
  search with equal allocation (the crowned bot). Same model, same total play-outs per decision.
- **Hidden information:** unchanged from 060's play-out search (closed list; each seat from its own view).
- **Started 2026-12-09 21:37 UTC**, 13 h late: three leftover wait loops of Claude's own from 070 matched the queue's
  "is anything running?" check (their command lines contain "playout_eval.py"). They were killed at 19:00.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 5.47 | 21:37–03:05 UTC, two processes |
| CPU time (h) | 46.1 | |
| Games | 400 | All ended naturally; no truncations or fallbacks |
| Searched decisions | 58,551 | Both seats; 14,525 of them used halving (model 0's decisions with enough candidates) |
| Imagined games | 26.5 M | |

## 4. Game-Play Evaluation Results
| Bot (model 0) | Opponent (model 1) | Mode | Split & seed | Pairs | Paired score (± 95% CI) | `[sweep, split, loss]` |
|---|---|---|---|---:|---|---|
| a4 + play-out search, **halving** | a4 + play-out search, equal allocation (crowned) | search, same total play-outs | eval, 2037 | 200 | **0.495 ± 0.017** | [5, 188, 7] |

Per 25-pair chunk: 0.54, 0.48, 0.50, 0.48, 0.48, 0.48, 0.50, 0.50.

## 5. Diagnostics & Mechanism Findings *(diagnostic only)*
- **188 of 200 pairs split.** The two bots almost always reach the same result, so halving rarely changes a
  decision that matters.
- **Why, most likely:** a4 + search compares only ~3 candidates per decision (075: 3.1). With 3–4 candidates,
  halving has 2 rounds and can only move play-outs between a few moves. 070 also found that ~3x more play-outs per
  move gave nothing (0.51). At 144 per candidate the search's choice is already settled: extra play-outs on the
  leading move do not change it.
- **Quiet-machine timing** (run first by the same queue, for 074): 0.32 s per searched decision quiet vs 2.09 s
  under 074's load. See 074's Log.

## 6. Verdict & Follow-Up
- **Verdict: `discard`.** By the pre-stated rule (CI lower bound above 0.50 to make it the default), 0.495 ± 0.017
  fails. The crowned bot keeps equal allocation.
- **Prediction:** 0.53; observed 0.495.
- **What it adds:** with 070, a third sign that the search's choice is saturated at the crowned settings. How the
  play-outs are spent, and how many there are, no longer matters. Gains have to come from the model (075: better
  model +0.06) or from what the imagined games contain (who plays them, how far they look), not from the budget.

## Amendment before launch (2026-12-09 08:15 UTC, Claude)
- **Model changed from a3 to a4**, the new crowned model (075 keep: 0.560 ± 0.032 vs a3 + search). Both seats now
  run a4 + play-out search at the crowned settings: halving (model 0) against equal allocation (model 1).
  `--ckpt organic/runs/074-a4/A/final.pt --go organic/runs/074-a4/A/final.orgw`.
- **Unchanged:** seed 2037, 200 pairs, the decision rule, and the budget (8 h / 70 CPU-h). A keep makes halving part
  of the crowned bot.
- The queue (`organic/queue_066.sh`) was stopped and restarted with this change; it still waits for a free machine.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-09 21:37 UTC: arm p100 started (pid 23846): draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs playout --opp-playout 144 --halving --ckpt organic/runs/074-a4/A/final.pt --go organic/runs/074-a4/A/final.orgw --go-threads 1 --threads 1 --pairs 200 --chunk 25 --seed 2037 --hours 8 --out organic/runs/066-playout-halving --start-pair 100 --end-pair 200 --tag sh_vs_eq_p100
- 2026-12-09 21:37 UTC: arm p000 started (pid 23845): draft-zero/.venv/bin/python organic/playout_eval.py --playout 144 --rows 128 --tau 0.02 --vs playout --opp-playout 144 --halving --ckpt organic/runs/074-a4/A/final.pt --go organic/runs/074-a4/A/final.orgw --go-threads 1 --threads 1 --pairs 200 --chunk 25 --seed 2037 --hours 8 --out organic/runs/066-playout-halving --start-pair 0 --end-pair 100 --tag sh_vs_eq_p000
- 2026-12-10 03:00 UTC: arm p100 exited 0 after 5.38 wall-h
- 2026-12-10 03:05 UTC: arm p000 exited 0 after 5.47 wall-h
- 2026-12-10 03:05 UTC: last arm exited: INDEX status set to needs-writeup
