#!/bin/bash
# Exp 267: one declaration order for multi-creature attacks and blocks (experiments/2026-12-21_267_canonical-combat-order.md).
# Library liborganic-268.dylib (organic/run_268.sh build; Config canon_combat per model id).
#   bash organic/run_267.sh fork   # job 267-fork (Mac, whole machine): a8 + canon_combat vs a8 through 268's screen,
#                                  # attackers/blockers decisions only (the switch changes nothing else), seed 26701;
#                                  # then the raw diagnostic: a7 raw + canon vs a7 raw, RAW_PAIRS (5,000) held-out pairs
#   bash organic/run_267.sh raw    # job 267-raw (21 Dec, replaces the dropped fork screen): a7 raw + canon vs a7 raw,
#                                  # 10,000 held-out pairs, seed 26702. No harm: 95% low end above 0.490
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/267-canonical-combat-order; mkdir -p $OUT
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-268.dylib}
case "${1:?fork|raw}" in
  raw)
    CORES=$N $PY organic/fork_268.py raw --out $OUT --arm raw --cand '{"canon_combat": [true, false]}' \
      --pairs ${RAW_PAIRS:-10000} --seed 26702 --chunk 250 --parallel $(( 4 * N )) --hours ${HOURS:-0.5} ;;
  fork)
    CORES=$N $PY organic/fork_268.py run --out $OUT --arm canon --cand '{"canon_combat": [true, false]}' \
      --kinds attackers,blockers --p ${P:-0.5} --games ${GAMES:-3000} --hours ${HOURS:-1.3} --seed 26701 \
      --parallel $N --go-threads 2
    CORES=$N $PY organic/fork_268.py raw --out $OUT --arm raw --cand '{"canon_combat": [true, false]}' \
      --pairs ${RAW_PAIRS:-5000} --seed 26702 --chunk 250 --parallel $(( 4 * N )) ;;
esac
