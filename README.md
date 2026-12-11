# Myr

**Myr** is a self-play reinforcement-learning *Magic: The Gathering* bot for **Foundations (FDN) Limited**, running on the [`dirac`](https://github.com/adams-shaun/gorge) Go rules engine.

Unlike bots that rely on a hand-written tactical heuristic, Myr's neural network makes **every** game decision itself—mulligans, land drops, spell casts, targets, attackers, and blockers—from only the deciding player's hidden-information view. At play time, it pairs the learned network with fast **play-out search** written in Go (using Apple Accelerate on macOS or OpenBLAS on Linux) within a **~1 second per move** budget.

## Headline Results

- **Current crowned bot (`a4 + play-out search`):** beats the previous crowned bot (`a3 + play-out search`) **56.0% ± 3.2%** across 200 seat-swapped paired games on held-out FDN decks ([exp 075](experiments/2026-12-08_075_a4-deploy-check.md)).
- **`a3 + play-out search` vs. heuristic search (`g011` at 5,000 sims):** won **54.5% ± 3.3%** across 300 paired games at equal ~1 s/move time ([exp 060](experiments/2026-12-07_060_a3-playout-search.md)), overtaking the older heuristic-backed search bot.
- **Tiny footprint:** `a4` is ~3.2 MB as a PyTorch checkpoint (`final.pt`) and **1.25 MB** exported to Go (`final.orgw`), running at ~126 µs per position on Apple Silicon or OpenBLAS.
- **Full research record:** Every experiment (001–086)—including retired approaches, failed hypotheses, and diagnostic benchmarks—is preserved in **[experiments/README.md](experiments/README.md)**. See **[CROWNED_BOT.md](CROWNED_BOT.md)** for the active bot spec.

## How It Works

1. **All-decisions neural network (`organic/model.py`):** A compact transformer encoder reads the redacted game state (only what the active player can legally see) and scores every legal option plus a win-probability value head.
2. **Self-play training (`organic/train_a4.py` + `go/organic/`):** Go runs hundreds of concurrent `dirac` games via a c-shared library (`liborganic`), feeding batched decisions to PyTorch PPO on GPU/MPS or answering fast rollouts directly in Go (`go/organic/gonet.go`).
3. **Play-out search (`go/organic/playout.go`):** For each candidate move, the Go engine deals plausible hidden hands/libraries for the opponent from a closed deck list, plays 144 short imagined continuations (2 turns ahead, `a4` playing both sides from each side's own view), and scores the resulting boards with `a4`'s value head.
4. **Browser arena (`play/`):** Plugs directly into `gorge`'s web UI (`gorged`) so you can play games by hand against `a4-po` (~1 s/move) or `a4-raw` (instant) in your browser.

## Repository Layout

```
myr/
├── go/organic/       # Go engine bridge, state encoder, Go neural net, play-out search, arena seat
├── organic/          # PyTorch model, PPO trainers, Go exporter, paired evals, cloud scripts
├── play/             # Browser arena launcher, Go entrypoint, lobby decks, optional LLM seat
├── experiments/      # All 86 experiment reports, design reviews, dials map, and simple index
├── CROWNED_BOT.md    # Current strongest bot and lineage history
├── Makefile          # Build liborganic, browser arena, fetch card scripts, run tests
└── NOTICE            # Upstream credits and licenses
```

## Setup

### Prerequisites
- **Go 1.25+** (`go.mod` targets `go 1.25.8`)
- **Python 3.10+** with PyTorch and NumPy (`pip install -e .`)
- **Node 20.19+** (only needed once to build the browser UI inside `gorge`)
- **OpenBLAS** on Linux (`libopenblas-dev`) for fast Go matrix math; macOS uses Apple Accelerate automatically

### 1. Clone `myr` and the thin `gorge` fork

`dirac` lives inside Shaun Adams' [`adams-shaun/gorge`](https://github.com/adams-shaun/gorge) repository. All of Myr's own Go code lives here in `go/organic/`; we keep a tiny companion fork of `gorge` (`myr-hooks` branch, ~180 lines across 16 files) strictly for hidden-world redealing and browser-arena seat hooks.

```bash
git clone https://github.com/jmmL/myr.git
git clone -b myr-hooks https://github.com/jmmL/gorge.git
cd myr
```

*(By default, `go.mod` points `github.com/adams-shaun/gorge` to `../gorge`. To sync to newer upstream `adams-shaun/gorge` commits, rebase the 3 commits on `myr-hooks` onto `upstream/main`.)*

### 2. Fetch Forge card scripts and build

Card scripts come from Forge (GPL-3.0) and are fetched at setup time into `.cards/` (never committed):

```bash
make cards        # downloads pinned Forge card scripts into .cards/
make build        # compiles organic/liborganic.{dylib,so} and play/bin/playaline
pip install -e .  # installs torch + numpy
```

### 3. Play against `a4` in your browser

Download `final.pt` and `final.orgw` from the GitHub Release into `models/a4/`, then run:

```bash
./play/play.sh
```

Open **http://127.0.0.1:8081**, click **Play vs Bot**, set **Mulligans** to `2`, and choose **`a4-po`** (crowned bot, ~1 s/move) or **`a4-raw`** (no search).

### 4. Train or evaluate

Training and full-pool evaluation use the 31,516-deck FDN pool built from 17Lands public data via [`draft-zero`](https://github.com/danieljbrooks/draft-zero) (place it at `data/fdn/pool.tsv` or set `MYR_DECK_POOL=/path/to/pool.tsv`).

```bash
# Export a PyTorch checkpoint for fast Go inference
python organic/export_go.py models/a4/final.pt models/a4/final.orgw

# Paired play-out search evaluation (held-out FDN decks)
python organic/playout_eval.py --ckpt models/a4/final.pt --go models/a4/final.orgw \
  --playout 144 --vs raw --pairs 100 --seed 2045

# Continue PPO self-play training from a4
python organic/train_a4.py --run runs/my-run --init models/a4/final.pt --init-go models/a4/final.orgw
```

## Acknowledgments

Myr stands on the shoulders of several great open-source projects—see [NOTICE](NOTICE) for full license details:

- **[`adams-shaun/gorge`](https://github.com/adams-shaun/gorge)** (Apache-2.0) — Shaun Adams' Go MTG rules engine, the `dirac` fast simulator, and the `gorged` web server/client (including its SpellBench v2 adapter by Maiorino, MIT).
- **[`Card-Forge/forge`](https://github.com/Card-Forge/forge)** (GPL-3.0) — Community-maintained MTG card scripts loaded at runtime into `.cards/`.
- **[`danieljbrooks/draft-zero`](https://github.com/danieljbrooks/draft-zero)** (MIT) — Inspiration, FDN deck-pool tooling, and early comparison benchmarks.
- **[17Lands](https://www.17lands.com/)** — Public Foundations Premier Draft data behind the deck pools.
- **[`loopflowstudio/manabot`](https://github.com/loopflowstudio/manabot)** (MIT) & **[`mtg-kernel/mtg-kernel`](https://github.com/mtg-kernel/mtg-kernel)** (MIT) — External engines used in early benchmark comparisons (`experiments/`).

*Myr is unofficial Fan Content permitted under the Wizards of the Coast Fan Content Policy. Not approved/endorsed by Wizards. Portions of the materials used are property of Wizards of the Coast. ©Wizards of the Coast LLC.*

## License

MIT — see [LICENSE](LICENSE).
