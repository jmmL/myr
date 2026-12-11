# Roadmap: from the organic bot to an Ataraxos-style player

- **Date:** 2026-12-06.
- **Author:** Claude, from a discussion with the user.
- **Status:** agreed in outline by the user ("write it up"). Each step is still pre-registered and judged on its own
  results.
- **Builds on:** [ORGANIC_PLAN_2026-12-06.md](ORGANIC_PLAN_2026-12-06.md) (the organic bot itself) and
  [ARCHITECTURE_PLAN_2026-12-05.md](ARCHITECTURE_PLAN_2026-12-05.md) (the earlier plan for g011; its belief-head
  step, 043, was closed unrun on 2026-12-06 and its useful parts moved into 056).

## 1. Goal and scope

**Goal:** a bot that plays FDN Limited well, learned only from its own games. It should:
- read the board;
- guess what the opponent is holding and what deck they are on;
- look ahead over plausible versions of the hidden cards;
- play its own deck according to what that deck is (aggro, control, ...).

**Scope decisions by the user (2026-12-06):**
- **Drafting and deckbuilding are out of scope, permanently.** Other bots are closer to solving them. "Understanding
  archetypes and strategy" here means *playing* a given deck, and reading the opponent's, well.
- **Memory (a record of earlier turns) is low priority.** The user expects the current visible state to be nearly
  enough. It gets one test, inside the guesser experiment (056), not a run of its own.
- **Learn FDN, not these decks.** The 28k corpus is today's training ground, and the decklists may change later.
  Nothing in the bot should depend on knowing exact decklists. Generalisation is tested on held-out decks and on
  decks built differently from the corpus.
- **Learning stays organic** (memory note `organic-learning`): no hand-written move choices inside the bot, no human
  card ratings, no human games. Rules facts about cards are fine; judgements about them are not.

## 2. Where we are (2026-12-06 evening)

| What | Result | Source |
|---|---|---|
| Organic bot vs the heuristic bot | 0.643 (window of 5 checkpoints, 300 pairs each) | 050 |
| Organic bot vs random play | 0.957 | 050 |
| Organic bot vs g011's network played without lookahead | 0.710 ± 0.032 | 053 |
| Organic bot vs g011 with 100-sim lookahead | 0.408 ± 0.032 | 053 |
| Casts a "kill on entering" creature with / without a target to hit (descriptive; neither is right in general) | 0.42 / 0.41 of chances | 050 |
| Decks seen in training | 8 only | 050/051 |

In the queue: 051 write-up, 054 (organic model + lookahead, step A running), 055 (28k decks, overnight), 054 step B
(training on lookahead's choices), 052 (card effect fingerprints).

**Update 2026-12-07 morning:** 055 kept (all 28k decks: 0.593 vs 051 on held-out decks, 0.733 vs the heuristic bot;
vs g011 0.762 raw v raw, 0.442 raw v 100 sims). 054 step B: no gain from training on lookahead's choices (see the
proposed experiments below). 054's 1 s/move check (055 final at 560 sims v g011 at 5,000) running.
056 (guesser, offline) done: on held-out corpus decks it guesses the opponent's hand 23% better than the list and
"holds removal" 16% better; on random decks it keeps 73% of its card edge but its answer estimates are worse than the
list's (corpus removal density). Probe: the playing model's summary names the deck type only 0.41 of the time. By the
pre-registered rules: step 2 go (judge it on random decks too), step 1b a candidate, memory undecided.

## 3. The target design and what is missing

Ataraxos (Sokota et al. 2025, Stratego) combines five pieces. For each, what we have:

| # | Piece | What it does | Us today | Missing |
|---|---|---|---|---|
| 1 | One model over the player's view | Attention over everything the player can see; a move policy and a win chance | The organic model | The bot's own decklist; a record of earlier turns (low priority, §1) |
| 2 | Stable self-play | Training that doesn't go round in circles: play against past versions, plus the "magnet" regularisation that pulls the policy gently toward a reference | Plain self-play against the latest self | Both parts |
| 3 | A learned guesser | A network that predicts the opponent's hidden cards from what has been seen, and samples plausible versions of them. For us: their deck type early, then the cards (above all the answers) they may hold | Lookahead deals hidden cards from a fixed list of 28,366 decklists, which ties it to this corpus | The whole piece |
| 4 | Lookahead over guessed worlds | The model imagines continuations inside the sampled worlds | 054 (dirac/search with the organic model) | Worlds from a guesser instead of the fixed list |
| 5 | An imagined opponent who can't see your hand | Lookahead where the opponent plays from what *they* know | Imagined opponents see everything | The whole piece |

The guesser (3) is the core of the design, and the start of archetype understanding. What it should guess (user,
2026-12-06):
- **not the exact decklist:** that isn't useful, and the lists may change;
- **early on, the kind of deck:** mostly the colour pair, which in FDN points to one of its 10 two-colour archetypes;
- **later, the cards they may hold given that deck type:** above all the answers to what we have, such as a sweeper
  when we have gone wide, or removal when we hold a bomb.

