#!/bin/bash
# Exp 334's matches, without search, after 334-colab (which organic/cloud/colab_334.py runs). About 230,000 pairs, 2 hours on the Mac.
#   score   every match of read_334.py's plan (finished ones are kept), then the reading -> organic/runs/334-scaling/score/g<games>/result.json
# ORGANIC_LIB: this Mac's library built from the same source as setup_334.json's engine.
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=organic/runs/334-scaling; RUN=${RUN:-$BASE/run}
last=$(find "$RUN/curve" -name 'g0*.pt' 2>/dev/null | sed 's/.*\/g//; s/\.pt$//' | sort | tail -1)
O=${OUT:-$BASE/score}/g${last:-none}   # a folder for each length: a run that went on is scored anew
PY=${PY:-draft-zero/.venv/bin/python}
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1
case "${1:-}" in
score)
  : "${ORGANIC_LIB:?name the game library}"
  [ -n "${FORCE:-}" ] || grep -Eq '"phase": "(done|stopped|too slow|failed)"' "$RUN/state.json" \
    || { echo "[334] $RUN/state.json does not say that the training has ended. If it has (units used up), run this with FORCE=1" >&2; exit 1; }
  for x in $($PY -c 'import json; print(*json.load(open("organic/setup_334.json"))["match_extra"])'); do
    LC_ALL=C grep -aq "$x" "$ORGANIC_LIB" || { echo "[334] $ORGANIC_LIB does not know $x and would ignore it" >&2; exit 1; }
  done
  $PY organic/read_334.py plan "$RUN" "$O"
  while IFS=$'\t' read -r tag net opp pairs seed set <&3; do
    [ ! -s "$O/${tag}_s$seed.json" ] || continue
    if [ "$set" = mh3 ]; then export MATCH_DECK_POOL=draft-zero/data/gorge-mh3/pool.tsv; elif [ -n "${FDN_EVAL:-}" ]; then export MATCH_DECK_POOL=$FDN_EVAL; else unset MATCH_DECK_POOL; fi
    # this run's saves and its start play with the run's switches; a9's network never learned them
    MATCH_EXTRA=$($PY -c 'import json, sys; print(json.dumps(json.load(open("organic/setup_334.json"))["match_extra_a9" if sys.argv[1] == "a9-fdn" else "match_extra"]))' "$tag") \
      bash organic/raw_match.sh "$tag" "$net" "$opp" "$((pairs / ${SHRINK:-1}))" "$seed" "$O"
  done 3< "$O/plan.tsv"
  $PY organic/read_334.py read "$O" ;;
*) echo "usage: run_334.sh score" >&2; exit 2 ;;
esac
