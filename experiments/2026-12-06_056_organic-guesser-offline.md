---
id: 2026-12-06_056_organic-guesser-offline
date: 2026-12-06
agent: Claude
lane: search-az
status: diagnostic
branch_or_commit: "planned: gorge-organic organic-local (training-only target export + optional history features) + organic/guesser.py + organic/randdecks.py"
seed: 1
budget_wall_h: 3
budget_cpu_h: 12
games: 32000
records: 546186
artifacts: organic/runs/056-guesser
---

# Organic bot: a learned guesser of the opponent's deck type and the answers they hold (offline; with the memory test)

Step 1 of [ORGANIC_ROADMAP_2026-12-06.md](ORGANIC_ROADMAP_2026-12-06.md). Queued after 055 and 054 step B (or
after 055 if 054 step B is delayed: this needs only a few CPU-hours). It replaces the never-run 043 (a belief output
for g011) and keeps that plan's useful parts (§2, "From 043").

## 0. What the guesser should guess (user, 2026-12-06)
- **Not the opponent's exact decklist.** That isn't useful in play, and the decklists may change later. The goal is to
  learn to play FDN, not these particular decks.
- **Early in the game: the kind of deck.** Mostly the colour pair, which in FDN points to one of its 10 two-colour
  archetypes.
- **Later: the cards they may be holding, given that deck type.** Above all the answers to what we have, for example
  a sweeper when we have gone wide, or removal when we hold a bomb.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** a guesser network trained on our own self-play positions:
  - names the opponent's main colours earlier and more accurately than a count of the colours already seen;
  - predicts which cards, and so which answers, are in their hand better than lookahead's current method on the same
    positions.

  The current method deals hidden cards from a list of 28,366 train-split decklists consistent with what has been
  seen ("the list"). The guesser should also keep most of its edge on decks built differently from the training
  corpus. A record of earlier turns helps the hand guess only a little.
- **Expected delta:**
  - Deck type, turns 1–3, held-out corpus decks: guesser accuracy on the main colours **+10 points** over the seen-colour
    count (range +3 to +20).
  - Answers in hand, held-out corpus decks: Brier score on "holds at least one removal spell" and "holds a sweeper"
    **15% lower** than the list (range 5–30%). Card-level hand cross-entropy 15% lower.
  - Differently built decks (§2): the guesser keeps at least half of its card-level edge over a colour-only frequency
    baseline. The list, built from the corpus, does worse there than on corpus decks.
  - Record of earlier turns vs current view only, card-level hand: **4% lower** cross-entropy (range 0–10%).
- **Decision rules (fixed now):**
  - Guesser at least 5% better than the list on answers in hand (Brier, held-out corpus decks), and it keeps at least
    half its edge on differently built decks → register step 2 (guesser-built worlds in lookahead).
  - Record of earlier turns less than 5% better than the current view → memory is dropped from the plan.
  - 5% or more → memory becomes a candidate for the playing model, tested later in games.
  - Probe of the playing model (§2) at least as good as the separate guesser on deck type → the main model already
    knows the archetype, and step 1b (a training output on the main model) is deprioritised.
- **Deployment mode:** none. This is a diagnostic. Nothing enters the playing bot or its training; step 2 measures the
  payoff in play.
- **Pre-launch smoke:** record 200 games and print:
  - positions saved per game;
  - mean opponent hand size at saved positions;
  - the share of opponent hand cards already revealed;
  - removal and sweeper base rates in hand;
  - bytes per position.

  Size the recording from those numbers before fixing the horizon.
- **Single variable per comparison:** guesser vs baselines (same positions); history vs no history (same recipe,
  positions and seed).

## 2. Setup & Reproducibility
- **Data generator:** the best organic model available at launch (055 final, or 054 step B if it wins), raw sampled
  policy, self-play. Save 1 in 4 decisions per seat.
  - **Training positions:** train-split corpus decks, about 30k games.
  - **Test A, held-out corpus decks:** eval-split decks, about 10k games. Never trained on, and not in the list.
  - **Test B, differently built decks:** about 5k games on decks from a simple generator (`organic/randdecks.py`):
    one of FDN's 10 colour pairs, 17 basic lands split by colour, and 23 spells drawn at random from dirac-supported
    FDN cards of those colours (plus colourless), with no corpus statistics. This tests "knows FDN" against "knows
    the corpus".
- **Saved per position:**
  - the deciding player's redacted view, exactly as the playing model sees it;
  - training targets only, in a separate array that the view encoder never reads:
    - the opponent's main colours (from their deck's cards' mana costs);
    - their real hand (card ids).
  - history variant only: a short record of earlier turns (below).
- **No decklist target.** The opponent's remaining library is not predicted (043 had it; dropped per §0).
- **Answer kinds, for scoring only.** Removal, sweeper, counterspell, combat trick, creature and land are read off
  dirac's compiled rules programs, the same way as 050's behaviour checks. The guesser is trained on card identities;
  answer-kind probabilities are sums over its card probabilities. No kind is hand-labelled into training.
