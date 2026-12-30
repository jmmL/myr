#!/bin/bash
# Raw (no search) paired match that uses every core it is given: the pairs are cut into CORES shards, each played by
# one single-thread process (organic/avg_201.py match), then merged. Use this for new raw matches; organic/h2h.py
# plays one process and keeps about one core busy however many it is given (exp 218: 0.9 of 3 cores).
#   bash organic/raw_match.sh TAG NET.pt OPP.pt PAIRS SEED OUT_DIR
# Result: OUT_DIR/TAG_sSEED.json (score, ci95, pair_sd, sweep, loss, pairs). Resumable: finished shards are kept.
# Deals: held-out FDN decks of the raw ladders, the same deals for the same SEED and PAIRS. Run by the queue only.
set -euo pipefail
cd "$(dirname "$0")/.."
[ $# -eq 6 ] || { echo "usage: raw_match.sh TAG NET OPP PAIRS SEED OUT_DIR" >&2; exit 2; }
TAG=$1; NET=$2; OPP=$3; PAIRS=$4; SEED=$5; OUT=$6
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-154b.dylib}   # the corrected game, C forward
export DECK_RESULTS=${DECK_RESULTS:-0}
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
[ "$N" -gt "$PAIRS" ] && N=$PAIRS
mkdir -p "$OUT"
step=$(( (PAIRS + N - 1) / N ))
for ((a = 0; a < PAIRS; a += step)); do
  b=$(( a + step > PAIRS ? PAIRS : a + step ))
  [ -f "$OUT/shards/$TAG/s${SEED}_$(printf %06d $a)_$(printf %06d $b).npy" ] && continue
  echo "match --net $NET --opp $OPP --tag $TAG --seed $SEED --pairs $PAIRS --start $a --end $b --out $OUT"
done | xargs -P "$N" -L 1 sh -c 'CORES=1 nice -n 5 '"$PY"' organic/avg_201.py "$@" 2>>'"$OUT"'/shards.log' _
$PY organic/avg_201.py merge --out "$OUT" --tags "$TAG" --seed "$SEED" --pairs "$PAIRS"
