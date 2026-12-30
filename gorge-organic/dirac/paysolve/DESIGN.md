# One payment solver

Status, 27 Dec 2026, evening: stages 0 and 1 are done. The engine does not
call it. Nothing here is on the MH3 merge branch.

## The problem it removes

On the bots' menu "can this be paid?" is decided three times, by three
methods that have to agree and do not always:

1. the offer counts mana (`castGateAffordable`, `availFor`, `affords`,
   `availPotentialFor` in legal.go and mana.go);
2. a trial screen casts some of the added plays in a copy and drops those
   that fail (`screenAdded`, `finishes` in cast_offerall.go), trying at
   most 10 tap lines with first and last answers only;
3. the payment itself taps sources in a fixed order (`plan`, the window
   walks in mana_window.go) and takes the cast back if it runs dry
   (`reverseCast`).

Measured on b75ef7a0e2: `affords` is called at 208 places in 90 files,
`availFor` at 110 in 61, `reverseCast` at 66 in 24, the window walks at 49;
the bots' settings branch at 111 places. Both faults the menu review found
(Ulalek taken back; Expel the Unworthy not offered beside Path of
Annihilation and one Spawn) are disagreements between these three.

## The design

One function answers for all three: `Solve(Instance) (Plan, bool)`.

- An `Instance` is the board as permanents with `Use`s, and the fixed
  total cost as needs. A permanent has two things to spend: its untapped
  state and its place on the battlefield. A use spends one or both, may
  cost life, energy or another permanent, and gives mana or pays part of
  the cost directly (convoke, improvise).
