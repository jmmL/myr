# Battlesphere (`play/`)

<!-- current-bots:start (written by tools/docs_check.py) -->
**Bots in use:**

- Foundations: **c2** (`organic/bots/c2.json`, exp 355, since 2026-12-30; Battlesphere plays 355, `355-po`)
- MH3: **c2** (`organic/bots/c2.json`, exp 355, since 2026-12-30; Battlesphere plays 355, `mh3-355-po`)
- Engine: dirac. c2 needs an engine that plays every card (963 card rows): dd6b6d05ca or later. Against c1 on such an engine use c1w.
<!-- current-bots:end -->

Battlesphere was called "the arena" until 24 Dec 2026. File, script, job and branch names still say `arena`.

Play Magic: The Gathering in your browser against bots trained in this repository (dirac `gym/` checkpoints, DraftZero `local-e1` checkpoints, built-in `gorge` search & heuristic bots) as well as external `.dzgw` or SpellBench v2 agents.

## Quick Start

```bash
./play/play.sh
```

Then open **http://127.0.0.1:8080** in your browser. Click **Play vs Bot**, pick a bot policy and deck (or leave decks blank to deal randomly from that bot's pool), and play!

> **Note:** Neural network bots (`gym-*`, `dz-e1`, `az-fdn-nonet`) play on the **128 FDN Limited decks** (`gorge-up/dirac/testdata/bench/fdn`) they were trained on, so select one of those decks (or leave the deck selector blank) when playing against them. Built-in bots (`bot`, `lethal-pressure`, `forge-heuristic`, `az-redeal`, `sb-tactical` on bot tables) play on the general constructed/commander decks (`gorge-up/testkit/testutil/decks`).

## Included Bots

`play.sh` automatically discovers the newest `.dzgw` checkpoints on disk:

- `gym-baseline`: Latest `runs/gym/baseline-3h/gens/g*/model.dzgw` + 1,600-sim closed-list MCTS (`cpuct=0.5`,
  `topk=6`), about 0.3 s per move. 1,600 is the highest budget shown to add strength (exp 048).
- `gym-baseline-100`: The same checkpoint at 100 sims, the budget used in training and most gates.
- `gym-baseline-raw`: Same checkpoint playing its **raw policy network prior** (`prior_only=true`, no MCTS search) so you can feel what the neural net does on its own vs. with tree search.
- `gym-short`: Latest `runs/gym/short-1h/gens/g*/model.dzgw` + 100-sim MCTS.
- `dz-e1`: Latest DraftZero `runs/local-e1/versions/player/v*/model.dzgw` + 100-sim MCTS (`cpuct=0.25`, `topk=6`).
- `az-fdn-nonet`: Generation-0 MCTS baseline (100 sims, heuristic leaf, no network) on the exact same FDN pool.
- Built-in `gorge` policies: `bot`, `lethal-pressure`, `forge-heuristic`, `az-redeal`, `az-redeal-maxn`, `cast-profile`, `sb-search-*`, etc.

## Two versions, one codebase

Battlesphere runs as a server on the Mac (`play-aline.sh`, port 8081) and as a web page that works offline
(https://jmml.github.io/battlesphere/, `webapp/`), where the same server and bots run inside the browser. Both are built from:

| What | Where | Change it by |
|---|---|---|
| Rules, search, game server and page | one commit, named in `battlesphere.json` (`engine`): its folder `gorge-organic/`, or the whole tree for a commit of an old `gorge/` branch | committing to `gorge-organic/` on `top/main`, then naming the new commit |
| Bots in use, one per card set, and the server's rule flags | `battlesphere.json` | editing it (and `organic/bots/current.json`) |
| Lobby decks | `decks-aline/` | `make_arena_decks.py` (Foundations) or `make_mh3_decks.py` (MH3), then `ROUNDS=12 play/battlesphere.sh decks` |

Until its first release from `top/main`, `battlesphere.json` names a commit of the old branch `gorge/claude/battlesphere-live`: the public site's engine. That branch
came into `gorge-organic/` with the join; nothing more goes to it.

To make a change: commit it in `gorge-organic/` or edit `battlesphere.json`, run `play/battlesphere.sh all`, read the diff it leaves in the
public site's clone and push that, then update the Mac (`play/switch-arena.sh next`, with `wt-arena-next` at the same commit, its
card tables made (`make dirac-tables`) and nobody playing; it builds the page too). `play/battlesphere.sh check` fails when the two versions drift apart; `status` shows what is published.
Never patch the engine or the page for one version only.

