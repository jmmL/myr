#!/bin/bash
# Exps 261, 262, 263, 265 (21 Dec): a8 search speed-ups that must leave every move unchanged.
# gorge claude/261-265 594c77ecec (private gorge/claude/261-265) = claude/245-unify 25a112843d + three Config switches, all off by
# default: look_cross_batch (261, look261.go), look_world_once (262, look262.go), cache_key263 (263, cache263.go).
# 265 builds that same tree twice, -pgo=off and -pgo=<a8 CPU profile>, after collecting the profile itself.
#   bash organic/run_26x.sh 261 build   # job 261-build (Mac, 4 cores): worktree, identity tests, liborganic-261.dylib
#   bash organic/run_26x.sh 26N bench   # jobs 261/262/263-bench (Mac, exclusive): organic/bench_26x.py --exp 26N
#   bash organic/run_26x.sh 265 build   # job 265-build (Mac, exclusive): profile on deals 400.., -pgo off/on libs, lockstep
#   bash organic/run_26x.sh 265 bench   # job 265-bench (Mac, exclusive)
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
EXP=${1:?261|262|263|265|279}; STEP=${2:?build|bench}
G261=${G261:-594c77ecec0dd7f184a07ca297abdbf8e32533b4}            # gorge claude/261-265 tip these jobs were written against (checked at build)
WT=$ROOT/wt-261
B261=organic/runs/261-worker-value-batches/build.json
case $EXP in
  261) OUT=organic/runs/261-worker-value-batches ;; 262) OUT=organic/runs/262-reuse-dealt-world ;;
  263) OUT=organic/runs/263-value-cache-inputs ;; 265) OUT=organic/runs/265-profile-guided-build ;;
  279) OUT=organic/runs/279-round-end-balance; G261=${G279:-d7efe0607e6581304088fb40a23b8f932c269520}; WT=$ROOT/wt-279 ;;
  *) echo "unknown exp $EXP" >&2; exit 2 ;;
esac
mkdir -p "$OUT"
export CGO_ENABLED=1 GOFLAGS= GOTOOLCHAIN=go1.27.4

worktree() { # the pinned 261-265 tree at $WT
  git -C gorge-dz fetch -q private gorge/claude/261-265 gorge/claude/279
  if [ ! -d "$WT" ]; then git -C gorge-dz worktree add --detach "$WT" "$G261"; else git -C "$WT" checkout -q --detach "$G261"; fi
  [ "$(git -C "$WT" rev-parse HEAD)" = "$(git -C gorge-dz rev-parse "$G261")" ] || { echo "worktree not at $G261" >&2; exit 1; }
  [ -e "$WT/.cards" ] || ln -s ../gorge-up/.cards "$WT/.cards"
}
sha() { shasum -a 256 "$1" | cut -d' ' -f1; }
pinned() { # pinned LIB JSON KEY: LIB's sha must be the one its build job recorded
  local want; want=$($PY -c "import json,sys;print(json.load(open(sys.argv[1]))[sys.argv[2]])" "$2" "$3")
  [ "$(sha "$1")" = "$want" ] || { echo "$1 sha $(sha "$1") != recorded $want ($2)" >&2; exit 3; }
}
build() { # build OUTLIB [go build flags...]
  local lib=$1; shift
  (cd "$WT" && go build -trimpath -buildvcs=false -buildmode=c-shared "$@" -o "$ROOT/$lib.tmp" ./organic/cmd/liborganic)
  for k in look_cross_batch look_world_once cache_key263 playout_batch look_cache_mb; do
    LC_ALL=C grep -aq $k "$ROOT/$lib.tmp" || { echo "$lib lacks $k" >&2; exit 1; }
  done
  mv "$ROOT/$lib.tmp" "$ROOT/$lib"; rm -f "$ROOT/${lib%.dylib}.h"
}
ref252() { # exp 252's library (the Mac crown speed build), pinned as in run_258.sh, for the lockstep's record
  local pin=${PIN_252:-7d4f2718908a561dcfcd178ada78a5b8c71653225dbd0608bc3ecea6df44159b}
  if [ -f organic/liborganic-252.dylib ] && [ "$(sha organic/liborganic-252.dylib)" = "$pin" ]; then echo ""; else echo "--no-ref"; fi
}

