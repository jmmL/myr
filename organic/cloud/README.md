# Making search data on a rented box (exp 085)

What this is for: a4 + play-out search plays itself and writes every decision as training data (searchgen.py).
The Mac can't make enough of it (074 arm B: 4,602 searched games in 6.6 h). These scripts run the same thing on a
rented machine. **Renting anything needs the user's OK first** (AGENTS.md §3). Nothing here spends money by itself.

## Steps
1. **On the Mac:** commit `gorge-organic`, then `organic/cloud/pack.sh` → `organic/runs/085-searchgen/box.tar.gz`
   (engine source, a4, the deck pool's train decks only, card data, and scripts for both tests; about 102 MB).
2. **Speed test on a quiet Mac first:** `organic/cloud/speedtest.sh 10`. This is the number to beat for Test 1
   (Test 2's Mac baseline is already measured in exp 076: 34.9 s per 1,000-game 2-epoch update, ~86k games/h).
3. **On Colab (recommended: L4 runtime) or a Linux box** (with the user's OK):
   - **Google Colab:** upload `organic/runs/085-searchgen/box.tar.gz` to Google Drive under `MyDrive/mtg-rl-colab/`,
     then open `organic/cloud/colab.ipynb` in Colab (L4 GPU recommended: ~12 vCPUs + 24 GB VRAM) and run Cells 1–5.
   - **Shell / SSH box:** copy the tarball over, then
     ```bash
     tar -xzf box.tar.gz && cd mtg-rl && organic/cloud/setup.sh
     . ./env.sh && organic/cloud/speedtest.sh 10        # Test 1: search-data generation (go + cuda)
     . ./env.sh && organic/cloud/bench_gpu_train.sh     # Test 2: GPU PPO update speed vs M4 (34.9 s)
     ```
     `setup.sh` stops if the Go network differs from PyTorch on a4's parity positions.
4. **Decide:**
   - Go on to a **Test 1 data run** only if the box makes searched decisions at least 3x as fast as the Mac.
   - Go on to **Test 2 Colab GPU training** only if CUDA `update()` clearly beats the M4's 34.9 s (e.g. >= 2-3x faster).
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
