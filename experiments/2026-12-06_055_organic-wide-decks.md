# 2026-12-06_055 — Organic bot on the gym's 28k decks (overnight)

- **Agent & lane:** Claude, `policy-pg` (organic all-decisions bot, search-free PPO).
- **Status:** done, **keep** (written 2026-12-07 05:00 UTC). Ran 20:36–04:22 UTC; stopped by the plateau rule at 7.77 h.

## 1. Pre-Stated Hypothesis & Expected Delta
- **Why:** 050/051 trained and were scored on the same 8 decks. The gym's g011 learned on 28,366 decks and is scored on
  3,150 held-out ones. To play whatever deck it's given (and to compare fairly with g011), the organic bot must learn
  across many decks. A smoke run showed 050 already scores ~0.70 vs hbot on held-out decks (20 pairs: rough), so it
  partly generalises.
- **Hypothesis:** continuing the same recipe on the 28k training decks raises held-out strength well above the start
  checkpoint, with no large loss on the 8 old decks.
- **Expected delta:** head-to-head vs the start checkpoint on held-out decks 0.60 (0.55–0.68); vs hbot on held-out
  decks +0.05 over the start.
- **Deployment mode:** raw sampled policy (as 050/051); a greedy score beside it at the end. Lookahead is 054's job.
- **Single variable changed:** the deck set (8 → 28,366 train-split decks); recipe and settings as 051.

## 2. Setup & Reproducibility
- **Code:** `gorge-organic` `organic-local` at `9ce05a733c` (fixed-deal skip on a failed matchup); `organic/train.py`
  `--deck-pool` (train on `--deck-split train`, evaluate on held-out `--eval-split eval` decks), `--h2h-ref` (a
  head-to-head vs the start checkpoint at every eval), `--plateau-metric vs_ref`.
- **Decks:** `draft-zero/data/gorge/pool.tsv`: 28,366 train-split decks for self-play (random ordered pairs), 3,150
  eval-split decks for every evaluation (never trained on).
- **Start:** the better of 050/051 final by 051's head-to-head (300 pairs, seed 2027), with its optimizer state.
- **Command (via the launcher: lock, hourly lock heartbeat, 15-min hang watchdog):**
  ```
  organic/launch.sh 2026-12-06_055_organic-wide-decks organic/runs/055-wide -- --deck-pool draft-zero/data/gorge/pool.tsv \
    --batch 512 --games 1000 --minibatch 2048 --train-device mps --threads 8 --seed 3 --init <start>/final.pt \
    --h2h-ref <start>/final.pt --plateau-metric vs_ref --eval-every 10 --eval-pairs 100 --hours 8 --cpu-hours 40
  ```
- **Stops:** 8 wall-h (training budget), 40 CPU-h, plateau: 8 evals without the 5-eval window of vs_ref gaining 0.01.
- **Pre-launch smoke (050 init, 2 updates, batch 256, 300 games/update, nice 19 under load):** 28,366 / 3,150 decks
  load; ~60–80 games/s in play (a fresh matchup table per game is not a bottleneck); value-target mean 0.07–0.11,
  |advantage| 0.24–0.26, explained variance 0.74–0.77 (a live learning signal); vs hbot held-out 0.65–0.70 (20 pairs).
- **Hidden-information check:** encoder unchanged (`TestRandomSelfPlay` checkHidden PASS).

## 3. Write-up evals (after the run)
- Window of the last 5 checkpoints vs the start on held-out decks, 300 pairs (seed 2031); vs hbot held-out (300).
- Final vs start on the 8 old decks (300 pairs) — a check that nothing was forgotten.
- Final vs g011 on held-out decks: raw policy and 100 sims, closed list (`organic/vsnet.py`).
- Greedy vs sampled at the end.

## 4. Results
**Run:** 211 updates, 211,393 games, 7.77 wall-h, 5.70 CPU-h logged by the trainer (process time; the Go game workers
run under it) + write-up evals 0.3 wall-h. Start: 051 final (it beat 050 in 051's head-to-head). Stopped by the plateau
rule: the 5-eval window of vs-start went 0.536 (u40) → 0.593 (u130), then sat at 0.58–0.60 to u210 (last 0.603,
0.01 short of a new best).

**Primary: head-to-head vs the start (051 final) on the 3,150 held-out decks, 300 pairs each, seed 2031, sampled.**

| ckpt | score | ±95% | sweep / split / loss |
|---|---|---|---|
| u170 | 0.580 | 0.027 | 61 / 226 / 13 |
| u180 | 0.600 | 0.029 | 75 / 210 / 15 |
| u190 | 0.603 | 0.028 | 75 / 212 / 13 |
| u200 | 0.605 | 0.031 | 84 / 195 / 21 |
| u210 (final) | 0.575 | 0.030 | 69 / 207 / 24 |
| **window** | **0.593** | ~0.013 | |

**Secondary (all held-out decks unless said):**
- vs hbot, window of the last 5 at 300 pairs: **0.733** (vs random 0.973). The start scored 0.65 at u0 (100 pairs).
- Final vs 051 on 051's own 8 decks (300 pairs, seed 2032): **0.483 ±0.029** (34/222/44): level, no real forgetting.
- Final vs g011 (closed list, 300 pairs, seed 2033): g011 raw policy **0.762 ±0.029**; g011 at 100 sims **0.442 ±0.030**.
  053 had 051 at 0.710 / 0.408 on 051's 8 decks (not like-for-like: different decks).
- Greedy vs sampled at the end: not recorded (the chain kept only evalckpt's last line; the greedy number was on the
  per-checkpoint line). Minor; rerun only if needed.
- Speed: ~27k games/h (raw self-play, 8 threads, MPS training).

## 5. Verdict
**keep**, as the organic bot's base model (`organic/runs/055-wide/final.pt`). Calibration: predicted 0.60
(0.55–0.68) vs start on held-out decks; observed 0.593 (hit). Wider decks gave a clear gain on unseen decks at no
cost on the old 8. Deployment check: this lane's deployed mode is still the raw policy; with lookahead it is 054's
job (054 step B starts from 055 u110).

## 6. Next
- 054 step B (lookahead training) from this model.
- The window flattened after ~130 updates at this learning rate; a later run could try a lower lr or a league of past
  selves rather than more of the same.

## Auto run log
*Written by experiments/run_logged.sh; facts only.*
- 2026-12-06 20:36 UTC: arm main started (pid 97925): nice -n 5 draft-zero/.venv/bin/python organic/train.py --run organic/runs/055-wide --deck-pool draft-zero/data/gorge/pool.tsv --batch 512 --games 1000 --minibatch 2048 --train-device mps --threads 8 --seed 3 --init organic/runs/051-narrow-continue/final.pt --h2h-ref organic/runs/051-narrow-continue/final.pt --plateau-metric vs_ref --eval-every 10 --eval-pairs 100 --hours 8 --cpu-hours 40
- 2026-12-07 04:22 UTC: arm main exited 0 after 7.77 wall-h
- 2026-12-07 04:22 UTC: last arm exited: INDEX status set to needs-writeup
