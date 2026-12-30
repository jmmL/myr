#!/bin/bash
# Exp 329: a9 against hand-written, rule-based bots (experiments/2026-12-24_329_rule-based-bots.md).
#   hbot   gorge's own heuristic bot on our engine (organic/match_329.py). ARM=raw|open|search|all
#   mad    XMage's minimax bot "Mad" in XMage (tools/a9-xmage/match.py). ARM=raw|search; BOT=c1 OUT=organic/runs/367-mad: exp 367
#   read-mad   the two arms against Mad only, from OUT
#   read   both parts, from the folders the Kaggle parts were collected in
# One part of a match: pairs PAIR_START-PAIR_END of the block PAIRS=lo-hi, one game per core, HOURS at most.
# Runs from the Kaggle package that tools/a9-xmage/pack.sh makes. No network, no Mac compute, nothing published.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${OUT:-organic/runs/329-rule-bots}
BOT=${BOT:-a9}
PY=${PY:-draft-zero/.venv/bin/python}; [ -x "$PY" ] || PY=python3
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
part() {
  PAIRS=${PAIRS:?set PAIRS=lo-hi}; lo=${PAIRS%%-*}; hi=${PAIRS##*-}
  a=$(( lo + ${PAIR_START:-0} )); b=$(( lo + ${PAIR_END:-$(( hi - lo ))} )); [ "$b" -le "$hi" ] || b=$hi
}
case "${1:?hbot|mad|read|read-mad}" in
hbot)
  part
  export ORGANIC_GONET=vec DECK_RESULTS=0 ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic.so}
  play() {   # arm, from, to
    local rc=0
    $PY organic/match_329.py play --arm "$1" --from "$2" --to "$3" --workers "$N" --hours "${HOURS:-8.7}" || rc=$?
    [ $rc = 0 ] || [ $rc = 3 ] || exit $rc   # 3: out of time; the pairs played count
  }
  if [ "${ARM:?raw, open, search or all}" != all ]; then play "$ARM" $a $b
  else   # the two arms without search take minutes: the first part plays them whole
    if [ $a = 0 ]; then play raw 0 0; play open 0 0; fi
    play search $a $b
  fi ;;
mad)
  part
  RT=${XMAGE:-$PWD/xmage}
  $PY -c 'import jsonschema, psutil, sys; assert sys.version_info >= (3, 11), sys.version'
  chmod +x "$RT/agent" "$RT"/runtime/jdk/bin/*
  [ -f "$RT/runtime/jars/classes.jsa" ] || $PY tools/a9-xmage/launch.py prepare --runtime "$RT/runtime"
  export ORGANIC_GONET=vec   # the fast forward; the host hands its environment to the bot
  $PY tools/a9-xmage/match.py play --runtime "$RT/runtime" --agent "$RT/agent" --root . --bot "$BOT" --arm "${ARM:?raw or search}" \
    --from $a --to $b --out "$OUT/mad/$ARM/p_${a}_$b" --work "${TMPDIR:-/tmp}/a9-work" --workers "$N" --hours "${HOURS:-8.7}" ;;
read|read-mad)
  [ "$1" = read-mad ] || $PY organic/match_329.py read --out "$OUT"
  parts() { find "$OUT" -path "*/mad/$1/p_*/meta.json" -exec dirname {} \; | sort; }
  $PY tools/a9-xmage/match.py read --out $(parts raw) > "$OUT/result_mad_raw.json"
  $PY tools/a9-xmage/match.py read --out $(parts search) --against $(parts raw) > "$OUT/result_mad_search.json"
  [ "$1" = read-mad ] || $PY organic/match_329.py summary --out "$OUT" ;;
*) echo "usage: run_329.sh hbot|mad|read|read-mad" >&2; exit 2 ;;
esac
