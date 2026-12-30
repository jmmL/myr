# Myr

**Myr** is a *Magic: The Gathering* bot for draft (Limited) play, trained by self-play reinforcement learning on **Foundations** and **Modern Horizons 3**. Its network makes every decision itself (mulligans, land drops, spells, targets, attacks and blocks) from only what its own seat can see, and at play time pairs that with a quick play-out search written in Go.

This repository holds the training code, the bots, the rules engine and the record of every experiment, in one place.

- **Bots in use:** see [CROWNED_BOT.md](CROWNED_BOT.md). Their opening rules and exported networks are under `organic/bots/`.
- **Play it in the browser:** [Battlesphere](https://jmml.github.io/battlesphere/) runs the bot on your own device.
- **Research record:** the report on each experiment is not here yet.

## Layout

| Path | What it is |
|---|---|
| `gorge-organic/` | The rules engine: [gorge](https://github.com/adams-shaun/gorge) and its fast `dirac` simulator, with our rules work, and in `gorge-organic/organic/` the Go side of the bot (state encoder, network, play-out search) |
| `organic/` | The PyTorch model, trainers, evaluators, exporter, job queue and cloud scripts |
| `play/` | Battlesphere, the browser arena: server, offline web version and lobby decks |
| `tools/` | Smaller tools |

## Build

You need Go 1.25.8 or newer, a C compiler, and on Linux OpenBLAS (`libopenblas-dev`); macOS uses Accelerate. The browser page also needs Node. `pixi.toml` lists the versions we use.

```bash
cd gorge-organic
make fetch-cards compile-cards dirac-tables     # fetches Forge's card scripts (GPL-3.0) into .cards/, never committed
go build ./...
go build -tags openblas -buildmode=c-shared -o ../organic/liborganic.so ./organic/cmd/liborganic   # no -tags on macOS
(cd web && npm ci && npm run build)             # the browser page
(cd ../play/aline && go build -tags openblas .) # the arena server with our bots
```

## What isn't here

- **The full deck pools.** Training, search and full-size matches draw on tens of thousands of decks built from [17Lands' public data](https://www.17lands.com/public_datasets). `tools/decks/` and `organic/pools/README.md` show how they were made.
- **Card images and card scripts.** Card scripts come from Forge at build time.
- **Old networks, raw run logs and working notes.**

Many scripts were written inside a private working copy, so some name files, commits, experiment reports or notes that aren't here.

## Licence and credits

MIT for our own work, see [LICENSE](LICENSE). The engine is Apache-2.0, by Shaun Adams and contributors, see `gorge-organic/LICENSE`. Other credits are in [NOTICE](NOTICE).

*Myr is unofficial Fan Content permitted under the Wizards of the Coast Fan Content Policy. Not approved/endorsed by Wizards. Portions of the materials used are property of Wizards of the Coast. ©Wizards of the Coast LLC.*
