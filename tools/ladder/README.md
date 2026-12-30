# Shared rating ladder (managym engine)

One ladder for every lane, so results stop being reported against different opponents (meta review 2026-12-05 §4.9).

- **Engine:** managym through Spellbench's live-validated arena: `managym-pilot/spellbench/arena_smoke.py`, auto-pay,
  no mulligans, closed lists, seat-swapped off-mirror pairs from the first 64 admitted DraftZero FDN decks.
- **Players:** `players.tsv`.
  - The fixed anchors are `uniform`, `heuristic` (Spellbench's builtin), `tact` (gorge's tactical bot), `mheur`
    (managym's native Heuristic) and `g011lg` (g011 greedy, dirac lands).
  - `.dzgw` nets play through `tools/draftzero-eval/agent.go`. Its flags are part of the player:
    - `-dirac-lands` (exp 030);
    - `-policy-casts` (exp 038);
    - `-tactical-only`.
  - manabot checkpoints play inside the engine (`mpol`). Use auto-pay-trained ones, because the arena engine
    auto-pays.
- **Games:** `games.jsonl`, one line per game. Pairs are `(run, matchup, pair)` units.
- **Fit:** Bradley–Terry on game scores. Ratings are Elo-scaled, with `mheur` = 0. The 95% intervals come from a
  bootstrap over pairs. The same `--seed` gives every matchup the same deals, so ratings are paired by deal across
  opponents.

```bash
python3 tools/ladder/ladder.py players
python3 tools/ladder/ladder.py rate NEW --vs mheur,tact,g011lg --pairs 50 --jobs 3   # CPU-heavy: register + LOCKS
python3 tools/ladder/ladder.py fit
```

Adding a player:
1. Append a row to `players.tsv`: `player`, `kind`, `spec`, `anchor` (no), `note`. Give the experiment that
   produced it.
2. `rate` it against at least `mheur`, `tact` and `g011lg`.

Imported history: `import_034.sh` (exp 034, seed 34).
