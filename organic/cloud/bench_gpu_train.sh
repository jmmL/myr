#!/usr/bin/env bash
# Test 2 (GPU training speed test): measures how fast this machine runs train_a4.update() on a 1,000-game a4 batch
# compared to the quiet Mac baseline from exp 076 (34.9 s per 2-epoch update at minibatch 2048, len-chunks 8, ~86k games/h).
#
#   organic/cloud/bench_gpu_train.sh [games]          # default 1000
#
# Output JSONL: organic/runs/085-searchgen/train-bench-<host>.jsonl
set -euo pipefail
cd "$(dirname "$0")/../.."
[ -f env.sh ] && . ./env.sh
GAMES=${1:-1000}
PY=${PY:-draft-zero/.venv/bin/python}
A4_PT=${A4_PT:-organic/runs/074-a4/A/final.pt}
A4_GO=${A4_GO:-organic/runs/074-a4/A/final.orgw}
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-085.dylib}
TORCH_LIB=${ORGANIC_LIB_TORCH:-$ORGANIC_LIB}
HOST=$(hostname -s)
OUT=organic/runs/085-searchgen
mkdir -p "$OUT"
BATCH="$OUT/batch${GAMES}-${HOST}.npz"
LOG="$OUT/train-bench-${HOST}.jsonl"
: > "$LOG"

if [ ! -f "$BATCH" ]; then
  echo "== collect $GAMES self-play games from a4 -> $BATCH"
  NCPU=$(getconf _NPROCESSORS_ONLN)
  GTH=$(( NCPU < 4 ? NCPU : 4 ))
  if ! "$PY" organic/bench_train.py collect "$BATCH" --games "$GAMES" --slots 256 --go-threads "$GTH" --go "$A4_GO" | tee -a "$LOG"; then
    echo "retrying collect with TORCH_LIB (no OpenBLAS)" >&2
    ORGANIC_LIB="$TORCH_LIB" "$PY" organic/bench_train.py collect "$BATCH" --games "$GAMES" --slots 256 --go-threads "$GTH" --go "$A4_GO" | tee -a "$LOG"
  fi
fi

DEV=$("$PY" -c "import torch; print('cuda' if torch.cuda.is_available() else 'mps' if getattr(torch.backends, 'mps', None) and torch.backends.mps.is_available() else 'cpu')")
BF16=$("$PY" -c "import torch; print('bfloat16' if torch.cuda.is_available() and torch.cuda.is_bf16_supported() else 'float16' if torch.cuda.is_available() else 'none')")
echo "== timing train_a4.update() on $DEV (Mac Mac baseline from exp 076: 34.9 s, ~86k games/h)"

run_one() {
  local label="$1"; shift
  echo "-- $label"
  ORGANIC_LIB="$TORCH_LIB" "$PY" organic/bench_train.py time "$BATCH" --ckpt "$A4_PT" --device "$DEV" "$@" | tee -a "$LOG"
}

run_one "warmup + breakdown (mb=2048, chunks=8, amp=none)" --minibatch 2048 --len-chunks 8 --amp none --breakdown 1
run_one "true wall (mb=2048, chunks=8, amp=none)"          --minibatch 2048 --len-chunks 8 --amp none --breakdown 0
run_one "larger mb (mb=4096, chunks=8, amp=none)"          --minibatch 4096 --len-chunks 8 --amp none --breakdown 0
if [ "$BF16" != "none" ]; then
  run_one "mixed precision (mb=2048, chunks=8, amp=$BF16)" --minibatch 2048 --len-chunks 8 --amp "$BF16" --breakdown 0
fi

echo "== saved -> $LOG"