case "$EXP:$STEP" in
  261:build)
    export GOMAXPROCS=$N
    worktree; cd "$WT"; git log --oneline -5; go version
    go vet ./organic/
    make dirac-tables
    # identity on the exact loop kernel: every switch alone and together leaves games, searches and looks unchanged
    go test -count=1 -timeout 90m -v -run 'TestLookCrossBatch261|TestLookWorldOnce262|TestValueIgnoresOptions263|TestCacheKey263|TestLookBatch252|TestLookCache251|TestPlayoutBatch252|TestPlayoutCache142|TestProf254Counters' \
      ./organic/ > "$ROOT/$OUT/build_tests.log" 2>&1 || { tail -80 "$ROOT/$OUT/build_tests.log"; exit 1; }
    grep -E "^(--- |ok|FAIL)|identical|cross-game|hits" "$ROOT/$OUT/build_tests.log"
    cd "$ROOT"; build organic/liborganic-261.dylib
    echo "{\"lib\": \"organic/liborganic-261.dylib\", \"sha256\": \"$(sha organic/liborganic-261.dylib)\", \"gorge\": \"$G261\"}" | tee "$B261" ;;
  26[123]:bench)
    pinned organic/liborganic-261.dylib "$B261" sha256
    # 261 first replays the request sizes on this machine's forward: stop if 16-32 rows cannot buy 8% end to end
    if [ "$EXP" = 261 ]; then $PY organic/replay_261.py --lib organic/liborganic-261.dylib --out "$OUT/replay.json" || exit 0; fi
    DECK_RESULTS=0 $PY organic/bench_26x.py --exp "$EXP" --cores "$N" $(ref252) --budget-min "${BUDGET_MIN:-20}" ;;
  265:build)
    worktree
    export GOMAXPROCS=$N
    build organic/liborganic-265off.dylib -pgo=off
    # the profile: a8 on the crown speed path, deals 400.. (disjoint from the debug deals 100-111 and timing deals 300..)
    PROF=$OUT/prof; rm -rf "$PROF"; mkdir -p "$PROF"
    ORGANIC_PPROF=cpu ORGANIC_PPROF_DIR=$PROF ORGANIC_LIB=organic/liborganic-265off.dylib ORGANIC_GONET=c CORES=$N \
      $PY -c "import sys; sys.path.insert(0, 'organic'); import bench_26x as b; from pathlib import Path; \
print(b.run('organic/liborganic-265off.dylib', 'c', {}, Path('$OUT/shards/profile.jsonl'), (400, 400 + int('${PROF_PAIRS:-3}')), $N))"
    go tool pprof -proto organic/liborganic-265off.dylib "$PROF"/cpu-*.pprof > "$OUT/default.pgo"
    go tool pprof -top -nodecount=25 organic/liborganic-265off.dylib "$OUT/default.pgo" | tee "$OUT/profile_top.txt"
    build organic/liborganic-265.dylib -pgo="$ROOT/$OUT/default.pgo"
    echo "{\"lib\": \"organic/liborganic-265.dylib\", \"sha256\": \"$(sha organic/liborganic-265.dylib)\", \"off\": \"organic/liborganic-265off.dylib\", \"off_sha256\": \"$(sha organic/liborganic-265off.dylib)\", \"pgo\": \"$OUT/default.pgo\", \"pgo_sha256\": \"$(sha "$OUT/default.pgo")\", \"gorge\": \"$G261\"}" | tee "$OUT/build.json" ;;
  265:bench)
    pinned organic/liborganic-265.dylib "$OUT/build.json" sha256
    pinned organic/liborganic-265off.dylib "$OUT/build.json" off_sha256
    # PGO may inline differently, and arm64 then fuses x*y+z differently: the lockstep (loop kernel, every Go float
    # path) must show identical games before any time counts
    DECK_RESULTS=0 $PY organic/bench_26x.py --exp 265 --cores "$N" $(ref252) --budget-min "${BUDGET_MIN:-20}" ;;
  279:build)
    # gorge claude/279 = claude/261-265 + Config playout_fair_share (play-outs per worker capped at its round share)
    export GOMAXPROCS=$N
    worktree; cd "$WT"; git log --oneline -3; go version
    go vet ./organic/
    make dirac-tables
    go test -count=1 -timeout 60m -v -run 'TestPlayoutFairShare279|TestPlayoutBatch252|TestLookBatch252|TestPlayoutGoRows' \
      ./organic/ > "$ROOT/$OUT/build_tests.log" 2>&1 || { tail -80 "$ROOT/$OUT/build_tests.log"; exit 1; }
    grep -E "^(--- |ok|FAIL)|identical" "$ROOT/$OUT/build_tests.log"
    cd "$ROOT"; build organic/liborganic-279.dylib
    echo "{\"lib\": \"organic/liborganic-279.dylib\", \"sha256\": \"$(sha organic/liborganic-279.dylib)\", \"gorge\": \"$G261\"}" | tee "$OUT/build.json" ;;
  279:bench)
    pinned organic/liborganic-279.dylib "$OUT/build.json" sha256
    DECK_RESULTS=0 $PY organic/bench_26x.py --exp 279 --cores "$N" $(ref252) --budget-min "${BUDGET_MIN:-20}" ;;
  *) echo "usage: $0 261 build | 26[123] bench | 265 build | 265 bench | 279 build | 279 bench" >&2; exit 2 ;;
esac
