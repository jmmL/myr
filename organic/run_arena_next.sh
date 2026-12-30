#!/bin/bash
# The arena's next engine (wt-arena-next, branch claude/arena-next): the arena's own changes + 297's engine + next-engine 0014-0021
# (handoff/2026-12-23/310_APPLY.md). Only ever started by the queue.
#   build   card tables, web client, the merged code's tests, the rules scenarios again (the merge touches dirac/mana.go), the program
#   games   a test arena on its own port and data folder: one full game on each card set
#   time    the same games on the old and the new arena, one after the other, on a quiet Mac
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-arena-next; OLD=$ROOT/wt-arena-ux; OUT=$ROOT/organic/runs/arena-next; PY=${PY:-draft-zero/.venv/bin/python}
GC=$ROOT/organic/runs/next-engine-check/gorge-compliance
N=${CORES:-5}; N=${N%.*}
mkdir -p "$OUT"
export GOWORK=off GOFLAGS= GOTOOLCHAIN=go1.27.4
arena() {   # arena <name> <engine> <port> [VAR=value ...]: starts a test arena, sets $pid
  local name=$1 eng=$2 port=$3; shift 3
  if lsof -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then echo "port $port busy" >&2; exit 2; fi
  mkdir -p "$OUT/$name-data"
  env "$@" BIN="$OUT/playaline-$name" MODFILE="$OUT/go.$name.mod" GORGE="$eng" PORT="$port" LAN=0 ./play/play-aline.sh -dir "$OUT/$name-data" > "$OUT/arena-$name.log" 2>&1 &
  pid=$!
  trap 'kill $pid 2>/dev/null || true' EXIT
  for _ in $(seq 1 600); do
    curl -fs -o /dev/null "http://127.0.0.1:$port/api/decks" && return
    kill -0 $pid 2>/dev/null || { echo "the $name arena died" >&2; tail -15 "$OUT/arena-$name.log" >&2; exit 1; }
    sleep 1
  done
  echo "the $name arena did not come up" >&2; exit 1
}
down() { kill $pid; wait $pid 2>/dev/null || true; trap - EXIT; }
case "${1:?build|games|time}" in
  build)
    export GOMAXPROCS=$N
    [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || { echo "$WT has uncommitted changes" >&2; exit 1; }
    git -C "$WT" diff --quiet arena-ux-polish -- web || { echo "the web client changed: build it" >&2; exit 1; }
    [ -e "$WT/.cards" ] || ln -s ../gorge-up/.cards "$WT/.cards"
    cp -R "$OLD/server/gorged/webdist/." "$WT/server/gorged/webdist/"
    cd "$WT"
    nice -n 5 make dirac-tables > "$OUT/tables.log" 2>&1 || { tail -20 "$OUT/tables.log"; exit 1; }
    git diff --quiet -- dirac/cardset/pools || { echo "card ids moved: networks would misread cards" >&2; exit 1; }
    go vet ./organic/ ./dirac/adapter/
    rc=0; nice -n 5 go test -count=1 -timeout 60m -v ./dirac/adapter/ > "$OUT/adapter.log" 2>&1 || rc=1
    T='TestArena|TestCacheKey128|TestCache310Full|TestDropRule310|TestLookCache251|TestPlayoutCache142|TestPlayoutBatch252|TestPlayoutEarlyStop|FairShare'
    nice -n 5 go test -count=1 -timeout 60m -v -run "$T" ./organic/ > "$OUT/organic.log" 2>&1 || rc=1
    GORGE_COMPLIANCE=$GC nice -n 5 go test -count=1 -timeout 60m -v -run 'TestScenarioBridge|TestCompareRatchet' ./dirac/oracle/scensuite > "$OUT/scen.log" 2>&1 || rc=1
    for f in adapter organic scen; do echo "$f: $(grep -c '^--- PASS' "$OUT/$f.log" || true) passed, $(grep -c '^--- SKIP' "$OUT/$f.log" || true) skipped"; grep -E '^ *--- FAIL|^FAIL|^panic' "$OUT/$f.log" | head -20 || true; done
    if [ $rc != 0 ]; then
      bad=$(grep -hoE '^--- FAIL: \w+' "$OUT/adapter.log" | awk '{print $3}' | paste -sd'|' -)
      [ -z "$bad" ] || { echo "the failing adapter tests on the old arena engine:"; cd "$OLD"; go test -count=1 -timeout 30m -v -run "^($bad)\$" ./dirac/adapter/ 2>&1 | grep -E '^--- |^ok|^FAIL' || true; }
      exit 1
    fi
    echo "PASS" ;;
  games)
    export GOMAXPROCS=$N
    arena next "$WT" 8099
    rm -f "$OUT/games.jsonl"; rc=0
    $PY organic/arena_game.py play --server http://127.0.0.1:8099 --set FDN --bot c1-po --seeds "${SEEDS:-1}" --out "$OUT/games.jsonl" --limit 2400 || rc=1
    $PY organic/arena_game.py play --server http://127.0.0.1:8099 --set MH3 --bot mh3-c1-po --seeds "${SEEDS:-1}" --out "$OUT/games.jsonl" --limit 2400 || rc=1
    down
    grep -iE 'panic|error|refused|stall' "$OUT/arena-next.log" | cut -c1-300 | head -20 || true
    exit $rc ;;
  time)
    for arm in old next vec; do
      rm -f "$OUT/${TIMES:-time}-$arm.jsonl"
      case $arm in old) arena old "$OLD" 8098 FAST=0 ORGANIC_GONET=c ;; next) arena next "$WT" 8099 ORGANIC_GONET=c ;; vec) arena vec "$WT" 8099 ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1 ;; esac
      port=8099; [ $arm != old ] || port=8098
      for x in ${BOTS:-FDN:c1-po MH3:mh3-c1-po}; do
        $PY organic/arena_game.py play --server http://127.0.0.1:$port --set "${x%%:*}" --bot "${x##*:}" --seeds "${SEEDS:-11-16}" --out "$OUT/${TIMES:-time}-$arm.jsonl" --limit 1200 || true
      done
      down
    done
    echo "new engine against old"; $PY organic/arena_game.py read "$OUT/${TIMES:-time}"-{old,next}.jsonl
    echo "new engine with vecblas against new engine"; $PY organic/arena_game.py read "$OUT/${TIMES:-time}"-{next,vec}.jsonl ;;
esac
