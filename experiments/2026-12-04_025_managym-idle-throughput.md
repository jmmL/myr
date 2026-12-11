---
id: 2026-12-04_025_managym-idle-throughput
date: 2026-12-04 (run 2026-12-05 00:50-01:35 UTC, user-granted machine)
agent: Claude
lane: bench
status: diagnostic
branch_or_commit: "manabot/ @ 9b7f9d32dff0d9b9d83ed45fe6de1fad8291fbdb (unmodified); recipe managym-pilot/fdn_w64l2.py with new minibatch_rows, tau_scale, checkpoint_every, mlx_cache_gib, mlx_memory_gib fields (defaults unchanged)"
seed: 0
budget_wall_h: 0.45
budget_cpu_h: 0.6
games: ~1,900 self-play (training games only)
records: 0
artifacts: ~/.etude/track/fdn-w64l2-idle-*
---

# managym w64l2 throughput on an idle M4

## 1. Pre-Stated Hypothesis & Expected Delta
- **Hypothesis:** `2026-12-04_024` measured ~106 decisions/s (MLX, 64 streams) under load 18–27 at `nice 19`, with the
  learner ~80% of update time. On an idle machine, and with larger streams or learner settings closer to
  manabot's own recipes, throughput rises enough to size a 1.5 h damped-PG run.
- **Expected delta:** none (diagnostic). Predict learner-bound throughput at every setting, decisions/s rising
  with streams until GPU-bound; 2–5× over 024 at 64 streams once uncontended.
- **Single variable changed:** machine load (vs 024), then one setting at a time from the grid below.

## 2. Setup & Reproducibility
- **Precondition:** start only after `track-a-search-free` (Opus, `exclusive-9w`) is RELEASED in
  `experiments/LOCKS.tsv` and no other heavy job runs (check `uptime` < 2). Claim a `bench` lock for the run.
- **Grid** (MLX, device `mps`, 3 updates each, update 1 discarded as warm-up):
  - streams 64 / 128 / 256 at manabot's baseline learner settings;
  - at the best streams: `minibatch_rows` 256 vs 1024, `threads` 2 vs 4.
  - Control: one torch-CPU run at 64 streams, so backends compare like-for-like when idle.
- **Exact command (template):**
  ```bash
  cd manabot && uv run etude train ../managym-pilot/fdn_w64l2.py --seed 0 --experiment fdn-w64l2-idle-<tag> \
    --config '{"updates":3,"device":"mps","backend":"mlx","streams":<S>,"threads":<T>}'
  ```
  (`minibatch_rows` needs a recipe field; add it to `managym-pilot/fdn_w64l2.py` before the run.)
- **Hidden-information check:** N/A (throughput only).

## 3. Compute Budget & Throughput
Run on 2026-12-05 after the user granted the whole machine (Opus's lock had been idle since 2026-12-04 16:54 UTC).
`uptime` load was below 2 at each start. Each setting ran 3 updates. The figures are etude's `latest` metrics, read by
`managym-pilot/throughput.py <run>`, so they are steady-state (update 3), not a mean.

| Run (`fdn-w64l2-idle-*`) | Streams | Learner | Decisions/s | Games/h | Collect s/update | Learn s/update | Optimizer steps/update | Peak memory |
|---|---:|---|---:|---:|---:|---:|---:|---|
| `s32` | 32 | default | 285 | 5,223 | 4.6 | 17.4 | 196 | about 12 GB (`footprint`) |
| `s64` | 64 | default | 305 | 5,945 | 7.4 | 32.0 | 188 | about 12 GB |
| `s128` | 128 | default | 330 | 5,977 | 16.9 | 60.1 | 199 | 11.7 GiB at the jetsam kill (§5) |
| `s128-mb256` | 128 | `minibatch_rows` 256 | 385 | 7,400 | 20.2 | 44.0 | 25 | not measured |
| `s128-mb1024` | 128 | `minibatch_rows` 1024 | — | — | — | — | — | Metal OOM under the cap (clean error) |
| **`s64-cap`** | 64 | default, MLX cache 1 GiB / memory 5 GiB | **332** | **6,579** | 8.1 | 26.9 | 182 | **2.7 GB** |

- Wall: about 0.45 h including the memory probes (`s8-mem`, `s64-mem`, `s64-mem2`). CPU: about 0.6 h (2 collector
  threads plus the learner's host side).
- Decisions per game: 182–199.

## 4. Game-Play Evaluation Results
None (throughput only).

## 5. Diagnostics & Mechanism Findings
- **Learner-bound at every setting.** Learning took 3–4× the collection time per update. Doubling streams roughly
  doubles both, so decisions/s rises only from 285 to 330 between 32 and 128 streams. It is 2.9–3.1× exp 024's
  106 decisions/s under load, as predicted.
- **Larger minibatches buy throughput by cutting optimizer steps.** At `minibatch_rows` 256, 128 streams give 385
  decisions/s (+17%), but only 25 optimizer steps per update instead of about 200. That is a different learning rule,
  not a free speed-up, so it was not used for 029.
- **MLX memory is the binding constraint, not speed.**
  - Without caps, MLX's buffer cache grows into free unified memory. `/usr/bin/time -l` and RSS both miss it (the
    former measured the `uv` wrapper).
  - `footprint -p` showed about 12 GB at 32 and 64 streams on the 16 GiB host. That breaks manabot's
    one-eighth-free rule.
  - The uncapped 128-stream run triggered `JetsamEvent-2026-12-05-012119.ips`. Python was at 11.7 GiB, and the
    kernel killed `knowledgeconstructiond`, not our process.
  - Per manabot's CLAUDE.md, the log was read before anything else was started. 128 streams uncapped is not to be run
    again on this host.
  - `mx.set_cache_limit(1 GiB)` plus `mx.set_memory_limit(5 GiB)`, set through the recipe's new `mlx_cache_gib` and
    `mlx_memory_gib` fields, hold 64 streams at a **2.7 GB** peak. Throughput is unchanged (332 vs 305 decisions/s,
    within run-to-run noise; learning is slightly faster).

## 6. Verdict & Follow-Up
- **Verdict:** `diagnostic`. Use 64 streams, MLX, with a 1 GiB cache and 5 GiB memory cap: about 330 decisions/s,
  6.6k games/h and a 2.7 GB peak. A 70-minute run gets about 1.4M decisions and 7.5k games, about 105 updates at
  about 40 s each. Exp 029 uses this setting.
- **Correction (2026-12-05, exp 031):** 2.7 GB was the peak after 3 updates. Over a 120-update run, MLX fills up to
  its memory cap: 031 reached a 5.3 GB footprint (`footprint -p`) under the 5 GiB cap. Plan memory by the cap, not
  the 3-update peak. Exp 032 runs two jobs at 0.5 GiB cache and 3.5 GiB memory caps.
- **Follow-up:**
  - The learner, not the engine, limits throughput. A learner change (larger minibatches with a re-tuned learning
    rate) is the lever, but it changes the algorithm and needs its own game-play comparison.
  - Never run MLX on this host without the caps.
