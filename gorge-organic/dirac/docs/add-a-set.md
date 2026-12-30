# Adding a set to dirac

How to make a new set's cards playable by the bot (myr). Written while adding Modern Horizons 3 (MH3), exp 179 in
`experiments/`. A card is playable only when it is **supported**: kgen lowers it, it is not refused by name, and it has
**evidence**, clean lockstep games against gorge (see [support.md](support.md) and [verification.md](verification.md)).
So adding a set is three loops: get its cards lowered, get them played in lockstep, and fix or refuse what diverges.

## 0. Where the set stands

```sh
grep '^| MH3 ' dirac/docs/support.md          # cards, lowered, refused, unverified, supported
```

If the set has no row, add its list first (step 1). `lowered` minus `refused` minus `unverified` is `supported`.

## 1. The card list

`dirac/cardset/setlists/<SET>.txt`, one name per line, from gorge-compliance's XMage manifest (the command is in
[setlists/README.md](../cardset/setlists/README.md)). Drop names the corpus lacks and note them in that README.

## 2. Make it an evidence pool

Add the code to `dirac/cardset/standard.txt` (sorted). This makes `std-<set>`, a synthetic pool dealt from the list,
and takes the set's cards out of the `tail-NN` catch-all pools. Then:

- `make dirac-tables` (the table key changes with the list).
- Tests that count the lists: `TestStdSetsFlag`, `TestSynthListsAreDerivedAndFrontNamed` (bump the count), and the
  support page's extra-list rows (`supportDraftLists` in `dirac/kgen/support_test.go`: take the set out if it was
  there). Regenerate the page: `DIRAC_UPDATE_SUPPORT=1 go test -run TestSupportDocIsCurrent ./dirac/kgen`.
- Oracle regression tests whose recorded games dealt the set's cards from a `tail-NN` pool now find those cards
  missing from it. `reproSet` (`dirac/oracle/printed_delve_test.go`) falls back to a table of the recording's own
  cards; a test that names a tail pool itself (`cardsettest.Synth(t, "tail-25")`) needs the same change by hand.
  Run `go test ./dirac/oracle/` to find them.
- `kgen -card-list` on the list, or `std-<set>.coverage.md` under `.cards/kernel-synth-tables/<key>/`, lists every
  card kgen refuses and why: that is the lowering backlog (step 5).

## 3. Smoke, then the evidence run (through the queue)

A smoke is a few seconds and is not a job:

```sh
go build -trimpath -o bin/kfuzz ./dirac/oracle/cmd/kfuzz
bin/kfuzz -synth std-mh3 -first-pair 0 -pairs 40 -seed 1 -keep-going -surface autopay -shrink 0 -workers 2
```

The full run is the evidence bar every set meets (1,500 pairs x surfaces autopay/full x mulligans 0/1, seed 1). It
is a job: queue it, pinned to a prebuilt kfuzz so later commits don't change what it plays:

```sh
cp bin/kfuzz ../organic/runs/<exp>/kfuzz-<commit>
# QUEUE.json job command (cwd: the top folder):
cd gorge-organic && KFUZZ=../organic/runs/<exp>/kfuzz-<commit> POOLS=std-mh3 bash scripts/dirac-evidence.sh ../organic/runs/<exp>/ev1
```

`WORKERS` defaults to the queue's `CORES`. MH3: 4,784 games in about 15 minutes on 4 cores. Exit 1 means some game
diverged; that is the result, not a crash.

## 4. Triage and fix

```sh
python3 scripts/dirac-addset-triage.py ../organic/runs/<exp>/ev1 --pool std-mh3
```

It ranks the cards named first in bad games (with a repro to start from), the refused-pair reasons by pairs lost,
and the reach statuses. Work from the top. For each card:

1. Replay: `bin/kfuzz -synth std-mh3 -repro <run>.repros/divergent-pairN.repro.json -surface <surface> -events 30`
   prints gorge's last events and the board (`grep -E '^\s+bf'`) and the first differing field.
2. Read the card's script (`.cards/cardsfolder/<letter>/<name>.txt`) and the cards on the board: the named card is
   often the victim (the cause is another card it met).
3. Decide what gorge does (gorge is the reference, even where it is debatable) and change dirac to match. A
   temporary `println` in gorge or dirac, built into a scratch kfuzz and reverted, is the fastest way to see a value.
4. Check: every repro of that card passes, `kfuzz -kernel fdn` and `-kernel blb` (300 pairs) stay clean, and the
   unit tests near the change (`go test ./dirac ./dirac/oracle -run <Mechanic>`). The whole `dirac/oracle` package
   takes over an hour; before committing run its sentinels (`dirac/oracle/testdata/sentinels.txt`) plus the
   mechanic's tests, and `go test ./dirac ./dirac/cardset ./dirac/kgen`.
5. Commit one fix per commit, naming the card and the experiment.

