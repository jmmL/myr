# Architecture plan: from g011 to a player that values, believes, anticipates, searches and plans

- **Date:** 2026-12-05.
- **Author:** Claude.
- **Status:** plan, approved in outline by the user.
- **Rungs pre-registered in `INDEX.tsv`:** 042 (R0) and 043 (R2). 022 (R1) and 023 (R5b) were already planned.

## 1. What a strong player does, and where each part lives

The user's brief lists six capabilities:
- estimate its position;
- choose the best legal action;
- hold a belief about the opponent's hidden cards;
- anticipate the opponent's reply;
- think through its choices (search);
- understand the game strategically as well as tactically.

They fit one design: a shared trunk with several heads, and a search loop that consumes them.

```
redacted view (own hand, public zones, history)        ← never the opponent's hand, library order or list
      │
  trunk (today: netsimd MLP, d=64, 1 layer; candidate scoring over legal actions)
      ├── value head        V(s)                        exists
      ├── policy head       π(a|s) over legal actions   exists
      ├── belief head       P(opponent hand, deck)      new: privileged target, loss only
      ├── strategy heads    turns left, terminal life   new: outcome targets (Tier 2 #5)
      └── oracle heads      true-state V and Q           planned 023: privileged, loss only
search (dirac PIMC/MCTS):
      worlds ← belief sampler (today: colour-only, ~27% of seen cards covered)
      own nodes ← π prior + V leaf; opponent nodes ← the same net from the opponent's seat
```

- **Position estimate and best action:** the value and policy heads already exist.
- **Thinking it through:** dirac's search already does this, and it is the deployment mode.
- **Anticipating the opponent:** in self-play the opponent *is* the same net, and dirac already searches the
  opponent's nodes with it on a guessed world. A separate opponent-model head only adds something when the
  opponent differs from us: humans, heuristics, other bots. So it comes late (R7).
- **Biggest gaps:**
  1. **Belief.** Search samples the opponent's list by colour alone. That list holds about 27% of the cards the
     opponent has already shown. Corpus decks weighted by seen-card overlap reach 70–76% (memory
     `hidden-info-policy`). Every searched world is built on that belief.
  2. **Strategy.** The value head sees one-step targets only. Nothing asks the trunk to model game length, races or
     archetypes.
  3. **Capacity.** The trunk is tiny (d = 64, one layer). Whether it limits play is untested in this lane; managym's
     version of that test is 040/041.

## 2. Why dirac/gym hosts this

- **It is the only lineage that improved steadily.** g000 → g011 rose monotonically against its own anchor and
  against `nonet` (0.55 → 0.63), and **it was still rising when the 3 h budget stopped it** (002 §4.2).
- **It deploys search, and has gates built for search.** Equal-time SPRT, a fixed field, confirm and sealed splits,
  and a 40-position tactical puzzle suite.
- **The managym lane stays as a source of anchors**: the ladder's `mheur`, and the fast engine for checks. It
  carries no training rungs until 041 says whether it has headroom.

## 3. Protocol for the rungs

