# The scenario bridge: gorge's rules scenarios on dirac

gorge is checked against thousands of hand-written and XMage-ported rules scenarios
(engine/rules/oracle_run.go's `oracleScenario` schema; the corpora live in
[gorge-compliance](https://github.com/adams-shaun/gorge-compliance)). Lockstep play alone
reaches what random games reach. The bridge puts dirac through the same scenarios.

## How it works

1. The scenario's setup is laid out as a scripted start (`oracle.BridgeScenario`,
   `Corpus.ScenarioMatchup`, `rules.StartSpec`): the position both engines open in.
2. gorge's runner plays the scenario from that start (`rules.RunOracleScenarioFromStart`). After
   genesis it does only two kinds of thing: it answers decisions (intents in the log), and it applies
   stand-ins (`rules.OracleStandIn`: a mana seed, a restated player counter such as energy).
3. A fresh gorge side and the dirac kernel, built from the same start and seed, are driven in
   lockstep by the runner's own answers (`bridgeReplay`), with each stand-in applied to both at the
   point the runner applied it (`GorgeSide.PreStep`, `State.StandInMana`, `State.StandInPlayerCounter`).
   gorge steps first, so the kernel takes a stand-in at the next decision it reaches, before a lone
   option is elided (`SetPreDecide`): applied from gorge's hook it would land before a pending step
   change emptied the pool, or after a lone pass had been elided.
   Options and position are compared at every decision. At the end, the replayed gorge game must
   equal the runner's (`rules.OracleBridgeDiff`).

A played-off priority cast the planner also prices is submitted as that planned payment (the
canonical surface has only that route), and setup triggers never fire (the start drops them, as
XMage's fixtures do). A scenario that relies on a setup trigger can therefore fail on the bridge's
gorge run and pass in audit mode: that is `start-fail`, never a dirac verdict.

## Outcomes

| outcome | meaning |
|---|---|
| `pass` | dirac agrees with gorge at every decision, and gorge meets the scenario's expectations, so dirac does too |
| `shared-fail` | dirac agrees with gorge, and gorge fails the expectations in audit mode too: dirac copies a gorge failure (often a known gorge bug) |
| `start-fail` | dirac agrees with gorge; gorge fails only from the start (see above) |
| `diverges` | dirac differs from gorge (options, position, decision, terminal, or a kernel panic): a dirac or gorge bug to triage |
| `refuses` | dirac does not play a card the scenario names (not lowered, refused by name) or stopped at a rule it does not model |
| `harness` | the bridge cannot express the scenario: commander or 3-4 seats, the `move`/`life`/`attach` ops, a manual mana activation (no canonical action, design D9), an as-enters choice at setup, a gorge runner error |

The table each scenario plays is lowered in process from the cards it names
(`kgen.SynthUnionTable`), so the bridge needs no pool and covers every card dirac lowers.

## Running it

```sh
go run ./dirac/oracle/cmd/scenbridge -suite                         # dirac's own scenarios (testdata/scenbridge/scenarios)
go run ./dirac/oracle/cmd/scenbridge -compliance ../gorge-compliance -set MH3 -out mh3.tsv
go run ./dirac/oracle/cmd/scenbridge -compliance ../gorge-compliance -baseline dirac/oracle/testdata/scenbridge/compliance.baseline.tsv
```

The tests (`./dirac/oracle/scensuite`): `TestScenarioBridgeSuite` always runs dirac's own scenarios;
`TestScenarioBridgeCompliance` runs the gorge-compliance corpora when `GORGE_COMPLIANCE` names a
checkout (pin: `testdata/scenbridge/COMPLIANCE_PIN`), about 25 s on 4 cores. Both hold the run to a
baseline: a new divergence, a scenario that stops agreeing, or one that stops passing fails.
`DIRAC_UPDATE_SCENBRIDGE=1` rewrites the baselines after a reviewed change.

`testdata/scenbridge/scenarios/fdn-284` holds the scenarios exp 284's FDN triage fixed (stand-in
timing, Radiance in gorge, the free cast's alternative-cost index beside Jodah, a damage map's
DamageAll), so the suite guards them without a gorge-compliance checkout.

`scenarios/mh3-299` holds exp 299's MH3 mismatches: the ones dirac had wrong (Emrakul's protection
from spells, Corrupted Shapeshifter's keyword, Springheart Nantuko's last known host), one gorge had
wrong (Copycrook copying Scurrilous Sentry) and, as `diverges`, the ones gorge still has wrong
(Drowner of Truth's countered cast trigger, Victimize's late tap). Three more fixes need a cast gorge offers only as a planned
payment, which a scenario cannot express: they are recorded games in `testdata/repro`, each held to
its fix by `TestMH3MismatchMutations`.

`scenarios/disagreements` holds cases from the 25 December survey: The Infamous Cruelclaw's cast by
discarding a card (dirac had it wrong), and a Clone of Dust Animus or of Gorma, the Gullet entering
with counters (gorge had the first wrong), and Nyxborn Hydra beside the one creature it could enchant
(no payment is planned that sacrifices it).

`scenarios/fx-355` holds the disagreements the fx-mh3 focus games of exp 355 found, all dirac's: the mana
value of an eternalized token and of a copied back face, a named card's prototype cast, and convoke on an
escalated spell.

Coverage: build the command with `go build -cover -coverpkg=./dirac,./dirac/kop,./dirac/oracle/cmd/scenbridge`
(the main package must be in the list, or no counters are written) and run it with `GOCOVERDIR`.

## The gorge gate

`dirac/support/gorge-gate.tsv` lists cards whose gorge behaviour a scenario shows to be wrong. dirac
must not lower them while it is (it would copy the bug in lockstep). `TestGorgeGateCardsNotLowered`
(./dirac/kgen) fails once kgen lowers one: fix gorge, make the scenario pass, then delete the row.
