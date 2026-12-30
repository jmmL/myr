# Training deck lists
**`bo1-dec27/` is the current list of both sets (every draftable card, all decks run 355 trained on). Loaders refuse a list or old pool that lacks draftable cards unless OLD_DECKS names it.**
`bo1-dec25/` (incomplete on MH3): every 17Lands Premier Draft deck of Foundations and MH3 that the engine plays (library of exps 334, 337 and 308, tree ba96f435ef),
built on 25 Dec 2026 by `organic/deck_lists.py`; what is in it and how it is split: that file's head. Numbers: the two report files.
`python organic/deck_lists.py check --lists organic/pools/bo1-dec25` must pass before a run trains on it. After a batch of new engine cards,
build into a new folder; don't overwrite one a run has used.
`python organic/deck_lists.py compare --old organic/pools/bo1-dec25 --new FOLDER` says what the new build added and lost, and why.
Draw a sample for the trainer with `organic/draw_decks.py` (exp 339; merged separately).
`bo1-dec26-trial/mh3.tsv.gz`: every 17Lands Premier Draft deck of MH3 (163,459) with all 326 cards, built on 26 Dec 2026. `tools/engine_check.py`,
`tools/engine_try.py` and `tools/rules_checks/board_gate.py` draw from it, so don't overwrite it. The engine check fails if a card in
`organic/boosters` is in no deck of its list: point `REAL_LISTS` there at a newer one.
`bo1-blb-dec26/blb.all.tsv.gz`: every 17Lands Premier Draft deck of Bloomburrow (BLB), **including decks the engine can't play**, so
no run may train on it. Built on 26 Dec 2026 with `build --set BLB --all-decks` (library of gorge arena-next be06982af2), split by
draft into train and held like the other sets. Its report has `playable_today` and `missing_cards`. Every card that is playable but
refused in some deck: Thornvault Forager in one game with Baylen, the Haymaker; Clement, the Worrywort; Helga, Skittish Seer; or Three
Tree City. Once BLB's cards are in, build a training list without `--all-decks` into a new folder.
Decks: 17Lands public data, CC BY 4.0, through huggingface TrevorJS/17lands-corpus @766a56bb.
