# Known failures of the engine check

The check compares an engine with its base, so once a failure is merged it is listed under "already broken on the base".
This file says what each one is, so that nobody reads those lines as new, or an earlier FAIL as a pass.

## Third joined merge: swap 1, speed batch, Foundations fixes, payment solver off (28 December 2026, gorge 257e718885, merged as f3edc01445, seed 926722183)

The verdict was PASS: 0 new against 4da3b03aed. Already on the base:

| Failure | What it is | State |
|---|---|---|
| `std-fdn` full, pair 160 | At decision 678 Eaten Alive is on the stack in gorge and in hand in dirac. Foundations; not traced. Recording: shared/mh3-missing/full-run-merge3/ | open |
| `std-mkm` full, pair 113 | At decision 292 one mana in the pool is white in dirac and green in gorge. Not MH3 or Foundations; not traced. Recording in the same folder. | open |
| `std-otj` full 8 games, autopay 7 | They ran out of room. | limit |

## Second joined merge of MH3 engine fixes (28 December 2026, gorge ff0196c7e3, merged as 844096ac11, seed 403271022)

The verdict was PASS: 0 new against b4834efedf. Already on the base: `std-mkm` full, pair 46 (at decision 652 the two engines
have a different number of things on the stack; not MH3 or Foundations, not traced).

## First joined merge of MH3 engine fixes (27 December 2026, gorge 580e5418c5, merged as 6519b15bd1, seed 632833143)

The verdict was FAIL: 1 new game, in both payment modes. It was accepted for this merge and passed on to the second joined merge:

| Failure | What it is | State |
|---|---|---|
| `mh3` real decks pair 173, full and autopay | A player is at -1 life while Faithful Watchdog, with Dog Umbra and Lion Umbra, would be destroyed. gorge still asks which umbra to use, dirac ends the game. The winner is the same. | open, second joined merge |

Already on the base: `mh3` real decks pair 428, both modes (the triggers of Marionette Apprentice and Nadier's Nightblade
go on the stack in another order), and `std-otj` full, 8 games that ran out of room.

## Merge of the last 28 MH3 cards (26 December 2026, gorge 8a874722e7, seed 1107759463)

The verdict was FAIL: 10 new, 3 already on the base. The coordinator accepted the ten, each traced:

| Failure | What it is | State |
|---|---|---|
| Argentum `arena-of-glory`: `exert-expires-although-already-untapped`, `exert-mana-gives-haste`, `exerted-stays-tapped-for-one-untap-step`, `exerted-twice-still-one-untap-step`, `plain-mana-gives-no-haste` | The replay tool has no action for "tap this land for mana" on its own. gorge passes all five. | limit of the tool |
| Argentum `barbarian-ring`: `red-mana-costs-one-life` | The same. | limit of the tool |
| `std-mh3` full, pair 975 | At 1 life both engines offer a cast with a Phyrexian cost that only a painful source can pay; gorge pays and the player dies, dirac takes the cast back. Older than the merge: Dismember does it on be06982af2. | open, payment work |
| `std-mh3` full, pair 990 | gorge: a creature that amass gave a type keeps it after it dies and returns (CR 400.7). Older than the merge. | open, rules work |
| `std-mh3` autopay, pair 860 | gorge hides a legal K'rrik cast that needs Phyrexian Tower's sacrifice at 1 life. dirac offers it. | open, payment work |
| `std-mh3` autopay, pair 468 | Two triggers from a Phyrexian Tower sacrifice go on the stack in another order. Both orders are legal. | open, low value |

Already on the base: `std-mkm` pair 43 (Kylox exiles one card more in dirac, not traced) and `mh3` real decks pair 477,
in both payment modes (a flashback cast one engine reverses).
