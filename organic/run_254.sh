#!/bin/bash
# Exp 254: Go pprof + counters in the engine library (gorge 394d002806 pprof, 04db7467aa counters, on top of
# claude/252-a8-speed; also cherry-picked into the 245 merge). Switch: ORGANIC_PPROF=cpu,allocs (or all, heap, mutex,
# block, goroutine), ORGANIC_PPROF_DIR (default organic/runs/pprof/<QUEUE_JOB_ID>/), ORGANIC_PPROF_SEGMENT=60 for
# long jobs. Read a profile: go tool pprof -top organic/liborganic-254.dylib organic/runs/pprof/<job>/cpu-*.pprof
#   bash organic/run_254.sh build      # job 254-build (Mac, 4 cores): worktree, the pprof test, organic/liborganic-254.dylib
#   bash organic/run_254.sh overhead   # job 254-overhead (Mac, alone): a8 search off / on, identity, profile tops
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-254; OUT=organic/runs/254-pprof; LIB=${LIB254:-organic/liborganic-254.dylib}
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
REV=04db7467aa   # 394d002806 pprof + 04db7467aa counters (ORGANIC_PPROF=counters)
BUNDLE=${BUNDLE:-$OUT/gorge-254-pprof.bundle}   # from the project files (cloud thread) when the branch isn't on private
mkdir -p "$OUT"
case "${1:?build|overhead}" in
  build)
    export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N
    if ! git -C gorge-dz cat-file -e $REV^{commit} 2>/dev/null; then
      if [ -f "$BUNDLE" ]; then git -C gorge-dz fetch -q "$ROOT/$BUNDLE" claude/254-pprof
      else git -C gorge-dz fetch -q private gorge/claude/254-pprof; fi
    fi
    if [ ! -d "$WT" ]; then git -C gorge-dz worktree add --detach "$WT" $REV; else git -C "$WT" checkout -q --detach $REV; fi
    cd "$WT"; git log --oneline -2
    [ -e .cards ] || ln -s ../gorge-up/.cards .cards
    go vet ./organic/cmd/liborganic/
    make dirac-tables
    { go test -count=1 -run Pprof -v ./organic/cmd/liborganic/ && \
      go test -count=1 -timeout 30m -run 'TestProf254' -v ./organic/; } > "$ROOT/$OUT/build_tests.log" 2>&1 || \
      { tail -40 "$ROOT/$OUT/build_tests.log"; exit 1; }
    grep -q -- "--- SKIP" "$ROOT/$OUT/build_tests.log" && { echo "[254] a test skipped" >&2; exit 1; }
    grep -E "^(--- |ok|FAIL)" "$ROOT/$OUT/build_tests.log"
    go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ROOT/$LIB.tmp" ./organic/cmd/liborganic
    for k in org_pprof_stop counters-%d.json playout_batch look_cache_mb; do
      LC_ALL=C grep -aq "$k" "$ROOT/$LIB.tmp" || { echo "library lacks $k" >&2; exit 1; }
    done
    mv "$ROOT/$LIB.tmp" "$ROOT/$LIB"; rm -f "$ROOT"/organic/liborganic-254.dylib*.h
    echo "{\"lib\": \"$LIB\", \"gorge\": \"$(git rev-parse --short=10 HEAD)\"}" | tee "$ROOT/$OUT/build.json" ;;
  overhead)
    DECK_RESULTS=0 ORGANIC_LIB=$LIB $PY organic/pprof_254.py --lib $LIB --cores $N --out $OUT --path "${PATH254:-fast252}" ;;
esac
