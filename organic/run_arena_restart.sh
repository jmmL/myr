#!/bin/bash
# Before a Battlesphere restart with new patches on wt-arena-next: their tests and a trial build, small enough to run beside a
# training job (two threads, one package at a time). It touches no running server and not its program. Only started by the queue.
#   DIRAC / GORGED / ORGANIC: the tests to run in each package (a regular expression)
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-arena-next; OUT=$ROOT/organic/runs/arena-next/restart; mkdir -p "$OUT"
export GOWORK=off GOFLAGS=-p=1 GOTOOLCHAIN=go1.27.4 GOMAXPROCS=${CORES:-2} GOMEMLIMIT=${GOMEMLIMIT:-900MiB}
[ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || { echo "$WT has uncommitted changes" >&2; exit 1; }
echo "engine $(git -C "$WT" log -1 --format='%h %s')"; rc=0
t() {  # package, tests
  local log=$OUT/$(basename "$1").log
  (cd "$WT" && nice -n 15 go test "$1" -run "$2" -count=1 -timeout 25m -v) > "$log" 2>&1 || rc=1
  echo "$1: $(grep -c '^--- PASS' "$log") passed, $(grep -c '^--- SKIP' "$log") skipped, $(grep -c '^--- FAIL' "$log") failed"
  grep -E '^--- (FAIL|SKIP)|^FAIL|^panic|cannot|undefined' "$log" | head -8 | cut -c1-240
  grep -q '^--- PASS' "$log" || rc=1
}
t ./dirac "${DIRAC:-TestKeep}"
t ./server/gorged "${GORGED:-TestHumanKeepBest|TestNewGame}"
t ./organic "${ORGANIC:-Panic}"
BUILD_ONLY=1 LAN=0 PORT=8098 GORGE=$WT BIN=$OUT/playaline-trial MODFILE=$OUT/go.trial.mod nice -n 15 ./play/play-aline.sh > "$OUT/build.log" 2>&1 \
  && echo "trial build ok" || { rc=1; echo "trial build failed"; tail -8 "$OUT/build.log"; }
[ $rc = 0 ] && echo PASS; exit $rc
