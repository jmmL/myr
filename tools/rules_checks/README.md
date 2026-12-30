# Rules checks for whole engines and whole sets

Slower checks than `tools/engine_check.py`, for an engine about to be used for training. Each takes ENGINE, the engine folder `gorge-organic` of this repository.
The write-up of all our testing, for reviewers, is `docs/testing-for-review.md`; the results behind it are in `experiments/notes/rules-testing/`.

    python3 tools/engine_cards.py gorge-organic      # card tables: fetches the card scripts and compiles them. Go 1.27.5

| Command | Question | Time on 4 cores |
|---|---|---|
| `python3 tools/direct_cards/direct.py ENGINE` | Does every card test come out as the card text says, on dirac alone in the bot's settings? | 15 s, a minute the first time |
| `python3 tools/rules_checks/board_gate.py ENGINE [--quick]` | Is a random MH3 board faulty that was sound on the last accepted engine? | 14 to 22 min; quick 75 s |
| `python3 tools/rules_checks/small_boards.py ENGINE [--three]` | On every tiny MH3 board, is each payable play offered and each payment legal? | 3 min; three 11 min |
| `python3 tools/rules_checks/ability_removal.py check ENGINE LINES.tsv SCENBRIDGE OUT.tsv FOLDER...` | Does a test fail when a printed ability is taken off the card? | MH3 100 s, FDN 60 s |
| `python3 tools/rules_checks/long_tests.py ENGINE [--part I/K]` | Do the 4,436 long tests of `dirac/oracle` fail only where they failed before? | 3.5 to 5.5 h |
| `python3 dirac/support/finalgames/finalgames.py OUT ...` (in ENGINE) | Do both engines agree at every decision of 23,000 games? | about 100 min |

Ability removal in full, from the top folder, with `go build -o /tmp/scenbridge ./dirac/oracle/cmd/scenbridge` and `go build -o bin/forgec ./cmd/forgec` done in ENGINE:

    S=ENGINE/dirac/oracle/testdata/scenbridge/scenarios; T=tools/rules_checks
    python3 $T/ability_removal.py check ENGINE $T/abilities_mh3.tsv /tmp/scenbridge /tmp/mh3.tsv tools/mh3text tools/argentum/scenarios $S
    python3 $T/ability_removal.py check ENGINE $T/abilities_fdn.tsv /tmp/scenbridge /tmp/fdn.tsv tools/fdntext/scenarios $S

It exits 1 while any ability is unproved: 11 of MH3's and 9 of FDN's on 30 Dec 2026, some because dirac refuses the changed card. The 23,000 games, from ENGINE:

    export GORGE_CARDS=$PWD/.cards; TOP=PATH_TO_THIS_CHECKOUT
    python3 dirac/support/finalgames/finalgames.py /tmp/final --lists $TOP/organic/pools/bo1-dec26-trial --cards $TOP/organic/boosters/MH3.tsv \
        --seed N --net $TOP/organic/bots/345/avg5.orgw --accept-legal-payments

`board_gate/` holds the results of engine f3edc01445 (28 Dec 2026) that the gate compares with. Another version of `boardfuzz` or of the card list deals
other boards, and then the comparison means nothing: make the stored results again on the old engine with the new tool.
`long_tests.tsv` was measured on 31dfb734c8 (30 Dec 2026). Without a deck pool in ENGINE some long tests skip (`dirac/oracle/testdata/poolskips.txt`).
Only whole tests are compared: a new failing or skipped subtest inside a test that already failed isn't reported, so read those logs.
