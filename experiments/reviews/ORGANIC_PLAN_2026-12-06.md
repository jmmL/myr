# Plan: a bot that makes every decision itself and learns from its own games

- **Date:** 2026-12-06.
- **Author:** Claude.
- **Status:** approved by the user ("Yes!" to building it on dirac, after the engine comparison, 049).
- **Code:** Go in `gorge-organic/organic/` (a separate copy of the engine code on the local branch `organic-local`,
  never pushed). Python in `organic/`.

## Why a new bot

Today's bot (g011 plus dirac/search) can't learn the behaviour the user wants:
- **The heuristic decides a lot.** It plays every land, every forced choice and every move inside imagined games.
  It also proposes at most 6 candidate moves, which the model only re-ranks.
- **Cards are hard to tell apart.** Creature abilities are invisible except through a hashed name.
- **It plays too few games.** Basilisk 3 learned a combo deck from millions of games. g011 saw about 75,000.

The aim (user, 2026-12-06) is a bot that learns, from its own games only:
- what cards do;
- to curve out and build a board;
- to hold a creature that kills on entering until there is something worth killing;
- to hold removal and interaction.

Nothing hand-written decides any move, and no human ratings or human games are used.

## The pieces

1. **Engine: dirac (049).** It offers every real decision:
   - land plays, casts, activations and passing;
   - each attacker and each block;
   - targets, modes, choices and trigger order;
   - mulligans.

   It answers only decisions with a single option. It is the fastest engine we have (1.7 ms per random game).

2. **Many games at once.** A Go library runs hundreds of dirac games side by side. Python asks the model about all of
   their pending decisions in one batch, sends back the choices, and the games advance to their next real decision.
   The model is plain PyTorch, so changing its size, layers or heads needs no Go work, and acting and training use the
   same code.

3. **What the model sees.** Only what the deciding player could see:
   - one entry per visible card: own hand, both battlefields, both graveyards, exile and the stack;
   - one summary entry: life totals, turn, step, whose turn it is, lands played, mana available, cards in each hand
     and library, and what is being decided;
   - never the opponent's hand, the library order or the opponent's decklist.

4. **How it knows what a card does.** dirac compiles every card into small rule programs. For example, "when this
   enters, destroy target creature an opponent controls" becomes a trigger "enters" with a step "destroy, target 1,
   filter: creature, opponent". The model reads those programs:
   - the card type, cost, power and toughness, and keywords;
   - for each ability: its kind (spell, activated, triggered, static), its trigger, its cost, its targets and its
     steps.

   It learns what each step means from the games it plays. It also gets a learned per-card vector, learned from its
   own games, for anything the programs miss.

5. **How it chooses.** Every legal option is scored. An option is:
   - what kind of move it is (play land, cast, attack, block, target, pass, ...);
   - which card it uses;
   - what it points at (an attacker, a target, a player);
   - for casts and activations, which ability.

   The model compares every option against the whole board and picks by probability, sampling during training.

6. **The model.** Each card entry is encoded, then two attention layers let every card look at every other card, so
   a blocker can be compared with the attacker it would block. That feeds:
   - an option scorer (the policy head);
   - a "chance of winning from here" output (the value head).

   Start at width 64 with 4 attention heads, about Basilisk's size. Size, layers and heads are dials.

7. **How it learns.** Self-play, scored by wins and losses only:
   - PPO, the method the search-free experiments already use: the reward is the game result, and the value head is
     the baseline;
   - no search, no heuristic and no imitation;
   - later, opponents drawn from its own past versions, so it can't just learn to beat its latest self.

8. **Start narrow, then widen.** First a handful of fixed decks, played as mirrors and against each other (Basilisk
   trained on 9 decks). Widen to all 80 sample decks, then the 28,000-deck corpus, once it learns.

9. **How we know it's learning.** All on held-out deals, paired by seat:
   - **Against random play:** should go to almost 100% quickly. This is a pipe check.
   - **Against the heuristic bot (`hbot`) and `mheur`-style anchors:** an opponent only, never part of our bot.
   - **Against g011 with search,** at the 1-second-per-move deployment budget: the real bar.
   - **Behaviour checks:**
     - how often it makes its land drop and uses its mana each turn (curve);
     - whether it holds an enters-the-battlefield removal creature when the opponent's board is empty;
     - whether it holds removal for a real threat;
     - whether attacks and blocks trade sensibly.

## Rough speed budget

- About 130 decisions per game.
- A batch of 512 decisions through a 2-layer, 64-wide model should take about 10–20 ms on this Mac's CPU (Apple's
  matrix unit) or GPU, so about 25,000–50,000 decisions per second.
- That is roughly 200–400 games per second, or 0.7–1.4 million games per hour. To be measured before any horizon is
  set (AGENTS.md §2.6).

## Order of work

1. **Go library.** Batched games, the redacted view, options and card programs exported once per card. Includes a
   hidden-information test.
2. **Python environment wrapper and model.** Random-policy smoke test and speed measurement.
3. **PPO trainer** with a plateau stop and CPU cap, plus evaluation against random and hbot.
4. **First experiment (050).** Narrow decks: does it beat random, then hbot? Do the curve and holding checks move?
5. Widen the decks and compare with g011 under search at equal time.

The CPU is held by 048 until about 08:00 UTC 2026-12-06. Building and short smoke tests run at `nice -n 19`
meanwhile. No long training starts before that lock is released.
