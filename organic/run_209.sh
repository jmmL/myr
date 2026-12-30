#!/bin/bash
# Exp 209: anatomy of the look-ahead player's gain, and a selective look (experiments/2026-12-18_209_lookahead-anatomy.md).
# Library organic/liborganic-209.dylib (organic/build_209.sh). a7 on both seats, everything in Go; model 0 looks
# (202's pick, tau 0.03, 4 worlds). Single-thread shards via xargs (CORES of them, GAMES games each, as 202-s1's
# final run), resumable: a shard whose .npy exists is skipped. Only ever started by the queue.
#
#   bash organic/run_209.sh anat      # ANAT_PAIRS (20,000) training-deck pairs, seed 22090, every looked model-0
#                                     #   decision logged and forked -> anat/; then analyse -> anatomy.json/.md, rule.json
#   bash organic/run_209.sh analyse   # the analysis alone (from existing logs)
#   bash organic/run_209.sh raw       # held-out arms vs a7 raw, RAW_PAIRS (10,000) each, seed 22091: full, sel
#                                     #   (rule.json), k8, greedy -> raw/result.json
set -euo pipefail
cd "$(dirname "$0")/.."
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-209.dylib}
export DECK_RESULTS=${DECK_RESULTS:-0}
OUT=${OUT:-organic/runs/209-lookahead-anatomy}
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-7}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
G=${GAMES:-16}
mkdir -p "$OUT"

shards() {  # mode sub tag seed pairs k -> one task per shard not yet done
  local mode=$1 sub=$2 tag=$3 seed=$4 pairs=$5 k=$6 step a b
  step=$(( (pairs + k - 1) / k ))
  for ((a = 0; a < pairs; a += step)); do
    b=$(( a + step > pairs ? pairs : a + step ))
    [ -f "$OUT/$sub/shards/$tag/s${seed}_$(printf %06d $a)_$(printf %06d $b).npy" ] && continue
    echo "$mode --out $OUT --tag $tag --seed $seed --pairs $pairs --start $a --end $b --games $G"
  done
}
run_tasks() { xargs -P "$N" -L 1 sh -c 'CORES=1 nice -n 5 '"$PY"' organic/look_209.py "$@" 2>>'"$OUT"'/shards.log' _; }

case "${1:?anat|analyse|raw}" in
  anat)
    P=${ANAT_PAIRS:-20000}
    shards anat anat full 22090 $P $(( 4 * N )) | run_tasks
    $PY organic/look_209.py analyse --out $OUT
    gzip -f $OUT/anat/logs/*.jsonl ;;  # ~0.5 GB of text; the analysis reads .jsonl.gz too
  analyse)
    $PY organic/look_209.py analyse --out $OUT ;;
  raw)
    P=${RAW_PAIRS:-10000}
    [ -f "$OUT/rule.json" ] || { echo "no $OUT/rule.json (run anat first)" >&2; exit 1; }
    { for t in full sel k8 greedy; do shards raw raw $t 22091 $P $(( 2 * N )); done; } | run_tasks
    $PY organic/look_209.py merge --out $OUT --tags full,sel,k8,greedy --seed 22091 --pairs $P ;;
esac
