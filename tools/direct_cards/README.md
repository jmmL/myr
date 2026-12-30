# Card tests on dirac, in the bot's exact settings

Plays all our card tests on dirac alone, set up as it is when the current bot trains and plays, and compares the result with what each test
expects from the card's text and the rules. gorge has no part in the game. The older replay (`tools/mh3text/check.py`) plays gorge and lets dirac
follow it in gorge's settings, so it can't see a fault that only the bot's settings show, nor one both engines share in how the replay is led.

    python3 tools/engine_cards.py gorge-organic                      # card tables, after every engine checkout
    python3 tools/direct_cards/direct.py gorge-organic               # 15 s on 4 cores, a minute the first time
    python3 tools/direct_cards/direct.py gorge-organic --breaks       # also break the engine 21 ways and count who notices, 12 min

It passes only when every test does what `known.tsv` says: a new failure, a new note, a listed test that says something else, and a test that is gone all fail the run.
`--update WHY` rewrites the list; read each new line and give it its own reason.

**Settings.** `BotConfig` in `gotools/oracle_direct.go` copies `organic/env.go` (`dirac.PlayConfig`, the fixed trample split, fees paid from a whole
plan) and c1's `all_options` and `keep_hand` for both seats. The script stops if `c1.json`
has a setting it doesn't know, or if the lines of `env.go` that set the engine differ from `env-settings.txt`. One thing differs: forced
choices are asked as well (`NoElide`), so that a test can stop at each priority.

**How it runs.** The Go files in `gotools/` are laid over the engine by the compiler (`go build -overlay`), so the engine folder stays untouched. They
share gorge's reading of a test's words (which card, option or mode a step names) and none of its rules.

**Does it notice?** `breaks.tsv` breaks the engine 21 ways. On 82f1426b19 (30 Dec 2026) all 21 are noticed, by 1 to 188 tests. That is not a catch rate
for faults in general: on the first try 16 of 20 were noticed, and the tests in `tests/` for the other four (and for the trample split of a deathtouch
creature, and which lands a payment leaves) were written because of the breaks.

`wrong/` holds tests that expect something false; the run breaks if one of them passes.

**Verdicts.** `pass`; `wrong` (another result); `not-offered` (the bot has no such play or answer); `not-asked` (right result, but a choice of the test
was never asked); `stopped` (the engine gave up or crashed); `refused` (dirac doesn't play a helper card); `cant` (this runner can't do or read it).

**What a pass leaves open.**
- Payments are made for the bot, so a test's answers about which land to tap are dropped, and the 131 tests of a mana ability on its own are `cant`.
- dirac keeps only the subtypes that a card of the two decks prints or reads. A type it doesn't keep is a note on the result, not a failure.
- A play that must not be offered yet is judged with the seat's other lands tapped when it is on offer: the test counts floating mana, the menu lands
  too. Such a pass has a note (11 tests).
- A cost that is too high can hide when an untapped land pays the difference: only the floating mana is checked by the test.
- `-log -only NAME` on the runner prints every question and answer of a test.
