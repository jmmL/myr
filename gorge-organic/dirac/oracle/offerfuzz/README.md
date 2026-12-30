# offerfuzz: is every offered play one that can be carried out?

Needs no second engine. Games start from strange boards; at every decision every
option is tried on a copy. A play must not panic, stop the game, or be taken
back, and a copy must pose the game's question again (the search does that).

| To do this | Run (from the repository root, after `make fetch-cards compile-cards`) |
|---|---|
| See which saved faults still happen | `go run ./dirac/oracle/cmd/offerfuzz -replay dirac/oracle/offerfuzz/testdata/faults.jsonl` |
| Test one (exit 1 while it fails) | add `-only herigast-stops-game` |
| The short check | `go test ./dirac/oracle/offerfuzz` (about 20 s) |
| A long hunt | `go run ./dirac/oracle/cmd/offerfuzz -cards dirac/oracle/offerfuzz/cards-mh3.txt,dirac/oracle/offerfuzz/cards-fdn.txt -enablers dirac/oracle/offerfuzz/enablers.txt -groups 600 -seed 2 -out found.jsonl` (about 7 min a core) |
| Cut found boards down | `-replay found.jsonl -shrink small.jsonl` |

When a fault is fixed, delete its line in `testdata/known.txt`.

Boards are played on the settings of c1 (`all`) and of a person in
Battlesphere (`person`) only.

Besides plays that fail, each decision of the game's own line is checked:

| Check | Fails when |
|---|---|
| `broken` | at priority: a trigger waits, a player plays on at no life, a dead creature stays, a card is in no zone, two legends, a lone blocker of a menace attacker |
| `illegal` | offered: a tapped or defender attacker, a tapped blocker, a ground blocker of a flyer, a shroud or hexproof target |
| `missing` | a creature in hand that untapped basics pay for is not offered |
| `rule` | a play pays more life than the player has (CR 119.4) |

Not covered: combat damage and most other results of a play that goes through;
missing plays other than plain creatures; protection; payments asked while
something resolves that are accepted and then not made; an activation taken back
after its lands were tapped; a hang inside the engine (go test stops it after 10
minutes without naming the board); and more than two players.
