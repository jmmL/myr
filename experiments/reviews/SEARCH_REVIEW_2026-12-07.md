# Search in a hidden-information game: design review (2026-12-07)

Asked by the user: how is lookahead best done in games like MtG, and have we missed something fundamental, in
design or in the nuts and bolts, given that nothing beats g011 and adding search has sometimes made a bot worse?
Evidence: the experiment history (002–056), the code (`gorge-up/dirac/search`, `gym/train.py`,
`draft-zero/.../targets.py`, `gorge-organic/organic/search.go`), and new measurements made for this review
(experiment 057 and an offline analysis of g011-recipe training records).

## 1. How lookahead is done in hidden-information games

| Family | Idea | Strength | Known failure | Used by |
|---|---|---|---|---|
| Sampled worlds ("determinization", PIMC) | Guess the hidden cards, search as if the guess were true, average over many guesses | Simple, fast, works well when hidden cards get revealed quickly | (a) **strategy fusion**: assumes it can play differently in worlds it can't tell apart; (b) **the imagined opponent sees everything**, including our hand; (c) only as good as the guesses | Bridge (GIB), Skat, most Hearthstone bots, early MtG MCTS (Ward & Cowling 2009) |
| Information-set MCTS (ISMCTS) | One tree keyed by what the searching player knows, a fresh sampled world each simulation | Removes (a) for our own moves | Single-observer form keeps (b): opponent nodes are still played against our real hand | Cowling, Powley & Whitehouse 2012; Cowling, Ward & Powley 2012 (MtG) |
| Multiple-observer ISMCTS | Separate trees or updates per player, each from its own information | Fixes (b) | More cost per simulation | Same authors |
| Belief-state search (ReBeL, Student of Games) | Search over public belief states with equilibrium solving (CFR) and a value net over beliefs | Sound: plays around tricks and bluffs correctly | Cost grows with the number of possible hidden hands; no MtG-scale version exists | Poker, Scotland Yard |
| No search, or very little | Train a strong policy by self-play with regularisation | Avoids search's bias entirely | Leaves tactical precision on the table | DeepNash (Stratego), Ataraxos uses a light version |

What predicts whether sampled-world search works (Long et al. 2010): it works when hidden information is revealed
quickly and the outcome is driven by luck at the leaves anyway. MtG fits that fairly well, which is why g011's
search works at all. Where it breaks is exactly the MtG skills that depend on the opponent *not* knowing something:
holding a trick, bluffing, playing around removal.

Two rules that matter for training with search (AlphaZero family):
1. The training target must be a real improvement on the network, not noise. With few simulations, visit counts
   are close to the prior (no signal); completed-Q targets (Gumbel AlphaZero, Danihelka et al. 2022) fix that, but
   assume the Q estimates are reliable.
2. The network must mean the same thing to the search as it did in training (same moves, same value semantics).

## 2. Where our search sits

`dirac/search` (a port of gorge's azmcts) is single-observer ISMCTS:
- each simulation deals a fresh world: our library order, and the opponent's hand and library from one decklist
  drawn from 28,366 corpus decks of matching colours (colour-only, no inference from the opponent's actions);
- one tree over our decisions and the opponent's (`OpponentNodes`), opponent picks by 1 − our value;
- **in every simulation our real hand is in the world**, so the tree's opponent learns to answer our actual cards.
  The fix (`OppView` / `OppFair`, an MO-ISMCTS approximation) is built but has never been switched on or tested;
- at most 6 candidate moves per decision, always including the hand-written bot's (hbot) answer, which also wins
  ties; land plays, mulligans, trigger order and every unsearched decision inside simulations are played by hbot
  (for g011) or the model's own top choice (a2, a3);
- leaf = the value head on the searching player's view (no rollouts).

How far it sees (057 depth census, g011 self-play, dev deals):

| sims | tree moves per simulation | simulations ending in a later turn | turns ahead (mean) | ends in a finished game |
|---|---|---|---|---|
| 100 | ~5.4 | 50% | 0.64 | 2% |
| 5,000 | ~9.8 | 82% | 1.4 | 11% |

(priority decisions; combat decisions are similar.) So the lookahead is real, not a one-move polish: at the 1 s
budget it reaches the opponent's next turn in most simulations, and that is exactly where who-knows-what matters.

## 3. Findings

Model names: g line = g000–g025 (crowned g011); a line = models that make every decision themselves (a1 = 050
final, a2 = 051 final, a3 = 055 final). A bot is a model plus settings, e.g. "g011 at 5,000 sims".

Ranked by how much each one explains.

### F1. g011 is mostly its search and heuristic bot, not its model
- g011's network is tiny (64 wide, one layer). It only re-ranks at most 6 moves that the search builds around
  hbot's move. hbot plays land drops, mulligans and every unsearched decision, and wins ties.
- Played alone, g011's network is weak: a1–a3 with no search beat it 0.71–0.77. 100 sims of search
  add about +0.31 (053). At 1 s it searches 5,000 positions per move, because the network is so cheap.
- So "first try" is misleading. The search code is a port of gorge's azmcts with years of hand engineering (candidate
  menus, timing rules, hbot). Every challenger in the g line kept that search and changed only the small network or its
  training (004–006, 042, 044). That gives little room to move. A bigger network loses at equal time because it gets
  fewer simulations (044, 047).

### F2. g011's training target turns noise into near-certainty (new, measured)
- The g line's training recipe (`gym/train.py`) trains the policy toward Gumbel-style completed-Q odds (`POLICY_TARGET = "cq"`). Before scaling, each
  position's Q values are stretched to span 0–1 (the mctx default). Then the best candidate gets about +10 to +14
  logits over the worst, however small the real gap is.
- On 89,685 g011-recipe records (g022–g023, `runs/057-probes/cqprobe.py`):
  - the target's top move gets **94%** on average (entropy 0.14, against 0.69 for the search's own visit shares);
  - the median Q gap between candidates is **0.038**;
  - in **23%** of positions the target's top move is *not* the move the search played. There, its edge in Q over the
    played move is a median **0.008** (0.8 points of win chance), with 31 against 54 visits. The noise in that
    difference at 100 simulations of a luck-heavy game is likely 0.02–0.05.