**The bot that was measured is the bot that plays** (`parity/`). One game a card set of the bot against itself, recorded with the evaluator
(`parity/record.py`, exact arithmetic), is played again by the game server with the bots as each version loads them: the opening, a
saved game that goes on at an attack, and saved games that show the switches of the bot's seat. Every menu, every choice and the
number of positions each search looked at must be the evaluator's. `build` runs it natively (`aline/parity_test.go`), `test` in the
browser (`webapp/test/parity.js`). After a change of engine, bot or one of those decks it may fail rightly: then record again, and
`PARITY=mark ORGANIC_GONET=cloop` with that test sets what is compared, once the whole game agrees. `PARITY=full` compares whole games.
What the evaluator's side is: the moves it recorded, played again by the engine under the evaluator's settings as `botlist/parity` sets
them, which gives the menus and the searches. One of them is not the evaluator's own: the server's engine also asks for the order of the
cards a scry or surveil puts away, in the games its search imagines too, so the bot that plays searched 27,105 positions where the
measured one searched 27,100 in the whole MH3 game (no move changed). The check gives both sides that question.
Not covered: a person's own settings in the other seat; the Mac's own arithmetic, and Safari's, which round differently; the web page's
time limit for a move and its second engine; and settings that no recorded game shows, which `TestC1AsCrowned` compares by value
instead (`playout_max_asks` and `stall_skip` on both sets, the opening rules and `seen_worlds` on MH3, `all_options` on Foundations).

**Opening hands.** "Smooth Opening Hands" (New Game, More options; on unless turned off) deals each seven, redraws included and for both
seats, as one of three shuffles, favouring a land count near the deck's share. It is part of the page's request (`hand_smoother`: 3 or 0),
never a server flag in `battlesphere.json`: the web version deals a saved game again from its request, and one from before the setting says
nothing. Matches, training and `parity/` deal plain hands.

**MH3 decks.** Since 29 Dec 2026 (to use a representative sample of MH3 decks, drawn from players at 58% and above) the 200 MH3 lobby
decks are a plain random sample of real held-out ones, and the bot imagines its opponents from 6,000 training decks drawn the same way, not
from the list its matches use (which has none of the cards added since): `make_mh3_decks.py`. Not measured: what that list does for its strength.

**Lobby decks.** Only decks the engine can play and finish go in (since 25 Dec 2026). `play/battlesphere.sh decks` plays every pairing
and names the decks to take out; each release runs a short round of it. On 25 Dec it took out 9 of 128 MH3 and 3 of 188 Foundations decks,
most of them for boards with more copies or overriding effects than the engine has room for.

**New cards in the engine.** A network numbers the cards of its set, so an engine with more cards refuses it, and `build` stops. After
naming the new commit: `play/battlesphere.sh engine`, then `play/battlesphere.sh cards`. That gives each bot's network a place for the
new cards (`widen_bots.py`: every number it had stays, and it knows a new card by its rules alone), names the new files in
`battlesphere.json` (`crowned_net` stays the network that won the match) and updates `cards-read/`, the list of what the networks
read about each card. If a card they know now says something else, it stops: look at the card, then `ACCEPT=1`. (When new
cards come in the same step, a changed amount in a card's filter, such as "power 2 or less", can't be told from a moved place in a shared
list; without new cards it is found.) Five cards whose readings changed with
rules fixes on 26 Dec 2026 (Ashroot Animist, Brambleguard Captain, Aerie Auxiliary, Golden-Tail Trainer, Wastescape
Battlemage) were only listed anew: the networks keep the numbers they were trained with, because a10's checkpoint was not
at hand. New cards must go to the
end of `ids.tsv`. It needs torch and the bots' checkpoints (`PYTHON=`, `DATA=`). Copy the new `cards-N` folders to the Mac first. A bot with `cut_from` is cut again from that bot's network (`cut_bot.py`).