## 4. Order of work

Every step: pre-registered, paired games on held-out decks, plateau stop and CPU cap, 8 wall-h at most including
evals (AGENTS.md §2). Before any `keep`, a check at the deployment budget (about 1 s per move) if lookahead is in use.

### Step 0: finish the queue
051 write-up, 054 step A, 055, 054 step B, 052. Settles the base model: does the organic model with lookahead beat
g011 at 1 s per move on decks it has never seen? Every later step starts from whichever model wins.

### Step 1: the guesser, offline (056, pre-registered; replaces 043)
- **Questions:**
  - Can a network learned from our own games name the opponent's deck type early, and guess the answers they hold
    later, better than a count of seen colours and better than the fixed list lookahead uses now?
  - Does that hold on decks built differently from the corpus?
  - Does a record of earlier turns improve the guess (the memory test)?
  - Does the playing model already know these things (a probe)?
- **How:**
  - Record self-play games from the best model.
  - At each sampled position, save the deciding player's view and, as training targets only, the opponent's main
    colours and real hand.
  - Train a separate guesser network on train decks. Test on held-out corpus decks and on randomly built FDN decks.
  - Answer kinds (removal, sweeper, counterspell, trick) are scored from the cards' rules programs.
  - No decklist target.
- **Cheap:** no games are scored and nothing enters the playing bot, so about 3 wall-h.
- **Decides:**
  - go or no-go for step 2;
  - whether the record of earlier turns is ever added to the playing model;
  - whether step 1b is needed.

### Step 1b: the guesser as an extra training output of the main model (from 043; register only if 056 calls for it)
If the probe in 056 shows the playing model doesn't already know the deck type and likely answers, add the guesser's
targets as an extra output of the main model during training (training-only targets, loss weight about 0.25 as 043
planned). Judged in play, head to head against a matched continuation without it. The point is a raw policy that
plays around likely answers even without lookahead.

### Step 2: the guesser deals the worlds in lookahead (register after 056)
- **Question:** does lookahead play better when the hidden cards come from the guesser instead of the fixed list?
- **How:** dirac/search asks Python for the hidden cards of each imagined world, and builds them from the guesser:
  deck type first, then hand cards drawn from its card guesses for that deck type, and the unseen library filled the
  same way. No decklist is involved, so it works for any FDN decks. (Re-weighting the 28k list, 043's step R3, is
  dropped: it would tie lookahead to this corpus.)
- **Judged by:** head to head, same model, same simulations, guesser worlds vs list worlds; then the 1 s check.

### Step 3: stable self-play
- First: opponents drawn from a pool of the model's past versions. Then the magnet regularisation. One change at a
  time.
- **Robustness check:** train a fresh model only to beat the frozen bot. If it wins easily, the bot has holes that
  self-play isn't fixing.

### Step 4: an imagined opponent who can't see your hand
Needed for playing around tricks and counterspells, and for bluffing. Only after steps 2–3, and only if the decks
in use make it matter (measured by how often the bot walks into instant-speed interaction).

### Proposed (not registered): does lookahead help *training*? (after 054 step B, 2026-12-07)
054 step B trained the bot on its lookahead's choices for ~22k games (16 and 64 sims) and found no gain at equal
lookahead (0.47–0.50 vs the start), although lookahead at play time is worth +0.08 to +0.12 (step A). Conjectures
for why, each with the experiment that would test it. None is run yet; each would be pre-registered as usual.

**Conjectures**
- **C1 Thin signal.** The lookahead overruled the model on only 2–5% of moves, so a few thousand games carry little
  new information, and the start model had 211k games of PPO behind it. More games, or more of each game's
  information, would show a gain; the night was too short.
- **C2 PPO hadn't stopped yet where B started.** B started from 055 u110, while 055's own training was still adding
  strength. Search-guided training should pay once plain self-play has plateaued (055 did after ~u130), not before.
- **C3 The measurement hides it.** Both sides search in the head-to-head, and lookahead papers over a better prior.
  A better prior shows most clearly with no lookahead or with very little.
- **C4 The value is the bottleneck.** Lookahead is only as good as the win-chance estimate it uses, and the value
  head learned nothing in B (same error on fixed games). Distilling moves can't beat what the value lets the search
  see.
- **C5 The search's own gaps.** Lookahead compares at most 6 moves, never land plays, and plays forward with the
  model as the bot; whatever it can't compare, it can't teach.

**Experiments (cheapest first)**
1. **Sensitive measurement first (C3, ~1 h, eval only).** Re-score B4's checkpoints vs the start with no lookahead
   and at 8 sims, 500 pairs each, plus `behave.py`. If B4 is ahead there (≥ +0.03), training did help and the
   equal-sims head-to-head was the wrong yardstick.