When a fix is too big for now, refuse the card by name (`kgen -refuse "<name>" -class lockstep -why "<what differs>"
-repro std-mh3:<surface>:<pair>:random:<mulligans>`) and list it in the set's report as a gap, so it is visible and
comes back later. Say what was seen, not a guess at the cause. `-refuse` also drops the card from the evidence lists.

Re-queue the evidence run after a batch of fixes; then `scripts/dirac-first-refusals.py evidence <out>` writes the
evidence lists and `support.md` is regenerated (step 2).

## 5. Lowering gaps

The coverage report's refusals group into shared mechanics (Emerge, Annihilator, transformed planeswalker sides,
Adamant, Manifest, Umbra armor, ...). Do a mechanic when it unlocks several cards in this set or later ones;
`kgen -census-std -sets MH3` ranks refusal classes by how many cards they carry. A double-faced card whose back face
is refused shows as `token face:<name>#1 | token refused` followed by the back face's own refusals; each back face
usually has its own gap, not a shared one (MH3's flip-walkers: Sorin's "other than that creature" filter, Grist's
graveyard copy, Ral's may-play effect).

`kgen -card-list <file> -lir` lowers just the cards in a file and prints each one's IR and refusals: the quickest
check after a lowering change.

### A new mechanic, end to end (Emerge, exp 179)

Find the closest mechanic the kernel already has and copy its shape. Emerge copied Offering (a cast that sacrifices
a permanent and is reduced by it):

1. gorge first: read its implementation (`engine/rules/emerge.go`, the hand walk in `legal_walk_hand.go`, where the
   reduction is applied) and note every gate: timing, which candidates may be sacrificed, how the reduction is
   computed (Emerge: generic only, by mana value; Offering: symbol by symbol), and which surfaces price it (gorge's
   planner has no Emerge arm, so under the oracle's surfaces it is offered only when floating mana pays).
2. kgen: a lowering for the keyword (`dirac/kgen/lower_emerge.go`) that refuses every shape gorge does not model the
   same way (Crabomination's "emerge from artifact", which gorge reads as a creature sacrifice), a refusal of
   combinations with other cost routes, a `CardDef` field (`dirac/kop/table.go`) written in `build.go`, and the field
   in the `-lir` dump so the evidence key changes with it.
3. Kernel: one file (`dirac/kw_emerge.go`) with the offer, the sacrifice choice and the cost, wired at the same
   points the copied mechanic uses (`legal.go`, `kw_casualty.go`, `cast.go`), behind a `newGenUse` bit so tables
   without the keyword pay nothing.
4. Oracle: map gorge's cast-mode name to the kernel's action (`dirac/oracle/gorge.go`) and list the keyword in the
   projection's keyword table (`dirac/oracle/projchars.go`), or every game with the card fails on the board
   comparison ("has no kernel bit").
5. Prove it: a fixture pool (`dirac/cardset/pools/fixtures/<name>/cards.txt`, then `make dirac-tables`) and a
   lockstep test with a probe policy that takes the new option whenever gorge offers it and counts the casts, plus
   a mutation test that turns the new rule off (`DebugEmergeNoReduce`) and must diverge
   (`dirac/oracle/sets_emerge_lowers_test.go`). Random games rarely take an option like this, so a clean random run
   proves little on its own.
6. Cards from other sets with the mechanic live in `tail-NN` pools. `cardset.TailBucketOf(name)` gives a card's
   pool, and `kfuzz -synth tail-NN -focus <file>` deals games around it (the focus card must be in the `-synth`
   pool).

## 6. Report

Coverage milestones (supported / cards) go in the experiment report and to the coordinator.

## MH3 log

| date | step | supported | note |
|---|---|---:|---|
| 2026-12-14 | before | 230 / 308 | MH3 cards evidenced only from tail pools |
| 2026-12-14 | std-mh3 run 1 | reach 232-238 evidence of 303 names | 4.2% of 4,784 games diverged; Disruptor Flute refuses 1,128 pairs |
| 2026-12-14 | fixes | | combat lifelink before a shield counter (Envoy of the Ancestors), bestowed Aura entry counters (Branching Evolution + Nyxborn Hydra), Count$Kicked on a cast trigger (Depth Defiler) |
| 2026-12-15 | fixes | | two granting copies each own a once-per-turn grant (Cursed Wombat); a name chosen for a card played from hand or graveyard (Disruptor Flute, except double-faced names) |
| 2026-12-15 | lowering | MH3 lowered 250 -> 253 of 308 | Emerge (Twisted Riddlekeeper, and 10 Emerge cards from older sets), Sorin's back face, Idol of False Gods' granted annihilator, Signature Slam; Phyrexian Tower refused by name |

Known gaps: Disruptor Flute and other "choose a card name" cards cannot yet name a double-faced card (about 58 of
1,500 pairs refused); Phyrexian Tower's sacrifice mana (refused by name: with it on the board the kernel offered
kicked Depth Defiler and Twisted Riddlekeeper where gorge did not); Emerge from artifact (Crabomination); Herigast's
"each creature spell you cast has emerge"; Ulamog, the Defiler's annihilator X (gorge does not model it either); the
back faces of Grist and Ral.
