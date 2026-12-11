---
id: 2026-12-06_052_organic-effect-fingerprint
date: 2026-12-06
agent: Claude
lane: policy-pg
status: aborted
branch_or_commit: "planned: gorge-organic organic-local (fingerprint generator) + organic/*.py (--fingerprint flag)"
seed: 1
budget_wall_h: 8
budget_cpu_h: 60
games: 0
records: 0
artifacts: organic/runs/052-fp-*
---

# Organic bot: describe each card by what it does in the engine ("effect fingerprint")

## 1. Pre-Stated Hypothesis & Expected Delta
- **Idea (user-approved, 2026-12-06):** besides each card's rules program, give the model a measured description of
  each card: put the card into a fixed set of neutral test positions in dirac, play it, and record what changed.
  This describes a card by its actual effect in the engine. It includes nothing human-judged (no ratings, no oracle
  text, no labels such as "removal").
- **Why:** the program encoding is lossy. Steps are flattened, filters are reduced to types plus controller, and
  conditions are partly lost. The per-card learned vector doesn't help on unseen cards. A fingerprint captures
  the effect, however the program is written.
- **Hypothesis:**
  - on the training decks, little or no gain (the per-card vector already learns these cards);
  - on decks the model has never seen (held-out decks), the fingerprint arm plays better.
- **Expected delta (INDEX `predicted`):** fingerprint vs control, head-to-head on held-out decks, 0.54 (0.50–0.60).
  On the training decks, 0.50 ± 0.02.
- **Deployment mode:** raw sampled policy (as 050), plus a greedy score beside it.
- **Single variable:** the fingerprint input (on/off). Everything else is the same as 050/051.

## 2. Design

### 2.1 Making the fingerprints (Go, once per card pool; no training cost)
- **New:** `gorge-organic/organic/fingerprint.go` and `cmd/fingerprint`. Output:
  `organic/data/fp_<pool>.npy` (cards × features) plus a JSON listing each feature.
- **Building positions:** dirac's tests already have a position builder (`scen` in `dirac/*_test.go`: put cards in
  zones, set life and mana). Move a minimal version into a non-test file (`dirac/probe.go`) so the generator can use
  it. That's a test-helper export only, with no change to game rules.
- **Probe positions** (about 12). They're generic and the same for every card:
  1. Both battlefields empty, 20 life each, 3 cards in each hand.
  2. Opponent has one creature, at 1/1, then 3/3, then 6/6 (three positions).
  3. Opponent has three 2/2s.
  4. I have two 2/2s; the opponent has nothing.
  5. Both sides have a 2/2 and a 4/4.
  6. Both graveyards hold 3 creature cards and 2 non-creature cards.
  7. Opponent has an artifact and an enchantment.
  8. Low life: me 5, opponent 5.
  9. A spell on the stack (opponent's 2/2 creature spell), for counterspells and instants.
  10. My turn, combat: my 3/3 attacks into the opponent's 2/2 blocker, for combat tricks.

  The generator gives the caster enough untapped lands of the card's colours for its cost, plus kicker if it has one.
- **Playing the card in each position:**
  - **Spell or permanent from hand:** cast it.
  - **Permanent already on the battlefield:** also measure its static effect (compare the board with and without
    it) and each activated ability (activate it with enough mana).
  - **Triggers:**
    - "enters" triggers fire when it's cast;
    - for upkeep, attack and end-step triggers, step the engine through one full turn cycle. Nobody attacks or blocks
      unless the card itself forces it.
- **Choices during resolution** (targets, modes, "choose one"): no heuristic picks. Run every legal choice sequence
  (capped at 64, otherwise a fixed-seed random sample of 64) and record the result of each.
- **Measured change** (about 30 public quantities, each as after-minus-before, for me and for the opponent):
  - life;
  - cards in hand, library, graveyard and exile;
  - creatures, total power and total toughness;
  - other permanents by type, and tokens;
  - tapped permanents, counters, and the keyword count on creatures;
  - mana available next turn;
  - whether the stack item was countered, and whether the game ended.
- **Combining the choice outcomes:** per position and quantity, store the mean, minimum and maximum over the choice
  outcomes. This keeps "can hit the biggest creature" without deciding which choice is best (that would be a
  judgement). Also store whether it was castable and how many legal choices there were.
- **Size:** about 12 positions × 30 quantities × 3 = 1,080 numbers per card, scaled with a signed log. The ~300-card
  FDN pool should take seconds to generate.
- **Sanity checks before training (diagnostic):**
  - cards with identical programs get identical fingerprints;
  - each card's nearest neighbours look sensible (Shock-like burn near other burn, and so on);
  - every pool card produces a fingerprint, with failures listed.
- **Hidden information:** none involved. Fingerprints are computed from the card alone and are the same table both
  players already see through the programs. A card's fingerprint is used only when its program would be (visible
  cards), so the existing `checkHidden` test still covers it.