- The search tries every combination, exactly. Legal double uses fall out
  of the model with no special case (tap a Spawn for Path's mana, then
  sacrifice it); illegal ones cannot be built (one creature for emerge and
  for Phyrexian Tower; a convoke tap after the Tower's sacrifice).
- The offer asks "is there a plan?". The payment carries out the plan it
  was given. A cast that was offered can then always be paid, so the trial
  screen and the take-back go away for the bots' menu.
- Comparison mode keeps today's code. gorge is matched to that code line
  by line and the solver would change which lands get tapped.

Size of the model, counted from the scripts of every card in the training
decks: MH3's 326 cards have 60 mana abilities of 11 kinds; Foundations'
286 cards have 23 of 8 kinds. Kinds the stage 0 model already holds: tap,
tap and sacrifice, sacrifice only, tap and sacrifice another (Tower), pay
life, pay energy, restricted mana (X only, by `Only`), any colour, two
colours. Not yet held, to add in stage 1:

- a mana ability that costs mana (Arena of Glory: {R}, {T}, exert);
- an amount that depends on the board (Priest of Titania, Elvish
  Archdruid), which changes if a counted permanent is sacrificed;
- mana from triggers (Ashling, Tamiyo, Rosheen): leave to today's code;
- costs outside the battlefield: delve, escape, discard, exile from hand.
  The same shape (a pool of things, each spent once) but a new resource;
- which plan to prefer when several pay. Today's planner ranks by seven
  keys (`bestKey`: life, sacrifices, creatures, what the hand still needs).
  The solver needs the same ranking before it may pay.

## Stages

| Stage | What | Changes play? | Agent time (estimate) | Risk |
|---|---|---|---|---|
| 0 | The model and the exact search, alone | no | done | none |
| 1 | Adapter from a real position, run beside the engine as a judge in `menuprobe` | no | 2 to 3 days | low |
| 2 | The solver decides the offer on the bots' menu | menu only | 3 to 5 days | medium |
| 3 | The solver's plan is the payment on the bots' menu | yes | about a week | high |
| 4 | Delete what it replaced; speed work | no | 2 to 3 days | medium |

The times are estimates, not measurements. In total 2 to 3 weeks, up from
the review's 1 to 2: the call-site counts above are larger than assumed.

Stage 1 is the cheap, safe one and pays on its own: the solver becomes a
second, independent judge of every menu in the probe. Each disagreement
is either an engine fault or something the model lacks, and the list of
the second kind is the exact work list for stage 2. Pass mark: on 40,000
MH3 and 40,000 Foundations games, no offered play the solver calls
unpayable completes, and none it calls payable is taken back.

Stage 2 pass mark: the follow-through probe shows no play taken back and
no forced cast that completes, on the same games; kfuzz's bot-menu check
stays clean.

Stage 3 needs a strength match (c1 v c1 with the new payment), because a
different choice of lands changes what the bot can do later in the turn.

## Speed

Measured, stage 0, one core: an unpayable cost on a 12-permanent board
(the worst case, since every combination must fail) takes 27 microseconds.
20,000 random instances average 173 search nodes with pruning, 574
without. Not measured: the cost inside real games. Today's census is far
cheaper per call, so stage 1 must profile before stage 2 starts. Known
levers: search over counts of like permanents instead of one at a time
(what `planner.dfs` does today), and reuse one board description for every
card in hand at one priority decision.

## Tests in this directory

- five named boards, each a rule: Ulalek's hybrid symbols; one Spawn
  paying twice; the Tower with emerge, convoke and a mana creature;
  Phyrexian symbols at 3 and 4 life; X with restricted mana;
- 20,000 random instances on which the pruned search must agree with the
  search that prunes nothing. This checks the pruning, not the model: the
  model's judge is stage 1's comparison against real casts.

(`menuprobe`, named below, counted payments and compared menus in whole games.
It needed hooks inside the engine, so it is not part of the merged code; it
is at commit 281c1781f7 of the solver's private branch.)

## Stage 1 (done 27 Dec 2026): two judges, no unexplained difference

**The solver as judge** (`menuprobe -judge`, `mana_solverjudge.go`,
`mana_solveradapt.go`; nothing in play calls them). It does not read
costs from cards. It copies the position, gives the copy 25 floating mana
of each type (the "rich twin"), so that the copy's menu is every play the
rules allow whatever it costs, and follows each announcement to the point
of payment. There it reads the engine's own total cost (kicker, emerge, X,
convoke, taxes and so on), lets the copy pay to see which permanents the
cost itself takes, and asks the solver whether the REAL position can pay.
`-judge-choices` also follows each payable play in the real engine and
compares every answer inside it: modes, X, targets, sacrifices.

Measured on engine a2c05402c5, bots' settings: MH3, 5,600 games, 3.7
million plays; Foundations, 4,000 games, 1.8 million. No play offered that
can't be paid. Each remaining difference is one of these, all real faults
or known ones, boards in shared/payment-solver/:

- Collective Resistance is never escalated: `escalateModeAffordable` reads
  floating mana only;
- X is short beside Bloom Tender;
- a sacrifice asked after the mana is spent (Spawn-Gang Commander,
  Eviscerator's Insight): the permanent wanted for it is already gone;
- a granted convoke does not pay a hybrid symbol (Party Thrasher);
- K'rrik's {B} symbols cannot use Phyrexian Tower's {B};
- the target is the Eldrazi Spawn that pays (accepted for the first run).

**The independent judge** (`dirac/support/paycheck`): 230 cards written by
hand from their printed text, sharing no code with the solver or either
engine. `paycheck.py standing PAYPROBE` is the standing test: 12,000 boards
in 42 seconds on 4 cores, failing on any fault that known.txt does not
name. It found the solver's list again, and X that needs a creature
sacrificed to Phyrexian Tower.

What neither judge sees: a play whose price changes WHILE it is paid. The
engine resolves a mana sacrifice's trigger before the cast, so Reef Worm's
Fish can be the sacrifice, and Marionette Apprentice's drain can make
Bloodsoaked Insight cheaper (boardfuzz/mac-502/insight-160789.jsonl). The
player gets the same by using the source first.

Speed: 4.3 microseconds a solve on the benchmark board. Judging through a
rich twin costs about 100 microseconds a play with choices: fine for a
probe, far too dear for play. Stage 2 must take the cost from the offer
that is being made, not from a twin. For scale, 500 MH3 games take 3.1 to
3.3 s of engine time, offer about 46,000 plays and run about 10,000 trial
copies.

## Stages 2 and 3 (28 Dec 2026): it decides the offers and pays, behind a switch

`Config.Solver` is one bit a seat; the seat must also be in `OfferAll` and
`PlanFees` (c1's settings). `DIRAC_SOLVER=1` turns it on in the tests and
check commands; the trainer and the match runner take `"solver": [true,
false]`, one entry a model. Off by default. Go's test cache does not see
that variable: run `go test -count=1`.

**The offers** (`mana_solveroffer.go`). Each play goes to the cheapest
reading that is sure: above all the mana there is (no), the printed cost
asked of the solver, or the play announced on a copy with mana no matter.
**The answers** (`solverAnswers`): of each question's answers those stay
after which the solver still finds a payment. **The payment**
(`mana_solverpay.go`): nothing is tapped before the whole cost is known;
`best.go` then names the cheapest plan, the player picks a sacrifice where
that is a choice, and the engine takes the cost from the pool as before.
Free casts in the middle of a resolution (cascade, Omniscience) pay their
kicker and taxes the same way.

**What still goes the old way**, with the switch on: costs asked for by a
resolving spell or a trigger ("unless you pay"), special actions such as
turning a card face up, a costless self-sacrifice, and every table holding
a card the model lacks (`solvable`; Baylen, the Haymaker and Thornvault
Forager, both Bloomburrow). With the switch off, everything: the comparison
with gorge, the narrow menu of a person's seat, and all bots today. So the
old planner and window cannot be deleted by this stage. What can go once
the switch is the only way for OfferAll seats is the wide menu's own
counting and trials (`cast_offerall.go`, `cast_quietseat.go` in part);
that waits for the strength match.

**Checks**, switch on (off in brackets):

| Check | Result |
|---|---|
| Bot-menu tests in `dirac` | 170 pass, 5 skip (175 pass) |
| `scenbridge -suite -bot-menu`, 1,247 boards | 0 differ (2 differ) |
| `paycheck.py standing`, 8,880 boards | 0 faults (3 known) |
| `kfuzz -surface bot`, joined with fc58b713cc | 60 MH3 and 90 Foundations games clean |
| Switched off, against fc58b713cc | 6,000 games without search, 964,000 answers, all the same |
| `kfuzz -surface bot`, code after the review | 100 Foundations clean; 104 of 105 MH3, the other the same with the switch off (Copycrook copying Strength of the Harvest) |
| 400 MH3 and 400 Foundations games, 219,000 plays paid for | none failed, none paid the old way |

One play needed the checker taught: Eladamri taps two Eldrazi Spawns while
Priest of Titania makes the mana. With Priest already tapped by hand gorge
has only those two to tap and does not ask.

**Speed**, engine alone, 355's lists, microseconds a decision (old way,
then solver; two runs each, 28 Dec, noise about 5%): Foundations 14.2 and
14.0, then 15.6 and 15.0; MH3 30.2 and 28.5, then 28.6 and 28.6. The
slowest single MH3 menu falls from 36 ms to 15 ms.

**Mana that may pay only some things** (Clement, the Worrywort: creature
spells only) carries `Use.Only` = `NotFee`, and floats in `Instance.Held`:
it may pay the cost at hand but not another mana ability's. A fresh review
found that it paid Hidden Grotto's {1}; no Foundations or MH3 card pair can
do that. A plan that would spend mana that is not there panics.

**Joined with the MH3 engine of 28 Dec.** Convoke now takes hybrid pips
before its taps; the solver's answers count the taps still to come
(`stagePast`).

**Which payment** (`mana_solverask.go`, `ways.go`). The player may activate
the mana abilities they like (CR 601.2g, 605.3a). So where payments leave
different things, they choose: a Treasure or two energy, which creature
Phyrexian Tower takes, a life or an Eldrazi Spawn. `Ways` names the payments
that differ in what is gone, energy, life, or what will not untap, and none
that gives up more than another for nothing. The questions are ordinary
sacrifice (`ChCostSacrifice`) and tap (`ChCostTap`) choices with `AkDone`.
Of two permanents alike in all else and for the payment, of which one is
tapped or came this turn, that one goes unasked. Not asked: which lands and creatures are only tapped, as
before the solver (`KeepHand` decides). On 355's lists, c1's network, 1,500
games a set: lasting differences in 0.17% of MH3's payments and none of
Foundations'; which creatures are tapped would add 1.7% of MH3's payments,
which lands 45%, with up to a thousand ways.

**Huge boards** (`huge_test.go`). Counts of mana and the numbers of the
abilities with a fee don't fit a byte. A matching of more than 32,768 needs
times units counts as many steps of the search, and so does a comparison with
very many ways, so the step limit bounds their time too; past it `Ways`
gives up and the cheapest payment is taken unasked (`PtLimit`).
That takes about ten unlike mana creatures beside Phyrexian Tower; it came up in
none of 6,000 games of c1's network on 355's lists. `Steps` pays
the fees in the order of the search, which needs no other tried.

**Not covered.** Fees are paid in the order the kinds of source lie on the
board, so a payment that needs a later kind's mana for an earlier kind's fee
is not found. It takes two unlike sources whose fees and mana are of
particular colours (two filter lands); FDN, BLB and MH3 have none.

**Casts under a rider.** With mana of any type, a convoke tap still pays only
its own colours or generic mana (`PayTap`, `Cost.Ridden`), so such taps are
matched to pips apart from the mana. With mana of any color, colourless mana
pays the coloured pips too, but nothing else pays {C}.

**What the price and the taps lean on.** The total cost is fixed before mana
abilities are activated (CR 601.2f-g), so the build keeps the whole composed
cost (`build.fixed`), also what a reduction takes off {X}: a spell stays
cheaper when Phyrexian Tower takes the creature that made it so. Convoke and
improvise are different: the spell must still have the keyword when the
announced permanents are tapped (CR 601.2h, 702.51a). So the one permanent
that gives it isn't sacrificed for mana while a tap needs it (`PayAt.stays`,
`given`, `lean`), and is free to go when none does. Not covered: two creatures
of which one alone gives convoke and the other alone improvise; only the first
is kept. No pool we play has two such creatures beside a sacrifice outlet.

**Next.** The searched safety check passed (300 pairs a set). The wide menu's
own trials go once a training run and the bot have played with the solver.
