---
id: 2026-12-04_022_belief-seen-card-prior
date: 2026-12-04
agent: Claude (pre-registered; runner unassigned)
lane: gym-az
status: aborted
branch_or_commit: "gorge-up (local only, never push): new opt in dirac/search/belief.go + per-seat belief flag in dirac/cmd/dplay. No gym/gate* or gym/pools changes."
seed: 10000 (dev split)
budget_wall_h: 1.5 (cap)
budget_cpu_h: 3.0 (cap)
games: -
records: 0
artifacts: runs/belief/seen-prior-g011
---

# Opponent-deck belief conditioned on seen cards, not colour alone

## 1. Pre-Stated Hypothesis & Expected Delta
- **Source:** Rubin, *Unsound Search with Policy and Value Networks in Legends of Code and Magic*
  (arXiv 2609.06816). PIMC with learned networks: opponent-deck prior uniform 50.5%, runner-up-deck prior 56.6%, exact
  list 59.6% (W=64, no CIs). Worlds saturate at about 32.
- **Current behaviour:** `dirac/search/belief.go` draws a list uniformly among the closed-list decks whose colour
  identity covers the opponent's seen colours. Memory note `hidden-info-policy` (2026-12-03): such a list holds about
  27% of the opponent's already-seen cards. Picking corpus decks by seen-card overlap gets 70-76%.
- **Hypothesis:** Weighting belief lists by how well they explain the opponent's seen cards improves search play with
  a frozen network.
- **Arm (eval-time only, no training):** a seen-card-weighted belief. Among colour-compatible lists, weight each list
  by `eps^(seen non-basic copies the list cannot supply)` with `eps = 0.05`. Fall back to colour-only when every
  weight underflows.
- **Expected delta:** **+0.02 to +0.04** head-to-head (real >= +0.02: about 45%).
- **Single variable changed:** the belief sampler of one seat. Both seats use the same net (g011), sims, cpuct,
  RootLCB, mulligans and corpus (28,366 train-split decks).

## 2. Setup & Reproducibility
- **Prerequisites (local code, gorge-up worktree):**
  1. A `search.Belief` option for seen-card weighting, with unit tests: it never reads hidden zones, and it matches
     colour-only exactly when nothing is seen.
  2. Per-seat belief mode in `dplay`. Today seat settings are shared.
- **Eval:** g011 with the seen-card belief vs g011 with colour-only belief. Seat-swapped pairs on the dev split, seed
  10000, gate settings (100 sims, cpuct 0.5, RootLCB, belief 28366, 2 mulligans). Score with `gym/gate_v2.py`'s
  pentanomial SPRT (`min_gain 0.02`, alpha = beta = 0.05, at most 600 pairs). If the weighted sampler costs more than
  5% extra time per decision, rerun at equal time.
- **Hidden-information check:** the belief reads only public facts (cards the opponent revealed, cast or put in public
  zones). Eval opponents come from the dev split, disjoint from the train-split belief corpus, so the true list is
  never a candidate. `--check-hidden` must pass.
- **Not tested here:** using this belief in self-play. In training the true deck is in the train-split corpus, so a
  sharper belief could find it. Training use needs a leave-own-deck-out corpus first.

## 3. Compute Budget & Throughput
About 2.87 CPU-s per game at 100 sims, so 600 pairs (1,200 games) is about 1 CPU-h. Hard cap: 3 CPU-h. Coordinate with
`track-a-search-free` (`exclusive-8w`) before launch.

## 4. Game-Play Evaluation Results
| Checkpoint | Opponent | Mode / Equal-Time | Split & Seed | Pairs | Paired Score (± 95% CI) | Breakdown |
|---|---|---|---|---:|---|---|
| g011 + seen-card belief | g011 + colour belief | search, SPRT | dev 10000 | <=600 | pending | |

## 5. Diagnostics & Mechanism Findings
- Seen-card coverage of the drawn lists (expect about 27% to about 70%).
- Fallback rate. The share of decisions with no qualifying list.
- Time per decision for each seat.

## 6. Verdict & Follow-Up
- **Keep** on SPRT ACCEPT. **Discard** on REJECT. Otherwise inconclusive.
- **If kept:** re-gate g011 against the fixed field with the new belief on both sides, then pre-register its use in
  self-play with a leave-own-deck-out corpus. The DraftZero-side analogue (`searchprobe.Belief`) touches DraftZero's
  rigid interfaces: keep it on a local branch.

**Aborted 2026-12-05 before launch (user's call; no compute spent, no games played).** The user judged the g011
parent objectively weak, with the lane stuck in a high local minimum (042: g023 vs g011 0.5065 ± 0.0141 over 1,000
pairs, dev curve flat g014–g024). Incremental rungs layered on g011 are not worth running. Re-register under a new ID
if this idea is revived on a different parent.