- So in about a quarter of positions the network is told, with 94% confidence, to prefer a move that is no better
  within noise. This was never compared with any alternative: the setting has been fixed since the 3-hour baseline.
  It is a plausible cause of 042's plateau at g011.
- Fix to test: completed-Q without the per-position stretch (Q is already a win chance in [0, 1]), or plain visit
  shares. Test offline on the g017–g023 records with 044's setup.

### F3. 054 step B (training on the search's choices) used a target known to fail at few simulations
- With 16–64 PUCT simulations, visit shares are close to the prior. The search chose the model's own top move
  96–98% of the time, and the policy just sharpened (B3: entropy 0.27 to 0.12). That is the textbook reason Gumbel
  AlphaZero exists.
- Search's play-time gain (+0.08 to +0.12) comes from changing only 2–5% of moves, so the useful signal is sparse.
  It needs a target that carries Q information (completed-Q, without F2's stretch), or training only where search
  disagrees (roadmap proposal 3c).
- The roadmap's conjectures C1–C5 do not include this one.

### F4. Better guessing of hidden cards has almost no ceiling in this search (new, measured)
- 057 A: g011 whose search sees the opponent's **real hand** in every imagined world scores **0.505 ±0.047** against
  normal g011. 053 already showed that knowing their decklist is worth +0.005.
- So at 100 sims this search gets nothing from knowing what the opponent holds. Its gains come from sequencing our
  own moves. Leaf values never see the opponent's hand, and the tree's opponent already plays its best reply to our
  real hand.
- Consequence: roadmap step 2 (the 056 guesser deals the imagined worlds) is capped near zero for this search. Run
  the same see-the-hand check with a3 + search at its 1 s setting before building step 2. The guesser's value
  more likely lies in teaching the policy itself (step 1b).

### F5. The imagined opponent sees our hand; the built fix costs strength
- Every simulation keeps our real hand, so the tree's opponent answers our actual cards. The search therefore
  undervalues holding a trick and bluffing: in its world, the opponent always plays around them.
- 057 B: the existing switch (`OppFair` 0.5, an approximation of separate trees per player) scores **0.415 ±0.040**.
  It is confounded: half the simulations no longer count for our own moves, and g011's network was trained without
  it. Not a cheap win. Leave roadmap step 4 parked.

### F6. Each "search made it worse" result had a specific cause
| case | what happened | cause |
|---|---|---|
| 054 step A, first try | a2 + search 0.27–0.36 vs a2 without search | combat odds meant different things to the model (one pick at a time) and to the search (whole sets): an interface bug, fixed, after which search added +0.08 to +0.12 |
| 054 B1 | land drops trained away | the search never offers land plays, so the targets said "never play a land": fixed |
| 054 B2 | policy flattened | root noise at 16 sims |
| 044 / 047 | bigger network + search lost to g011 | equal time: about 10× fewer simulations. At equal simulations it won (0.53–0.55) |
| sp1 (007) | strong raw policy, weak under g011's search (0.34) | untested. Likely candidates: the value head was trained for sampled self-play, the prior is too sharp, or a co-adaptation edge for g011 |
| 054 1 s check (running) | a3 + search (560 sims) 0.45 vs g011 at 5,000 sims after 40 pairs | speed, plus the deck confound in F7 |

In a perfect-information game, adding a correct search to a good model essentially cannot hurt. In ours it can, for
two kinds of reason:
1. **Interface:** the search reads the model through a narrow channel (≤6 candidates, priors as products over
   attack sets, a value with a fixed meaning, a bot that plays everything unsearched). Anything the model was trained
   to mean differently gets misread.
2. **Hidden information:** the search treats its guessed worlds as true and gives its imagined opponent our hand.

Our failures were mostly (1), found and fixed one at a time. A semantic test suite would catch them up front:
- search at 1 simulation reproduces the raw policy's choice distribution;
- the search's prior for each candidate equals the model's own probability of playing it;
- every option the model can play is either searched or left untouched by targets.

### F7. Measurement confounds in the a-line vs g011 comparison
- 054 step A's headline (a2 + search beats g011 at 100 v 100, 0.635) was measured on a2's
  **own 8 training decks**. The 1 s check runs on held-out decks. The equal-sims lead on unseen decks has not been
  measured. 055's raw model scored 0.44 vs g011 at 100 on held-out decks, against 0.505 for 051 on its own decks.
- Equal time is mostly a speed race:
  - a3 + search costs about 1.25 ms per simulation (a Go–Python round trip per simulation, in lockstep across
    games); g011 costs about 0.14 ms;
  - at 1 s that is 560 simulations against 5,000;
  - dirac/search already has batched leaf evaluation with virtual loss (`Options.Batch`, up to 8). The Python–Go search bridge
    (`gorge-organic/organic/search.go`) doesn't use it. Porting the a-line model's inference into Go is the bigger lever.

### F8. Smaller points
- The Python–Go search bridge values leaves at the opponent's decisions from the opponent's view, which includes the guessed
  hand. At our decisions it uses our view. This mixes two estimators; probably minor.
- The search's colour-only guess ignores what the opponent's actions reveal, and drops cards we have seen go into
  libraries (scry). After F4, this matters little for this search.
- Two dirac/search unit tests fail on both gorge-up and gorge-organic without this work's changes
  (`TestMaxNOffIsBitIdentical`, `TestRootEvalUnsetMatchesBase`, noted in 054). Still unexplained.

## 4. What to do next (cheapest first)
**Update (user, 2026-12-07): the g line is retired and a3 is the baseline.** Item 2 below (the g-line target
comparison) is dropped as g-line work. Its lesson carries over: any search-based target for the a line must not
stretch tiny Q gaps into certainty (F2). An Ataraxos-style search for a3 (sampled worlds, rollouts with a3 playing
both sides from its own view, every legal move, one update anchored to a3's own odds) is the natural replacement
for dirac/search's tree, which still imposes ≤6 candidates and never searches land plays.

1. **a3 + search vs g011 at 100 v 100 on held-out decks** (~0.5 CPU-h, eval only). Settles whether the
   modelling lead is real before more is built on it.
2. **g-line training-target comparison, offline** (~2 h): retrain on g017–g023 records three ways (completed-Q as now,
   completed-Q without the per-position stretch, visit shares) and gate at 100 sims (044's setup). If a fix wins,
   rerun the g011 recipe with it.
3. **Speed for a3 + search:** batched leaf evaluation in the bridge, then Go inference. Without it, every 1 s
   comparison is decided mostly by simulations per second.
4. **Retry search-guided training (054 B) with a Q-carrying target**, at a stretch-free scale, or the
   disagreement-only pull (roadmap 3c). Run it after 2 has picked the target.
5. **See-the-hand check for a3 + search at ~1 s** before roadmap step 2. If it is also ≈ 0.50, drop step 2
   and keep the guesser as a training signal (step 1b).
6. Keep step 4 (an opponent who can't see your hand) parked. 057 B shows the cheap version costs strength.

## 5. Sources
Experiments 002–057 (`experiments/`); `gorge-up/dirac/search/{doc.go,search.go,hiddeninfo.go,batch.go}`;
`gym/train.py`, `gym/selfplay.toml`; `draft-zero/src/draftzero/nets/targets.py`;
`gorge-organic/organic/search.go`. Literature: Long, Sturtevant, Buro & Furtak 2010 (why sampled-world search
works); Frank & Basin 1998 (strategy fusion); Cowling, Powley & Whitehouse 2012 (ISMCTS); Cowling, Ward & Powley
2012 (ensemble determinization in MtG); Brown et al. 2020 (ReBeL); Schmid et al. 2023 (Student of Games); Perolat et
al. 2022 (DeepNash); Danihelka et al. 2022 (Gumbel AlphaZero).
