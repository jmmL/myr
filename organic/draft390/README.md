# Experiment 390: draft bot stage A

Scripts as run on 30 Dec 2026 in a cloud container; paths point to `/tmp/w`. Report: `experiments/2026-12-30_390_draft-bot-stage-a.md`.
The engine part (a drafter and a builder that follow a judge file) is `organic/patches/draft-bot/0001-draft-bot.patch`, on gorge `claude/arena-next` ba0b02d6b7.

- `play.py`: c1's network, no search, both seats, all in Go. `NET=...orgw` plays with another network. `arena.py`: every arm's deck k meets the same opponents and shuffles.
- `jl.py`: the deck judge (value per card + 22 deck-shape terms + two outside ratings as a starting point) and a Python builder. `jx.py`: writes a judge file for Go, runs drafts.
- `mk.py`: first 60,000 games. `r0.py`: first judge. `round.py K N`: draft with judge K-1 and four noisy copies, play N games, refit on everything so far.
- `gate.py`, `tables.py`, `steps.py`, `noprior.py`: development tests. `final.py`: last test, packs from seed 777000, opponents from `fresh.py` (never used before).
- `judge-round3.json`: the finished drafter. To draft: `draftres -variants judge:FILE -builders judge:FILE -dplay none`.
- `gaunt*.py`, `an*.py`, `sp.py`: the measurements for the design doc.
