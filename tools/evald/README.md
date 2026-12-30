# evald: automatic ratings for manabot checkpoints

Meta review 2026-12-05 §5.8.

- **What it rates:** every raw policy checkpoint under `~/.etude/track`.
- **The screen:** the managym lane's standard one. eval_fdn vs the heuristic (managym's native `Heuristic` = the
  ladder's `mheur`), seed 29, 100 pairs.
  - These are the same deals as every 029–041 report, so any two checkpoints can be compared pair by pair through
    the `games_file` column.
- **Where results go:** `ratings.tsv`, keyed by checkpoint sha256. `source` is `import` for an earlier
  experiment's eval_fdn run that was adopted, or `evald` for a run made by the daemon (`runs/evald/...`).

```bash
python3 tools/evald/evald.py import      # adopt existing eval_fdn summaries (seed 29, 100 pairs, vs heuristic)
python3 tools/evald/evald.py pending     # checkpoints with no rating yet
python3 tools/evald/evald.py run         # rate them now, then exit
python3 tools/evald/evald.py watch       # keep rating new ones every 10 min while the machine is free
python3 tools/evald/evald.py show vsmheur
```

- **CPU:**
  - Games run at nice 19 with 2 workers, about 80 s per checkpoint on an idle machine.
  - It pauses while an ACTIVE lock's `cpu_claim` says `exclusive`, or while the 1-minute load average is above
    0.75 × cores.
- **Skipped:**
  - `smoke*` experiments;
  - runs whose last checkpoint is before update 5 (the throughput benchmarks);
  - update 0, greedy-mode evals and ema/learner files.
- **What it does not do:** rate `.dzgw` nets. Those need the arena ladder (`tools/ladder/ladder.py rate`), which is
  10–30× slower per game.
