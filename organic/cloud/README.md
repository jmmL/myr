# Making search data on a rented box (exp 085)

What this is for: a4 + play-out search plays itself and writes every decision as training data (searchgen.py).
The Mac can't make enough of it (074 arm B: 4,602 searched games in 6.6 h). These scripts run the same thing on a
rented machine. **Renting anything needs explicit approval first** (AGENTS.md §3). Nothing here spends money by itself.

**Held-out decks (since 2026-12-13): may go to Kaggle or other cloud boxes for evaluation** (`INCLUDE_EVAL=1 pack.sh`),
as long as they cannot leak into training. Trainers and search-data runs use train-only bundles, or never deal, sample
or list the eval split. This replaces the older "held-out split never leaves the Mac" note in `pack.sh` and
`kaggle/run_kaggle.py`.

## Steps
1. **On the Mac:** commit, `gorge-organic/` included, then `organic/cloud/pack.sh` → `organic/runs/085-searchgen/box.tar.gz`
   (engine source, a4, the deck pool's train decks only, card data, and scripts for both tests; about 102 MB).
2. **Speed test on a quiet Mac first:** `organic/cloud/speedtest.sh 10`. This is the number to beat for Test 1
   (Test 2's Mac baseline is already measured in exp 076: 34.9 s per 1,000-game 2-epoch update, ~86k games/h).
3. **On Colab, Modal, Kaggle, or a Linux box** (once approved):
   - **Modal ($30/mo free, best for Test 1 + 64-vCPU comparison):**
     ```bash
     ~/.local/bin/modal setup
     ~/.local/bin/modal run organic/cloud/modal_app.py --task upload
     ~/.local/bin/modal run organic/cloud/modal_app.py --task bench-both   # L4 + 64-vCPU (<$1)
     ```
   - **Kaggle (30 hrs/week free T4 x2, best for Test 2 + dual-GPU PPO):**
     Place your Kaggle API token at `~/.kaggle/kaggle.json` (`chmod 600`), then:
     ```bash
     organic/cloud/kaggle/push.sh dataset              # uploads PRIVATE dataset (<user>/mtg-rl-box-085)
     organic/cloud/kaggle/push.sh kernel bench         # pushes PRIVATE T4 x2 kernel (~15 min)
     organic/cloud/kaggle/push.sh status
     organic/cloud/kaggle/push.sh output               # downloads results to organic/runs/085-searchgen/kaggle/
     ```
     For Stage 2 dual-GPU PPO (two arms in parallel on `T4 x2` for 11 h): `organic/cloud/kaggle/push.sh kernel stage2_ppo_2x`.
   - **Google Colab:** upload `organic/runs/085-searchgen/box.tar.gz` to Google Drive under `MyDrive/mtg-rl-colab/`,
     then open `organic/cloud/colab.ipynb` in Colab (L4 GPU recommended: ~12 vCPUs + 24 GB VRAM) and run Cells 1–5
     (or drive via `~/.local/bin/colab`).
   - **Shell / SSH box:** copy the tarball over, then
     ```bash
     tar -xzf box.tar.gz && cd mtg-rl && organic/cloud/setup.sh
     . ./env.sh && organic/cloud/speedtest.sh 10        # Test 1: search-data generation (go + cuda)
     . ./env.sh && organic/cloud/bench_gpu_train.sh     # Test 2: GPU PPO update speed vs Mac (34.9 s)
     ```
     `setup.sh` stops if the Go network differs from PyTorch on a4's parity positions.
4. **Decide:**
   - Go on to a **Test 1 data run** only if the box makes searched decisions at least 3x as fast as the Mac.
   - Go on to **Test 2 Colab GPU training** only if CUDA `update()` clearly beats the Mac's 34.9 s (e.g. >= 2-3x faster).
5. **Data run:** `$PY organic/searchgen.py --out data --go $A4_GO --games $((2*$(nproc))) --rows 16 --hours 12`
   (or the torch mode the speed test found faster, with `ORGANIC_LIB=$ORGANIC_LIB_TORCH --device cuda`: torch mode
   uses the library built without OpenBLAS, whose OpenMP runtime can clash with torch's). On Colab, point `--out`
   at a Google Drive directory so every 200-game shard persists across disconnects. Then check and bring the shards home:
   `$PY organic/searchgen.py --out data --check`, then rsync `data/` back.

## Which box
- **Many-core CPU box** (e.g. 64 cores): the "go" mode. With OpenBLAS, the Go network on this Mac runs as fast as
  with Accelerate (126 vs 128 µs per position, exp 085); without it (plain Go), 8.5x slower. That gap made the
  $5 plan rule CPU boxes out. It no longer applies, but x86 OpenBLAS speed is unmeasured until the speed test.
- **GPU box** (e.g. RTX 4090 with 16+ CPU cores): the "torch" mode batches the network's rows across games on the
  GPU; the game engine still runs on the box's CPU cores. The speed test also runs the "go" mode there, so one rental
  measures both.

## Shards
`shard_NNNNN.npz`, one row per decision with two or more options (both seats are a4): the deciding player's view
only (no opponent hand, library or decklist), a4's log-probabilities (`logpi`), each searched candidate's mean
play-out score and count (`candq`, `candn`), the move played, a4's value and the game result for that seat (`z`).
Searched rows have `rec` 1, a4's own sampled moves `rec` 2. Field list: `organic/searchgen.py`'s docstring.

## Measured numbers

The resource-use gate (AGENTS.md §2.3) asks for a resource plan before any paid launch. These are the numbers to
reason from (2026-12-12 unless stated). Add to this table when a run measures something new.

| Job | Where | Bottleneck | Measured | What it means |
|---|---|---|---|---|
| PPO self-play training (`train_a4.py`, 2,000 games per update) | Kaggle T4 x2, 4 vCPUs, one arm per GPU | **CPU** (game engine + Python) | per update ~112 s GPU training, then ~110 s waiting for games; ~2 cores per arm for 7 h (Kaggle-L, 085) | each T4 idles ~half the time; structural with 4 vCPUs |
| Same PPO recipe on the Mac (080 arm L, ran alone) | Mac Mac, several cores, MPS training | GPU training step (games keep up) | ~100 s per update (~98 s training, ~2 s waiting for games) vs ~224 s per update on one Kaggle T4x2 kernel (098 J) | the Mac is ~2.2x faster per run; use Kaggle only when the Mac is busy or for extra arms in parallel (two Kaggle kernels ≈ 0.9 Mac) |
| Side jobs beside Mac training | Mac Mac | shared memory bandwidth / matrix units, not cores | one 2-thread raw-match process at nice 19 slowed 118's training step from ~90 s to 110-120 s (+25%) while ~6 cores looked idle | idle cores beside MPS training aren't free: queue CPU jobs for after training |
| Network share of self-play CPU | x86 OpenBLAS | — | ~148 network decisions per game x ~150 µs ≈ 22 ms of ~165 ms CPU per game (~13%) | moving self-play inference to the GPU gains at most ~15%: not worth building |
| Progress checks inside training | Kaggle | competes for the CPU bottleneck | 200 raw games per check | run them on the GPU: `--eval-device cuda` (Kaggle runner does) |
| Play-out search (crowned settings) | Mac Mac | CPU | ~3.6 CPU-s per searched move (075: ~37 CPU-h per 200 pairs) | CPU job: no GPU session needed |
| Play-out search per move | Modal 4-core vs Mac | CPU | 157 vs 103 ms per searched move at 16 play-outs (~1.5x slower) | budget Modal CPU at ~1.5x Mac CPU-hours |
| 086 seven second opinions | — | CPU | each searched move costs ~9x a crowned-bot move | size from a scaled smoke, not by guess |
| Searched moves per pair | train-deck check slice vs held-out | — | 223 vs ~90 in one pair each | deck sets change game length: smoke on the decks you'll use |
| Raw head-to-head | Colab L4 | engine | 21,000 games in 314 s; 102's 5,000 games in 96 s | a raw-play job is minutes: the ~10 min session setup dominates, so batch jobs per session |
| Colab session setup | L4 | upload | ~10 of 102's ~15 billed minutes were create + serial 8 MB uploads | uploads then went 4 at a time (`colab_lib.sh`, removed 25 Dec with the old Colab launchers) |
| Colab session with parallel uploads (098 eval) | L4 | engine | 12 pieces uploaded in 69 s; 10,000 games in 155 s; ~6 billed min (~0.3 CU), ~43% working; CPU 20%, GPU 15% busy while playing | a 5-model raw round robin is a ~0.3 CU job; batch more into the session if any is queued |
| Colab play-out eval (097) | L4, 40 games in flight | CPU (unmeasured) | 10.9 CU for 4.06 h (~2.7 CU/h) | utilisation now logged (`utillog.py`); check whether an L4 was needed |
| Kaggle concurrency | — | — | 5 CPU-only kernels + 1 T4 x2 kernel ran at once | free CPU capacity: ~20 vCPUs beside a GPU run |
| Modal sandbox | gVisor | — | `/proc/loadavg` reads 0.00 under load | utilisation must come from `/proc/stat` (check it reads real) or throughput |

Lessons: two full-size Modal smokes (086) timed out at 30 min with nothing saved: save per pair, and smoke
scaled down.