- **Record of earlier turns (first cut, fixed at smoke):**
  - for each card in the opponent's hand: how many turns it has been held, and how it got there (opening hand, draw,
    returned from play);
  - for each of the opponent's last 3 turns: mana left untapped at the end of the turn, spells cast at instant speed,
    and whether they declined a block that was available.

  All public. Revealed hand cards are already in the view (`encode.go`, visible hand tokens).
- **Guesser network:** the organic model's reading layers (width 64, 2 attention layers), fresh weights. Two outputs:
  - main colours (a class over the colour combinations in the corpus);
  - the hand, as a distribution over pool cards scored as a multinomial with the hand size known.

  Trained on MPS with early stopping on held-out loss. This is a prediction task, so here loss is the measure, not a
  game result.
- **Probe of the playing model (from 043):** freeze the playing model and fit small linear readouts from its summary
  vector to the same two targets. Does the bot already know the deck type and the likely answers without being
  asked?
- **Baselines on the same positions:**
  - **seen-colour count:** colours of the opponent's lands and spells seen so far;
  - **colour-only frequency:** card frequencies in train-split decks of the guessed colours, scaled to the hand size;
  - **the list:** what dirac's closed-list sampler implies, from 256 worlds drawn per position. As 043 required, the
    list never contains the opponent's own deck (test decks are outside the train split).
- **Metrics, all by turn (1–3, 4–6, 7+):**
  - main-colour accuracy;
  - Brier score for "holds at least one removal / sweeper / counterspell / combat trick";
  - card-level hand cross-entropy;
  - top-5 recall.
- **Hidden-information check:**
  - existing: `TestRandomSelfPlay` checkHidden;
  - new: the target array never reaches the view arrays, and history features use only public events;
  - from 043: any guesser output exported later must be dropped from or kept apart from the playing model's inputs,
    with a check.
- **Command:** to be written at smoke; arms launched via `experiments/run_logged.sh 2026-12-06_056_organic-guesser-offline <arm> -- ...`.

## 2b. Build and smoke (2026-12-07 08:20–08:55 UTC, nice 19 beside 054's 1 s check)
- **Code:** `gorge-organic` `organic-local` (`organic/peek.go`: `BindPeek`, `PoolColours`; `TestPeek`: the targets
  match the real game and binding them leaves every view row byte-identical; spec `all_ops` for scoring);
  `organic/guesser_record.py`, `organic/randdecks.py`, `organic/guesser.py`.
- **Generator:** 055 final (054 step B models were no stronger), raw sampled policy, both seats.
- **Smoke (200 train games, 150 held-out, 300 random-deck):** 21.5 / 24.6 / 15.9 positions saved per game at one in 8
  decisions; 4.3 KB per position; opponent hand 3.5 cards on average at a saved position, 9.8 seen opponent cards;
  hand base rates on held-out decks: removal 0.46, counterspell 0.11, combat trick 0.14, sweeper 0.006 (randB:
  0.29 / 0.05 / 0.09 / 0.04). Recording runs at ~200k games/h. The seen-colour count already names the main colours
  0.79 of the time on held-out decks (0.86 on random decks, which are strictly two-coloured).
- **Answer kinds from the rules programs:** removal 050's rule; sweepers Day of Judgment, Seismic Rupture,
  Slagstorm; counterspells Essence Scatter, Refute, An Offer You Can't Refuse; tricks: instants with a pump
  (Giant Growth, Sure Strike, ...).
- **Changes from the plan (fixed before the full run):**
  - one in 8 decisions (not 4) and 20k / 8k / 4k games (not 30k / 10k / 5k): ~2.8 GB on a disk with 19 GB free;
    ~430k training positions is still far more than the guesser needs;
  - the record of earlier turns (memory test) is **deferred to a second phase**: it needs public-event history in Go
    and runs only if the guesser beats the baselines at all;
  - own-turn buckets read the game's turn counter: own turn ≈ ceil(turn / 2);
  - the list baseline is computed in expectation (training decks covering the seen cards' colours, minus seen
    cards), not from 256 sampled worlds: the same rule as `search/belief.go` without sampling noise.

## 3. Compute Budget & Throughput
| Metric | Value | Notes |
|---|---:|---|
| Wall time (h) | 0.30 | recording 10 min (3 splits), guesser + probe + baselines 8 min (MPS) |
| CPU time (h) | ~0.6 | nice 19, beside 054's 1 s check |
| Games | 32,003 | 20k train, 8k held-out (evalA), 4k random decks (randB) |
| Positions | 349,468 / 140,805 / 55,913 | one in 8 decisions; 2.5 GB on disk |
| Throughput | ~190k games/h recording | raw policy |
| Stalls / errors | none | |

## 4. Game-Play Evaluation Results
None: diagnostic, no games scored. Step 2 measures play.

## 5. Diagnostics & Mechanism Findings
Results: `organic/runs/056-guesser/result.json`. Guesser: 5 epochs, early-stopped on held-back train games (hold
colour loss 0.433, hand 4.07). Lower is better for Brier and cross-entropy.

**Test A, held-out corpus decks (140,805 positions, 3,150 decks), all turns:**

