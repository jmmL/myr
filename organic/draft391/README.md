# Experiment 391: draft bot stage B

Report: `experiments/2026-12-30_391_draft-bot-stage-b.md`. Engine part: `organic/patches/draft-bot` (gorge `claude/arena-next` ba0b02d6b7).
Scripts as run in a cloud container with 4 cores; work files in `/tmp/w`, environment from `organic/draft390/env.sh`.

- **Use it (Foundations):** `draftres -set FDN -variants judge:FILE -builders judge:FILE -dplay none`, FILE = `fdn-net3.json` here.
- `sim.c`, `simlib.py`: judge, builder, 390's drafter and passing, for thousands of seats at once.
  Build: `gcc -O3 -march=native -ffast-math -fno-finite-math-only -fopenmp -shared -fPIC -o /tmp/w/sim.so sim.c -lm`. `parity.py` compares with the engine.
- `net2.py`: the pick network and its learning. `fitj.py`: the judge's fit. `facts.py`: card facts from Forge's scripts.
- `packs.py`: packs from `organic/boosters/odds`, for sets the engine can't open. `packdump` (engine, `cmd/packdump`): the engine's own packs.
- `gen_fdn.py`, `gen_mh3.py`: first games. `round.sh K GAMES SECONDS`: one round. `final.py`: the tests. `mh3chain.sh`: all of MH3. `DSET=mh3` picks the set.
- `export.py K OUT [par]`: a network and its judge as one file for the engine; `par` checks that the engine then picks and builds the same.
- **From scratch** (nothing from people): `DSET=mh3 bash scratch.sh` = `gen_scratch.py`, three rounds, `scratch_test.py`. Its bot: `mh3-scratch-net4.json`.
- **Comparisons:** `bots.py` runs ours, mtgda and DraftFM on recorded packs or at tables; `humans.py` reads 17Lands' pick-by-pick drafts; `agree.py`, `cards.py`, `values.py`,
  `decks_kinds.py`: how picks, cards and decks differ; `compare.py`, `fm_games.py`, `blend_games.py`: the games; `people_judge.py`: a judge fitted on people's matches,
  for testing only. `both.py`, `blend.py`: judging by c1 and people together (not taken up; `both.py` also holds helpers that `scratch_test.py` uses).
- People's lists: always `organic/pools/bo1-dec27` (all draftable cards).
- The public bots are not copied here: mtgda from Hugging Face `pier97/mtgda` + GitHub `pier-tmp/mtgda` de977a8a, DraftFM from GitHub `brianward92/mtga` 50b1a953.
- `mh3-net3.json` comes from the first MH3 run (outdated lists, started from people's decks): not final. `slopes.py`: how far each judge holds in people's matches.