### 2.2 In the gym (Python, `organic/`)
- **`env.py`:** load `fp_<pool>.npy` next to `cards()`. Pool CardIDs are stable, so it's a plain lookup table.
- **`model.py`:** the card encoder adds `fp_proj = MLP(1080 → 64 → d)` and sums it into the card vector alongside
  the program encoding and the per-card vector. With the flag off, nothing changes (control).
  - Option, for a third arm if CPU allows: drop the per-card vector, so generalisation has to come from programs
    plus fingerprints.
- **`train.py`, `evalckpt.py`, `h2h.py`:** add a `--fingerprint` flag, stored in the checkpoint config so evaluation
  rebuilds the right model.
- **Cost:** a 1,080-input projection per card, computed once per update (cards are encoded per batch from the table,
  not per token), so the effect on speed should be negligible.

### 2.3 Training and evaluation
- **Decks:**
  - Train on 050's 8 decks.
  - Pick 8 held-out sample decks with the least card overlap with those 8 (report the overlap: the share of
    held-out-deck cards never seen in training).
- **Arms (side by side, half the game threads each):**
  - **A control:** programs and per-card vector, as 050.
  - **B fingerprint:** A plus the fingerprint.
  - **(C, optional):** B without the per-card vector.

  Each starts from scratch, with equal games per update.
- **Stops:** window plateau rule (as 051), about 3.5 h each side by side, within 8 h wall and 60 CPU-h total.
- **Primary metric:** paired head-to-head B vs A on **held-out decks**, 300 pairs on the window of the last 3–5
  checkpoints.
- **Secondary:**
  - B vs A on training decks;
  - each arm vs hbot on held-out decks;
  - behaviour checks (removal aim, curve, holding a removal creature).
- **Pre-launch smoke:** 2 updates per arm. Print rows per update (must match), the fingerprint table shape, and
  the learning signal (value-target mean, |advantage|).

### 2.4 Probe of what each model learned about cards (evaluation only, user-approved 2026-12-06)
- **Labels:** Scryfall community "function" tags for the FDN pool (e.g. removal, burn, counterspell, card draw, ramp,
  lifegain, sweeper, token maker, bounce, pump). These are human labels, so they are **never used in training**:
  not as an input and not as a side target. They're used only to grade, like the behaviour checks.
- **Before use:** check Scryfall's terms for the tag data. Fetch it once with a generic client name, politely
  rate-limited, and store it as `organic/data/scryfall_tags_fdn.json` with its date and source. Report each tag's
  coverage (how many pool cards carry it), and use only tags on at least 8 pool cards.
- **Method:** after training, freeze each arm's final model and take its internal description of every pool card
  (the card encoder's output vector). For each tag, fit a simple linear classifier (logistic regression) that
  predicts the tag from the vector, using 5-fold cross-validation grouped so no card is in both train and test.
  Score: average precision per tag, then the mean over tags.
- **Baselines:**
  - a random untrained model of the same shape;
  - the raw printed facts only (cost, types, power/toughness, keywords);
  - the fingerprint table alone.

  The interesting number is how far each trained model beats these baselines.
- **Split by seen/unseen:** score cards from the training decks and cards seen only in the held-out decks
  separately. Prediction: B (fingerprint) beats A on unseen cards. On seen cards both are about the same.
- **Also:** use the tags' "removal" set as an independent check on the behaviour test's hand-built list, and
  report where they disagree (e.g. Ambush Wolf).
- **Status:** diagnostic. It never selects checkpoints or decides `keep`; game results do.

## 3. Preconditions
- 051 must finish first: it holds the `track-organic` lock on `organic/` and the CPU.
- A head-to-head evaluator on chosen decks (`h2h.py` exists; it needs a deck-list option).

## 4–6. Results, diagnostics, verdict
**Closed unrun (user, 2026-12-07 23:40 UTC).** Verdict: `aborted`. No code was written and no games were played;
0 wall-h, 0 CPU-h. It sat as an orphaned plan since 2026-12-06 while the work moved to a3 (055, 28k decks) and to
search (054, 057–062). The idea (card effect fingerprints as extra card description) is not ruled out; if it comes back
it needs a fresh registration against a3 as the parent, not 050/051.