2. **Agreement with a deeper search (C1, ~2 h, eval only).** Take a fixed set of a few thousand held-out positions of
   every kind (sampled from games on eval decks, not chosen by situation). For each, record what a deep lookahead
   (e.g. 400 sims, several sampled worlds) picks. Then measure how often the bot *without* lookahead picks the same
   move, for the start model and for each B checkpoint. The deep search judges each position on its own board and
   matchup, so no behaviour is labelled right or wrong by hand. If agreement rises with training, distillation is
   transferring something; if it stays flat, the training signal is too thin (C1). A rise only counts if it also
   shows up as wins at 1 s per move. Split by decision kind (cast, attack, block, target) to see where it moves.
3. **Equal compute, three arms from the plateaued 055 final (C2, C1; 8 h, the decisive one).** Registered as 067 (2026-12-07), rebuilt on 060's play-out search (no dirac/search or gym/ code). Same start, same CPU-
   hours: (a) PPO continues; (b) search targets with playout caps (KataGo style: ~25% of moves searched at 200 sims
   and kept as targets, the rest played fast at 16 sims and not trained on, so each searched move is worth more);
   (c) PPO plus a pull toward the search's choice only on the moves where search disagrees with the model. Primary:
   head to head vs (a) at 1 s per move, then raw. Prediction: (b) or (c) beats (a), because (a) has stopped
   improving.
4. **Search-based value targets (C4, ~4 h).** Registered as 068 (2026-12-07), on play-out search estimates. Train the value toward the search's root estimate mixed with the game
   result (e.g. half and half) instead of the result alone: less noisy, so the value should improve faster. Judged by
   value error on a fixed set of games (054's check) and by play at 1 s per move.
5. **Wider candidates (C5).** Registered as 064, then withdrawn (2026-12-07): 060's play-out search already weighs every move, lands included. Turn on dirac/search's land switches (`LandSearch`, `LandPick`) and raise the candidate
   limit, so the search can teach land timing and more moves. Cost per move rises; screen with experiment 1's
   measurement.

### Parked (not scheduled)
- **Guesser as an extra training output of the main model:** see step 1b; only if 056's probe calls for it.
- **Record of earlier turns in the playing model:** only if 056 shows it clearly helps the guesser.
- **Own decklist in the view:** cheap and legal (the player knows their own deck). Awaiting the user's call.
- **Bigger model:** after the guesser, when lookahead's speed allows (044: a bigger net pays at equal simulations but
  loses at equal time on this machine).

## 5. Measuring archetype and strategy understanding

These are measurements only. None of them feeds into training.
- **Plays its deck as what it is:** attack rate, life-total racing and how long it holds cards, split by deck type
  (by mana curve and creature count). An aggro deck should race and a control deck should trade.
- **Reads the opponent:** the guesser's accuracy on the opponent's deck type early, and on whether they hold an answer
  (removal, sweeper, counterspell, trick) later.
- **Plays around answers:** when the guesser says a sweeper is likely, does the bot commit fewer extra creatures to
  the board? When removal is likely, does it hold back a bomb or bait the removal first? Measured in step 2.
- **Looks inside:** do the model's card vectors group removal, evasion and mana cards together without being told?
  Do deck-level summaries separate aggro from control?
- **Behaviour rates** from 050 (`organic/behave.py`): how often it casts "kill on entering" creatures with and without
  a target, how often it spends removal on small vs large threats, how it trades. These describe the bot; they are not
  targets. The right choice depends on the board and the matchup, so a rate moving in one direction is not by itself
  progress. Situational judgement is measured by agreement with a deeper search and by games.

## 6. Compute and limits

- 050 played about 221k games in about 8 h. Training on lookahead's choices costs about 10× more per game.
- Ataraxos reports a few thousand dollars of training; Basilisk 3 learned from millions of games.
- Steps 1–3 can each be screened on this Mac within the 8 h budget. If a step needs many millions of games with
  lookahead, this machine becomes the limit, and paid compute would be the user's decision. Nothing is planned on it.

## 7. Decision points

| After | If | Then |
|---|---|---|
| 054/055 | Organic + lookahead doesn't approach g011 at 1 s | Fix the base (speed, model size, more training) before step 2 |
| 056 | Guesser less than 5% better than the list on answers in hand, or loses most of its edge on differently built decks | Skip step 2 for now; go to step 3 |
| 056 | Probe shows the playing model doesn't know deck type or answers | Register step 1b |
| 056 | Record of earlier turns helps the guesser by less than 5% | Drop memory for good |
| Step 2 | Guesser worlds don't beat list worlds in play | Keep the list; revisit when the decks have more hidden interaction |
| Step 3 | A fresh model beats the frozen bot easily | Stable self-play becomes the priority |
