# The web version of Battlesphere

The game server and the bot run in a browser worker, the network's maths in C (WebAssembly), and the phone fetches card text and
pictures from Scryfall. It is a folder of static files and works offline once opened. What it shares with the Mac's version, and
how to change and release it: [play/README.md](../README.md), "Two versions".

## Pieces
- `build.sh`: the build (run by `../battlesphere.sh`). `pack.py`, `finish.py`, `nosource.py`: its steps: data bundles, page and
  offline cache, the program without the 20 MB of Go source it would embed.
- `go/`: the program: the bot from `battlesphere.json`, the server, the bridge that carries the page's requests to it, the speed
  test, the network check. `go/fit` runs while building.
- `engine/`: what compiles the engine's C network for the browser.
- `js/`: page script (requests, card lookups, settings, log with a copy button), worker, in-memory files, downloads, offline cache.
- `test/`: `*.test.js` without a browser, the rest in one (`run.js`). `release/`: the privacy scan, and putting a build into the site.

## Releases
The site keeps the last release's large pieces and page files, so a download under way can finish and going back is `git revert` of
one commit. Going back cuts short a game begun on the newer version. An update that arrives while the app is open needs one full
online start before it works offline again. Pieces are named after their content and checked, so old and new cannot mix.

**Saved games** are a seed and its answers, and an answer is a place in a menu. In an engine that words, orders or adds options
differently it means another play, even "Concede": on 29 Dec 2026, 167 of 200 random MH3 games and 51 of 200 Foundations games
of the engine before did not replay. So `RULES` in `js/app.js` numbers the menus: raise it with every engine that changes them,
and the page says that an older game can't be resumed. To find out, replay games of the old engine on the new one.

**The moves of the speed test** (⚙, Speed test; 120 moves with a choice) are in `test/expected.json`, the same with one engine and
with two. A change of engine or bot may change them: check why, then update the file.

## Turning point test
⚙, Turning point test: the after-game teacher's search in a recorded lost game, `lesson-fdn.json` or `lesson-mh3.json` (seed, decks, answers), and then in one
where there is nothing to find, `lesson-none-SET.json`. The log says how long each part of the search took.
The log gives the time expected beforehand, the time taken and the memory. If the engine asks a person something new, the answers no
longer fit: record another lost game with the engine's `TestMakeTeachGame` (`organic/aline`) and put its two deck lists in `lists`.

**Finished games** go into a history on the device (`js/history.js`; nothing is sent anywhere): for each, a line of facts, the server's
own record (seed, answers, events) and what each search for a turning point found, with the boards it shows. The page asks the worker for
the record when the game ends, and only then drops the game in progress. `format` numbers the lines: raise it when they change, and
keep reading the older ones. A record replays only on the engine it names. `by` is `test` in a driven browser.
A browser can clear a site's data, Safari after a week without a visit unless the app is on the Home Screen, so an exported file is also the backup.

## Known positions
`check-fdn.json` and `check-mh3.json` are positions with the network's right answers, checked at every start: an iPhone once computed
wrongly. They belong to the network: a new one needs new ones (`Record: true` in the worker's config prints them).

## Second engine
[SEVERAL-CORES.md](SEVERAL-CORES.md). A search with a limit on network asks (a10: 10,000) estimates the other engine's share, so
a search that reaches the limit can end a round apart from one engine's. In 700 moves of the speed test none did.