| method | main colours | hand cross-entropy | top-5 recall | Brier removal | sweeper | counterspell | trick |
|---|---|---|---|---|---|---|---|
| guesser | **0.840** | **4.07** | **0.319** | **0.228** | 0.0125 | **0.072** | **0.127** |
| probe (055's own summary, linear) | 0.413 | 4.64 | 0.248 | 0.233 | 0.0126 | 0.078 | 0.130 |
| seen-colour count + class frequency | 0.816 | 5.38 | 0.208 | 0.271 | 0.0125 | 0.078 | 0.133 |
| the list (closed list, in expectation) | – | 5.31 | 0.167 | 0.271 | 0.0125 | 0.080 | 0.134 |
| base rate (holds ≥1) | | | | 0.444 | 0.013 | 0.093 | 0.158 |

By own turn: colours turns 1–3 guesser 0.633 v seen-count 0.588 (+4.5 points), 4–6 0.856 v 0.835, 7+ 0.905 v 0.886.
Hand cross-entropy 1–3: 4.21 v list 4.52; 7+: 3.96 v 5.84 (the list gets worse as cards leave the deck, the guesser
better). Removal Brier 1–3: 0.244 v 0.254; 7+: 0.220 v 0.282.

**Test B, random decks (55,913 positions, 500 decks), all turns:**

| method | main colours | hand cross-entropy | top-5 recall | Brier removal | sweeper | counterspell | trick |
|---|---|---|---|---|---|---|---|
| guesser | 0.886 | **5.25** | **0.198** | 0.231 | 0.041 | 0.055 | 0.091 |
| probe | 0.337 | 5.79 | 0.155 | 0.231 | 0.042 | 0.057 | 0.091 |
| seen-colour count + class frequency | 0.880 | 6.21 | 0.157 | 0.201 | 0.042 | 0.050 | 0.087 |
| the list | – | 6.09 | 0.153 | **0.200** | 0.042 | 0.051 | **0.086** |
| base rate (holds ≥1) | | | | 0.288 | 0.043 | 0.058 | 0.093 |

**Against the pre-registered predictions:**
- Deck type turns 1–3, held-out: predicted +10 points (range +3 to +20) over the seen-colour count; observed **+4.5**
  (inside the range, low). Overall +2.4: the colours are easy to count once lands are down.
- Answers in hand, held-out: predicted Brier 15% lower than the list (range 5–30%); observed **removal 15.7% lower**,
  counterspell 10%, trick 5%, sweeper level (too rare: 1.3%). Hit.
- Card-level hand cross-entropy, held-out: predicted 15% lower than the list; observed **23% lower**. Above.
- Random decks: predicted the guesser keeps at least half its card-level edge over the colour-only frequency
  baseline; observed edge 1.31 nats (held-out) → 0.96 nats (random): **keeps 73%**. Hit.
- **Not predicted:** on random decks the guesser's *answer* probabilities are worse than the list's (removal Brier
  0.231 v 0.200, counterspell 0.055 v 0.051, trick 0.091 v 0.086). It learned how much removal corpus decks carry
  (44% of positions hold removal there, 29% on random decks) and predicts that density whatever the deck. Its card
  identities transfer; its sense of answer density does not.
- Record of earlier turns: not run (deferred to phase 2, §2b).
- Probe: the playing model's summary, read linearly, names the main colours only 0.41 of the time (seen-count 0.82)
  and guesses the hand worse than the guesser (4.64 v 4.07) though better than the list. By this probe the playing
  bot does not carry the opponent's deck type in its summary. (Caveats: a linear readout of one 128-number summary;
  the information may sit in the per-card states instead.)

## 6. Verdict & Follow-Up
**diagnostic: a learned guesser reads the opponent's hand clearly better than the list on corpus decks, and mostly
keeps that on differently built decks; its answer-density estimates are tied to the corpus.**
- Decision rules (fixed before the run):
  - Guesser ≥5% better than the list on answers in hand (held-out) **and** keeps at least half its card-level edge on
    differently built decks → **register step 2** (guesser-built worlds in lookahead). Both hold (15.7%; 73%). Caveat
    for step 2: judge it on random decks too, since its answer estimates there are worse than the list's.
  - Probe ≥ guesser on deck type → deprioritise step 1b. Probe is far below (0.41 v 0.84) → **step 1b becomes a
    candidate** (the guesser's targets as an extra training output of the playing model).
  - Memory: undecided (not run).
- Calibration: colours low-end hit; answers hit; card level above; transfer hit; answers on random decks missed
  (not predicted).
- Next: step 2 needs dirac/search to ask Python for each imagined world's hidden cards (a world-dealing bridge), a
  day's build. A cheaper first fix for the answer-density problem: train the guesser on a mix of corpus and random
  decks, so it learns density from what it sees rather than from the corpus.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-07 08:55 UTC: arm main started (pid 28833): organic/chain056.sh
- 2026-12-07 09:13 UTC: arm main exited 0 after 0.30 wall-h
- 2026-12-07 09:14 UTC: last arm exited: INDEX status set to needs-writeup
