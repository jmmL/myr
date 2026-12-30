#!/bin/bash
# Exp 239's fresh game build (21 Dec): gorge claude/239-fresh 29cf4b0607 = organic-local 373b67fcd2 (MH3 fixes to 21 Dec)
# + claude/245-unify 893ee496b0 + 284b's FDN fixes + a test fix. And lib 248b = the same engine + claude/248 (per-set
# closed lists), for the searched MH3 match on 239's network. Only ever started by the queue.
#   bash organic/build_239.sh build       # job 239-build: worktree wt-239, Go tests, organic/liborganic-239.dylib
#   bash organic/build_239.sh deckcheck   # job 239-deckcheck: every MH3 and FDN pool deck still sets up (pools unchanged)
#   bash organic/build_239.sh build248b   # job 248b-build: worktree wt-248b, Go tests, organic/liborganic-248b.dylib
#   bash organic/build_239.sh build248c   # job 248c-build: worktree wt-248c = 248b + the seen-card dealer fix and the MH3
#                                         # hidden-card test (needs 248-smoke-b's filtered deck list), liborganic-248c.dylib
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; OUT=$ROOT/organic/runs/239-mh3-joint; PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
mkdir -p "$OUT"
make_lib() {  # tag commit branch tests
  local tag=$1 rev=$2 branch=$3 tests=$4 wt=$ROOT/wt-$1 lib=organic/liborganic-$1.dylib
  export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N
  git -C gorge-dz cat-file -e "$rev^{commit}" 2>/dev/null || git -C gorge-dz fetch -q private "gorge/$branch"
  if [ ! -d "$wt" ]; then git -C gorge-dz worktree add --detach "$wt" "$rev"; else git -C "$wt" checkout -q --detach "$rev"; fi
  [ -e "$wt/.cards" ] || ln -s ../gorge-up/.cards "$wt/.cards"
  cd "$wt"
  [ "$(git rev-parse HEAD)" = "$rev" ] || { echo "$wt is not at $rev" >&2; exit 1; }
  make dirac-tables
  git diff --quiet -- dirac/cardset/pools || { echo "card ids moved: networks would misread cards" >&2; exit 1; }
  go vet ./organic/ ./organic/cmd/liborganic
  ORGW=$ROOT/organic/runs/069-speed/a3.orgw go test -count=1 -timeout 40m -v -run "$tests" ./organic/ \
    > "$OUT/build_${tag}_test.log" 2>&1 || { grep -v PANIC_REPLAY "$OUT/build_${tag}_test.log" | tail -60 | cut -c1-400; exit 1; }
  grep -E "^(--- |ok|FAIL)" "$OUT/build_${tag}_test.log"
  go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ROOT/$lib.tmp" ./organic/cmd/liborganic
  mv "$ROOT/$lib.tmp" "$ROOT/$lib"; rm -f "$ROOT"/organic/liborganic-$tag.dylib*.h
  echo "{\"lib\": \"$lib\", \"gorge\": \"${rev:0:10}\", \"branch\": \"$branch\"}" | tee "$OUT/build_$tag.json"
}
CORE='TestUnionPoolKeepsFDN|TestMH3PoolKeepsFDNBLB|TestCardsXStableAcrossPools|TestSearchSlotRecoversEnginePanic|TestStepRecoversEnginePanic|TestPanicStop|TestPlayoutWorkers|HiddenSwap'
case "${1:?build|deckcheck|build248b|build248c}" in
  build) make_lib 239 29cf4b0607fdd666fb7d8f360b1da3387ba937e3 claude/239-fresh "$CORE|TestGoNetC\$" ;;
  build248b) make_lib 248b 391d73fa66ac1f68d4f4a15029e8a905f8b1c50e claude/248b "$CORE|TestBelief.*248" ;;
  build248c)
    export MH3_POOL=$ROOT/draft-zero/data/gorge-mh3/pool.tsv BELIEF_POOL=$ROOT/organic/runs/248-mh3-search-readiness/smoke-b/belief/mh3/pool.tsv
    make_lib 248c 6f8b2d959ca22171e20ca8da5c008f1efa5fc80f claude/248c "$CORE|TestBelief.*248|TestWorldsHidden248|TestSeenCardsStayInWorlds"
    for t in TestWorldsHidden248 TestSeenCardsStayInWorlds; do
      grep -q -e "^--- PASS: $t " "$OUT/build_248c_test.log" || { echo "$t did not pass" >&2; rm -f "$ROOT/organic/liborganic-248c.dylib"; exit 1; }
    done
    grep -A3 "worlds unchanged" "$OUT/build_248c_test.log" | cut -c1-400 ;;
  deckcheck)  # deckcheck_220 writes its result beside the pool: give it copies, so the pools and their records stay
    export ORGANIC_LIB=$ROOT/organic/liborganic-239.dylib ORGANIC_PLCTR=1 ORGANIC_SET=fdnblbmh3 GORGE_CARDS=${GORGE_CARDS:-$ROOT/wt-239/.cards} CORES=$N
    for p in gorge-mh3 gorge; do
      d=$OUT/deckcheck/$p; mkdir -p "$d"
      cp "draft-zero/data/$p/pool.tsv" "$d/pool.tsv"; ln -sfn "$ROOT/draft-zero/data/$p/decks" "$d/decks"
      $PY organic/deckcheck_220.py "$d/pool.tsv" --cross 5000 | cut -c1-600
    done
    $PY - "$OUT/deckcheck" <<'PYEOF'
import json, sys
from pathlib import Path
r = {p: json.loads((Path(sys.argv[1]) / p / "deckcheck.json").read_text()) for p in ("gorge-mh3", "gorge")}
bad = {p: d["refused_alone"] for p, d in r.items() if d["refused_alone"]}
print({p: (d["decks"], d["refused_alone"], d["cross_refused"], d["cross_pairs"]) for p, d in r.items()})
sys.exit(f"pool decks the new build refuses: {bad}" if bad else 0)
PYEOF
    ;;
esac
