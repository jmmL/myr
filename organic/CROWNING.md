# After a crown match: the steps

Rehearsed on 30 December 2026 with 355's network standing in as the new bot. Written for 355 against c1; `NEW` is the name given on crowning (the next
of the c line), `NNN` its experiment, `OLD` the bot it beat. The rules are in [PROTOCOL.md](../experiments/PROTOCOL.md) ("Crowning", "One bot for both crowns").

## The verdict

`tools/queue verdicts NAME` or the read job's log. In a result file `ci95` is the range **the rule decides on** (2.797 standard errors at the first look
of two, 1.977 at the second), not the 95% range, which is 1.96 × `se`. Give both, labelled. Reads made from 30 December's code on print both.

## It won: one pull request

1. **Bot file.** Copy the candidate's file to `organic/bots/NEW.json`; change `name` and `_doc` only. Then
   `match_sets.py resolve --bot organic/bots/NEW.json --write`.
2. **`organic/bots/current.json`:** `bot`, `file`, `experiment`, `since` on both sets, and `engine`. Leave `play` and `battlesphere` as they are until a
   Battlesphere release names the new bot: its test compares the label there.
3. **Backup:** the network's `.pt` under `organic/bots/` (`git add -f`, `.pt` is ignored; 355's average is `shared/355/avg5-pt/avg5.pt`, 28f8edb0...) and a row in `organic/bots/crowned/README.md`.
4. **`CROWNS` in `organic/ladder_sets.py`:** `"NEW": (its .orgw, its .pt)`, for the next ladder.
5. **`organic/matches/crown-template.json`:** `NEW`'s file as `new` and as `old` on both sets, new seeds, and its `_doc`.
6. **Words:** `python3 tools/docs_check.py --write` does the marked blocks. By hand: `CROWNED_BOT.md` ("## Current:" and the table; the old bot
   moves to "Previous"), `AGENTS.md` ("current crown"), a row in `docs/rules-history.md`, `docs/mtg-fundamentals.md`, and `ONLY=a7,OLD` in PROTOCOL.md
   (twice) becomes `ONLY=a7,NEW`. `docs_check.py` doesn't see these: `play/README.md` ("not yet matched with it, so c1 stays the champion"), `RESTORE.md`
   (which bots are in use) and the match's notice in `experiments/COORDINATION.md`.
7. **Raw ladder** against a7 and the bot before (`ONLY=a7,OLD BOT=organic/bots/NEW.json EXP_ID=... bash organic/run_sets.sh ladder`), registered with
   `tools/exp new`; its `anchor_rows.tsv` goes to the end of `experiments/ANCHOR_LADDER.tsv`. Play it on the main branch of that hour (the test decks change); about 6 minutes on 4 cloud cores. It needs a7's `.pt` and
   the bottom rule (below). On the Mac set `ORGANIC_LIB`: the default there is an old library.
8. **Checks:** `tools/docs_check.py`, `tools/repo_check.py`, and the tests of match_sets, formats, ladder_sets, writeup, autopilot, bids and
   `play/test_battlesphere.py`.
9. **Report** of NNN and its row in `experiments/INDEX.tsv`; tell the Battlesphere thread.

What then happens by itself: waiting jobs whose `target_bot` is OLD are held for a decision, not closed (once the Mac has the commit).
`organic/c1studies` stops with "rebase the studies on the current champion" when the champion isn't c1.

## It didn't win

`current.json`, the template and the ladder stay as they are. Write the result in NNN's report and its INDEX row. Whether Battlesphere goes on
playing the candidate is decided separately.

## Files the ladder needs that aren't on the main branch

| File | From |
|---|---|
| a7: `organic/runs/170-retrain-corrected/pick/final.pt` | branch `top/claude/nets-1223`, `nets/a8-final.pt` |
| `organic/runs/200-mulligan/bottom_fit/bottom_rule.json` | same branch, `nets/a9-bottom_rule.json` |

Known gap: the ladder's scores by deck colour are skipped (`KeyError`), because the table of colours lacks the decks of the complete lists. The scores
themselves and those by speed are not affected.