What may differ, and where it is:

| Difference | Mac | Web version |
|---|---|---|
| Where the server runs | `aline/main.go`: a program | `webapp/go/`: in a browser worker; the page is told by a `gorge-in-page` tag |
| Network maths | the engine's C and Apple's library | `webapp/engine/k.c`: the engine's same C, as WebAssembly |
| Cores | half of the Mac's | one, and a second engine that shares each search (`organic/helper.go`) |
| After-game teacher (Find Turning Point, Go Back to a Turn) | yes (`aline/main.go`, the engine's `organic/tutor`) | the same search, lighter (`tutor.Light`): it pauses when no turn as a whole holds a lesson (Look Harder), shows the first lesson it finds while its better line is still being played out, and gives no win chance for each position |
| Move time limit | none | a setting, off by default (`webapp/js/app.js`) |
| Finished games | files (`data-aline/`), listed by the engine's `server/history` (`-history`), with the turning points found; History, Import takes the web version's exported file | the history in the browser's storage, with the turning points found (`webapp/js/history.js`); Settings, Export games |
| Games, card facts and pictures | files (`data-aline/`, `art/`), Scryfall asked by `server/gorged/art.go` | the browser's storage, Scryfall asked by `webapp/js/app.js`; `facts.js` gives the server's answers (`test/facts.test.js` compares them) |

**The Mac's history.** A game begun on the page gets `played.json` beside its record in `data-aline/<table>/`: who played (`person`, or `test`
for a driven browser), the bot's name, network and engine. Only games with one are listed, so a script's games stay out. Imported games lie in
`data-aline/imported/<id>/`. Moves taken back with Undo are kept
beside the record in `1.undone` (each undo's own moves, at most 256 KB a game, the oldest dropped first), and in the web version's exported
games; a game reopened on the phone starts that file again. In the engine, `go run ./cmd/undone data-aline/<table> OUT` makes each line that was
taken back a record of its own, to replay like any other on the engine that played it. Both versions read a record alike: `ENGINE=... RECORDS=<folder of records> node --test play/webapp/test/history.test.js`
asks both.

## Playing the bot (`play-aline.sh`)

The bot (code in `organic/`) makes every decision itself and only plays on dirac, so it has its own Battlesphere server:

```bash
./play/play-aline.sh
```

Then open **http://127.0.0.1:8081** and pick a deck. Since 29 Dec 2026 the bot is 355 on trial (`organic/bots/355-candidate.json`), as `355-po`
(Foundations) and `mh3-355-po` (MH3), both set in `battlesphere.json`: it beat c1 on 30 Dec and is now
the champion, c2 ([CROWNED_BOT.md](../CROWNED_BOT.md)); the next release gives it that name here. Earlier bots are no longer offered; their networks
are kept for comparisons.

Lobby decks (`play/decks-aline/`, built by `play/make_arena_decks.py`; Battlesphere only, training is unchanged): the 128 FDN
bench decks less the 3 whose draft logged no wins, plus trophy decks from the DraftZero pool so half the list is
trophies. A trophy deck (its draft logged 7 wins in the 17lands games) is named `Trophy_...`; 94 trophy + 94 others.

Which decks play strong or weak in our own engine: every match run through `organic/rollout.py` logs each game's
decks and winner as it goes (`organic/deck_results.py`, to `runs/deck_results/deck_results.jsonl`; no special runs).
`python3 organic/deck_report.py --arena` ranks the lobby decks and lists the most lopsided pairings (deck pairs where
one deck won both games of a seat-swapped pair, whichever bot had it): handy for picking a handicap game.

How it works: `play/aline` is a gorged wrapper built from the engine that `battlesphere.json` names. A dirac table hands
the bot's seat a copy of the game (`server/host/gameseat.go`); the seat walks each decision one engine step at a time and
picks with the same encoder and search the evaluations use (`organic/arena.go`, `organic/aline`). The search deals your
hidden cards from a closed list of training decks, never your real hand. The network runs in Go, as in the bot's matches.

## Playing Claude Opus (`opus_seat.py`)

Opus takes the other seat of a two-person table in Battlesphere; you play your seat in the browser.

```bash
./play/play-aline.sh                                  # if it isn't running (it turns on the script seat routes)
python3 play/opus_seat.py --open                      # prints and opens your seat link; keep it running
```

When a game ends (win, loss, or **Concede**, now next to Undo / End turn above the action button), the result panel
shows **New game vs Opus**: it asks `opus_seat.py` (a small service on port 8090, `--port`) for the next table, with two
new random decks and a new seed (so a new toss for who starts), and takes you to your seat. `--once` plays one game
and exits. Games against the built-in bots get a plain **New game** button (same bot, new random decks).

Each decision Opus gets its own seat's view (the same one the web client shows you), the numbered legal moves and
the rules text of every card it has seen (cards on the battlefield carry their size and tapped / summoning-sick
state, and copies of the same card are numbered #1, #2, so it can tell its creatures apart), and answers with a short reason and `CHOICE: <n>` (the prompt from
`llm_seat.py`; no memory between decisions). Decisions with one legal move are answered without asking.
`--effort low` (default) takes a few seconds a move; `medium`/`high` think longer. `--deck`/`--opus-deck` pick decks
(ids from `/api/decks`; default random every game). Its reasons go to `play/data-aline/opus_games.jsonl`, not the
screen (`-v` prints them, which shows its hand). By default it runs Opus through the Claude Code CLI on your
claude.ai subscription (sign the CLI in once with `claude auth login`; it counts against the plan's usage limits).
`--backend api` uses the Claude API instead (`uv run --no-project --with anthropic ...`; `ant auth login` or `ANTHROPIC_API_KEY`,
billed to the Console account).

## Adding Your Own or Others' Bots

### 1. Any `.dzgw` checkpoint (MLP or GNN)
Pass extra `-netbot` flags to `play.sh` (or directly to `play/bin/playbots`):

```bash
./play/play.sh \
  -netbot "my-new-bot=/path/to/model.dzgw,sims=200,cpuct=0.5,topk=8" \
  -netbot "gnn-bot=/path/to/gnn.dzgw,sims=100,decks=/path/to/decks,belief=/path/to/belief"
```

Supported `-netbot` options (`name=path[,key=value...]`):
- `sims=<int>` (default `100`): MCTS simulations per searched decision.
- `cpuct=<float>` (default `0.5`): PUCT exploration constant.
- `topk=<int>` (default `6`): Keep top-K prior candidates (set `0` to disable, though `>=2` is needed for auto-paid casts).
- `prior_only=true|false` (default `false`): Play argmax of raw network prior with zero search.
- `decks=<dir>`: Deck directory reserved for this bot (must not share deck IDs with `-decks` or other pools unless sharing the same directory).
- `belief=<dir>` and `belief_pool=<pool.tsv>`: Closed-list opponent deck corpus.
- `demo=true|false` (default `false`): Also start a background bot-vs-bot spectator table for this policy.
- `label=<text>`: Custom display label in the web UI.

> **Using the full 28k FDN belief corpus:** By default, `play.sh` uses the 128 FDN bench decks as the closed-list belief so startup is instant. If you want a single bot to use all 28,366 train decks from `draft-zero/data/gorge`, pass `belief=/path/to/draft-zero/data/gorge/decks,belief_pool=/path/to/draft-zero/data/gorge/pool.tsv`.

### 2. External SpellBench v2 stdio bots (`-sb-agent`)
If someone trained an agent in Python, Rust, or any language speaking the SpellBench v2 stdio protocol:

```bash
./play/play.sh -sb-agent "external-bot=/path/to/agent-binary"
```

### 3. Playing directly on the Dirac engine (heuristic bots)
Trained MCTS/`.dzgw` bots use `gorge`'s rules engine because `gorged -engine dirac` does not deal search roots (`gorge-up/dirac/docs/serving.md`). If you want to play directly on the `dirac` engine against `bot`, `lethal-pressure`, or `forge-heuristic`:

```bash
cd gorge-up
go run ./cmd/gorged -engine dirac -seats 2 -vsbot -tables 0 -dir /tmp/gorge-dirac
```
