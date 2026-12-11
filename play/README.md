# Myr Browser Arena (`play/`)

Play *Magic: The Gathering* (Foundations Limited) in your browser against Myr bots, powered by `gorge`'s web UI and `dirac` engine.

## Quick Start

1. Make sure Forge card scripts are fetched (`make cards`) and `a4` weights are in `models/a4/` (`final.pt` and `final.orgw` from the GitHub Release, or set `A4=... A4_GO=...`).
2. Start the arena:

```bash
./play/play.sh
```

3. Open **http://127.0.0.1:8081**, click **Play vs Bot**, set **Mulligans** to `2`, pick **`a4-po`** (crowned bot, ~1 s/move) or **`a4-raw`** (instant, no search), and play.

## Notes

- **Lobby decks (`play/decks-aline/`):** 188 Foundations (FDN) Premier Draft decks (half 7-win trophy decks, no 0-win decks), built from 17Lands data via `play/make_arena_decks.py`.
- **Hidden-card belief pool:** If you download the full 28,366-deck FDN pool (`MYR_DECK_POOL=data/fdn/pool.tsv`), `a4-po` uses it to sample plausible opponent hands during play-out search. Without it, `playaline` falls back to the built-in FDN deck list so you can still play immediately.
- **LLM opponent harness (`play/llm_seat.py`):** Connects any OpenAI-compatible local LLM (such as Gemma via LM Studio) to the human seat over HTTP to run paired matches against `a4-po` (experiments `081` and `082`).
