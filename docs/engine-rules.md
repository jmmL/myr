# Rules for engine and card work

Moved from AGENTS.md §3 on 26 Dec 2026; the testing rules were changed on 27 Dec 2026. Commands run from the top folder unless they say otherwise.

- **An engine merge needs a passing engine check, MH3 included (25 Dec 2026).** `python3 tools/engine_check.py gorge-organic` once, on the exact commit to be merged, with `--all` for a joined merge (add `--base COMMIT` if it is already on the base branch)
  (about 10 minutes on 4 cores): build, unit tests, rules scenarios, and random games on synthetic pools and real draft decks of MH3 and Foundations, dirac
  against gorge. It must end in PASS. A failure counts as already broken only if it happens the same way on the base (`--base`, default: where the work
  left `top/main`); report those too. Put the result line, with its seed, in the hand-off. `--all` adds the recorded-game replays and
  `ci-sentinels.sh`. A pass means the change broke nothing these games and tests reach, not that new cards are right: give each new ability a scenario written
  from its printed text.
- **A card or rules fix gets a claim (26 Dec 2026).** `tools/preme/claims.json` holds what cards must do, written from the card and the rules before
  looking at an engine, with a case where the rule applies and one where it must not. `engine_check.py` plays them; by itself:
  `python3 tools/card_behaviour.py GORGE --base BASE_TREE` (both with card data; about 5 minutes). Gorge and dirac agreeing proves nothing by itself: a claim is
  verified only when every assertion passes. A failing assertion must name its open issue and fail the same way on the base; take the issue out when it is
  fixed. If a scenario changed, read it again before updating its digest. This takes longer than the 10 minutes it used to (engine/rules alone adds about 12): engine_check also runs gorge's own tests of the engine packages the change touches.
- **Time a rules change that touches a hot path; count plays after a card batch (26 Dec 2026, exp 349).** `organic/engine_cost.py` times the engine just
  before the change against the one with it (about 30 minutes on 4 free cores). A 5% loss of throughput or a 10% longer 95th percentile asks for a look, not a veto.
  `organic/offer_counts.py` counts which legal plays a bot is offered, picks and completes.
- **Collect what is known about a card before coding it (26 Dec 2026).** `python3 tools/card_spec.py packet --gorge GORGE --set CODE CARD...` prints
  its Forge script's place, card text and official rulings, the rules changes that came with the set, XMage's tests of the card, what two parsers
  of the printed text (oracle-grammar, mtgish) say against the script, our claims and scenarios, and any correction we make to its script. Read it
  first, and write the expected result before coding. A source it could not reach is marked **NOT FETCHED**. Never commit Forge scripts.
  `python3 tools/card_readings.py GORGE CARD...` runs the parser check alone: it looks for a missing "your" on a graveyard or library, a trigger
  zone the text doesn't have, "exactly N" for "N or more", and a wrong emerge restriction. A finding means read the card again, not that the script is wrong.
  `python3 tools/card_spec.py audit GORGE --base REF` reads a change for habits that have broken card code before (card text matching, one-card
  lowering files, bits borrowed from another field, stand-ins with no entry); `engine_check.py` runs it, and only a kgen line that compares
  `SpellDescription` fails, the rest are notes. It reads line by line, so it misses roundabout versions. Every declared stand-in has a line in
  `tools/known_approximations.tsv`; `python3 tools/card_spec.py approximations GORGE` checks the whole tree. Claims for a card go in with the card, not before.
- **Small tests in a thread, the big checks once on the joined merge (since 27 Dec 2026; replaces the 199 tests and 7,100 recorded games before every hand-over).**
  - *While working on the engine:* write the exact position as a small board from the printed text (a scenario, or "is this play on the menu?"; format:
    `tools/mh3text/kit/GUIDE.md`) and run `python3 tools/engine_try.py boards GORGE FILE...`: both engines, failing before the fix and passing after. One build
    after an edit (about 25 s) serves any number of boards; a Go test costs 35 to 60 s of compiling each time. Add the finished board to the engine's suite
    (`dirac/oracle/testdata/scenbridge/scenarios`) or to `tools/mh3text`. Write a Go test only for what a board can't show.
  - *One Go test while working:* `python3 tools/engine_try.py test GORGE ./dirac -run 'TestName' -v` in place of `go test ./dirac -run ...`: 12 s after an edit
    instead of 38 (`./engine/rules` 11 instead of 56, `./dirac/oracle` 27 instead of 56), because it compiles only the test files that test needs. It has no vet and can't
    see that another test file no longer compiles, so it isn't evidence for the hand-over; the next command is.
  - *One random game while working:* `python3 tools/engine_try.py kfuzz GORGE -synth std-mh3 -repro FILE` in place of building kfuzz by hand (16 s after an edit, not 24).
    FILE is looked up from GORGE; the flags for the card pool are the recording's own (`-synth`, `-kernel`, `-set`), and kfuzz names them if they are wrong. Its games run about 1.3 times slower, so build kfuzz as usual for long runs.
  - *Before hand-off, once:* `python3 tools/engine_try.py change GORGE --handoff [--card NAME]`. It runs all our boards, the tests in and beside the changed
    files, the recorded games whose decks hold a touched card, random games with those cards, all of `./dirac`, `TestSetHeads`, the quick static tests and the
    standing tests below. For a mechanic, name a few of its cards with `--card`; on a joined branch give `--base` the commit your fix started from. The affected engine and rules
    tests that it doesn't list are yours to run, once. Unless tests of `engine/rules` are picked or changed, that package's other test files are only type-checked and vetted. Don't repeat any of it after a tiny edit: run the board again. A new question to the player or a new deck refusal must
    come with the change that lets older recordings replay.
  - *Old failures:* the command tries a failure once on the base commit and remembers the answer for every thread (`engine_try.py known GORGE` lists them), so
    don't prove one old by hand. A failure that was already there before your change still gets reported, not ignored.
  - *A fault that got past the checks:* the change that fixes it adds a board to the suite, or one line with its Go test to `tools/engine_try_always.txt`. Both
    then run for every change. Only tests that take a few seconds.
  - *Never in a single-fix thread:* all of `./dirac/oracle`, all recorded games, or `engine_check.py`. The engine refuses the first two unless
    `DIRAC_ORACLE_WHOLE=1` asks for them (once `organic/patches/oracle-guard` is merged).
  - *Once per joined merge, on the exact commit to be merged:* `DIRAC_ORACLE_WHOLE=1 python3 tools/engine_check.py GORGE --all` (the engine check,
    `ci-sentinels.sh` and `replays.sh quick`).
  - *Review:* about 15 minutes, by reading the code and trying small boards. A change to both engines also gets a small random-board comparison.
  - *Once, before an engine is adopted for a bot or used for training:* the full set, on the exact commit that will be built:
    `export DIRAC_ORACLE_WHOLE=1; for i in 0 1 2 3; do bash scripts/ci-oracle-shard.sh $i 4 -timeout 5h > /tmp/oracle-$i.log 2>&1 & done; wait`. Record the commit and
    the failures in the engine's hand-off. `ci-sentinels.sh` can miss things, so it never stands in for this run.
  - The rules, Go and Python tests elsewhere are unchanged.
- **Card data for an engine checkout in the cloud:** `python3 tools/engine_cards.py PATH_TO_GORGE` in place of `make fetch-cards compile-cards
  dirac-tables`. It unpacks a ready-made copy only if the card scripts, Go version and compiler sources all match, and otherwise rebuilds.
  The copies stay in the project's shared folder: never put them in a public repo.