1. **Fork from the incumbent, don't restart from scratch.**
   - Each rung warm-starts from the current incumbent (R0's best generation).
   - It trains N generations with its single change, against a **matched continuation**: the incumbent trained the
     same N generations with the same self-play seeds and no change.
   - Shared starting weights and seeds remove most run-to-run variance. A 1–1.5 h fork then tests what used to
     need a 3 h from-scratch run, which compared early-curve generations (004–006 compared at g003–g006).
2. **Decide in deployment mode:** `gym/gate_v2.sh sprt <arm> <matched> --split dev --equal-time --min-gain 0.02`.
   Then a field check and a confirm split for any keep (AUTORESEARCH_PROGRAM.md).
3. **Probes give the mechanism, and never decide:**
   - **Tactics:** the frozen 40-position puzzle suite (g011 and `nonet` both pass 0.8).
   - **Belief:** opponent-hand log-loss on held-out records, against a corpus-frequency baseline.
   - **Strategy:** turns-left MAE and terminal-life calibration.

   A rung whose probe moves but whose score does not learned a skill that doesn't pay yet. That is reported, not
   kept.
4. **Hidden information:** privileged data (the opponent's hand, the true state) may appear only as loss targets.
   - The exported `.dzgw` drops those heads, with a parity check.
   - `--check-hidden` passes.
   - The training belief corpus leaves out the opponent's own deck before any sharper sampler is used in self-play.

## 4. The rungs

| Rung | Exp | Capability | Change (single variable) | Cost | Predicted (equal-time SPRT vs parent) |
|---|---|---|---|---|---|
| R0 | 042 | baseline | **g012+: continue baseline-3h from g011**, same recipe, up to 6 h, stop early on plateau | about 46 CPU-h | g017 vs g011 0.55; best gen vs g011 0.57 |
| R1 | 022 (aborted) | belief (search) | Seen-card-weighted opponent-list sampler, at eval time only, frozen net | gorge-up `search.Belief` option + per-seat dplay flag; about 1 CPU-h eval | +0.02 to +0.04 |
| R2 | 043 | belief (representation) | Training-only belief head: the opponent's hand (multi-hot over the FDN card pool) and remaining-deck composition. Privileged target, loss weight 0.25 | dplay recorder writes the opponent's hand into a separate shard column; a head in train.py | +0.00 to +0.02; probe: hand log-loss below the corpus baseline |
| R3 | — | belief (search) | Belief head drives the sampler: weight corpus lists by the head's likelihood, leave-own-deck-out in training | netsimd support for the head; Go sampler | +0.03 to +0.06 if R1 and R2 both show signal |
| R4 | — | capacity | Trunk d = 128 / 2 layers, at equal wall time (the slower net plays fewer games) | netsimd width check | unknown; decides whether R5+ are worth stacking on d = 64 |
| R5a | — | strategy | Terminal auxiliary heads: turns remaining and terminal life (Tier 2 #5) | train.py only | +0.00 to +0.02 |
| R5b | 023 (aborted) | strategy / value | Oracle value and Q heads from a 32-sim true-state search | dplay recorder hook | +0.01 to +0.02 |
| R6 | — | search | Search-aware policy target (Gumbel-style improved policy at the same sims). Replaces CQ only if CQ's entropy collapse (006) repeats | train.py target | +0.01 to +0.03 |
| R7 | — | anticipation | Opponent-model head trained on non-self opponents (mheur, sbt, past generations), used at opponent nodes vs non-self opponents | league data; netsimd | measured vs fixed opponents only |
| R8 | — | strategy (memory) | Action-history tokens or a per-game recurrent state | dirac feature change | later |

**R2 (043): closed 2026-12-06 without running.** Superseded by the organic bot's guesser (056,
[ORGANIC_ROADMAP_2026-12-06.md](ORGANIC_ROADMAP_2026-12-06.md)). Carried over: training-only targets, the
hidden-information export check, leaving the opponent's own deck out of any list, and a probe of what the model already
knows. Dropped: the remaining-deck target and R3's re-weighting of corpus lists. Per the user, the guesser predicts deck
type and likely answers, not decklists.

**R1 and R5b (022, 023): aborted 2026-12-05 before launch** at the user's call: g011 is judged objectively weak, a
high local minimum, so rungs layered on it are not worth running.

**R0 result (042, 16:00 UTC):** `discard`.
- g023 vs g011 scored 0.5065 ± 0.0141 over 1,000 pairs.
- The dev curve is flat from g014 to g024.
- g011's recipe has hit a ceiling. g011 stays the incumbent and the parent of every rung. g012–g024 serve as the
  matched-continuation controls.

**R4 fast form (044, 17:26 UTC): capacity pays at fixed sims, loses at equal time on this machine.**
- L (d 256 × 3 layers, 2.4 M) distilled offline from g011-strength data beat S (g011's size) 0.5525 ± 0.033 at 100
  sims each (SPRT ACCEPT). That is about the gain of 4× search (045: g011 at 400 v 100 sims, 0.548 ± 0.021).
- L costs 16.7× S per decision on the CPU path. At equal time it gets 10 sims and loses, 0.4575 ± 0.032 (REJECT).
- XL (6.4 M) did not beat S (0.4925): data-limited on 311k records.
- Replication (046): on 400 fresh deals L v S 0.516 ± 0.023; pooled 600, 0.528 ± 0.019. Best estimate +0.02 to
  +0.03, about half of 4× search's gain at about 4× its CPU cost. Search budget (400-sim self-play) goes ahead of R4.
- So the next R4 step is engineering: make L cheap to search with (batched leaf evaluation on an accelerator, or a
  faster CPU kernel), then run R4 as a self-play loop with L.

**Order and why:**
- **R0 first.** It gives every other rung its parent and answers "budget-truncated or ceiling?" for this lane.
- **R1 next.** It is cheap, needs no training, and has the largest expected effect.
- **R2 and R4** decide whether learning more representation pays at all.
  - *Update 12:20 UTC (041):* the managym w64l2 net sat at a ceiling that neither 60 more self-play updates nor a
    switch to mheur as opponent moved (0.230 vs 0.225, D +0.005 ± 0.070).
  - So R4 (trunk capacity) runs right after R1, before R2.
- **R3** only if R1 and R2 both show signal.
- **R5–R8** stack on the best trunk.

## 5. Stop rules

- **R0:**
  - At about 3 h (≈ g017): SPRT g017 vs g011 on the dev split at equal time. On REJECT, or a score below 0.52,
    stop: the recipe has plateaued and the rungs fork from g011.
  - Otherwise continue to 6 h, then pick the best generation with a dev curve every 3 generations (200 pairs vs
    g011).
- **Every rung:** 1.5 wall-h including evals (AGENTS.md §2). R0 is the user's approved long-run exception.
- **After three consecutive REJECTs** on representation rungs (R2, R4, R5): stop stacking heads and revisit the
  encoder instead (R8 or a card-entity trunk).
