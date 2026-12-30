#!/usr/bin/env bash
# Speed test for exp 085: searched decisions per second making search data, at the crowned bot's search settings
# (144 play-outs per candidate, 16 candidates, 2 turns, tau 0.02) on 25% of moves. The same command runs on the
# Mac (quiet: nothing else heavy running) and on a rented box; compare `searched_per_s` in the last line of each mode.
#
#   organic/cloud/speedtest.sh [minutes per mode]      # default 10
#
# Modes: "go" (the model in Go: Accelerate on the Mac, OpenBLAS on Linux; every core plays games) and, when torch
# sees a GPU (cuda or mps), "torch" (the model on the GPU, rows batched across games; the engine on the CPU cores).
# Output: organic/runs/085-searchgen/speed-<host>-<mode>/ (shards kept: they are real data).
set -euo pipefail
cd "$(dirname "$0")/../.."
[ -f env.sh ] && . ./env.sh
MIN=${1:-10}
HOURS=$(python3 -c "print($MIN / 60)")
PY=${PY:-draft-zero/.venv/bin/python}
A4_PT=${A4_PT:-organic/runs/074-a4/A/final.pt}
A4_GO=${A4_GO:-organic/runs/074-a4/A/final.orgw}
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-085.dylib}
NCPU=$(getconf _NPROCESSORS_ONLN)
HOST=$(hostname -s)
OUT=organic/runs/085-searchgen
COMMON=(--playout 144 --playout-frac 0.25 --cap 16 --turns 2 --depth 40 --tau 0.02 --target-tau 0.05
        --shard-games 200 --hours "$HOURS" --report-s 60 --seed 85)

echo "== go: $NCPU cores, $((2 * NCPU)) games in flight"
"$PY" organic/searchgen.py --out "$OUT/speed-$HOST-go" --go "$A4_GO" --ckpt "$A4_PT" \
  --games $((2 * NCPU)) --rows 16 --go-threads 1 "${COMMON[@]}" | tail -1

DEV=$("$PY" -c "import torch; print('cuda' if torch.cuda.is_available() else 'mps' if torch.backends.mps.is_available() else '')")
if [ -n "$DEV" ]; then
  echo "== torch on $DEV: 4 envs x 64 games, 64 rows each"
  ORGANIC_LIB=${ORGANIC_LIB_TORCH:-$ORGANIC_LIB} \
  "$PY" organic/searchgen.py --out "$OUT/speed-$HOST-torch" --device "$DEV" --ckpt "$A4_PT" \
    --envs 4 --games 64 --rows 64 --threads 2 "${COMMON[@]}" | tail -1
fi
