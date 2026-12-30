#!/bin/bash
# Exp 298 (experiments/2026-12-22_298_mh3-search-j2.md): MH3 search on J2, and the engine build it needs.
# Second build, 23 Dec: liborganic-298b.dylib = the first (88ece3e2a8) + autopay-extracost.patch, in worktree wt-298b, results in
# $OUT/b. The first one crashed in 2 of 6 games; its library, logs and rules-test results stay as the comparison.
# The first library, liborganic-298.dylib = gorge claude/298-build = claude/248c 6f8b2d959c + the autopay fix (flashlife-autopay.patch) + the
# card-pair change (pair-stops.patch) + 267's empty-menu fix + a stack for every crash + stopped games counted and
# stall_skip (organic/stops298.go) + 295's vector forward.
#   bash organic/run_298.sh build    # job 298b-build: worktree wt-298b, Go tests, the library
#   bash organic/run_298.sh oracle   # job 298b-oracle: the whole dirac/oracle suite on the same tree
#   bash organic/run_298.sh same     # job 298b-same: a8 (FDN) and J2 (MH3) with search play the same games on 248c and 298
#   bash organic/run_298.sh crashes  # job 298b-crashes: 248's three crashed pairs again, on 248c and on 298
#   bash organic/run_298.sh smoke    # job 298b-smoke: 40 MH3 pairs, read for crashes, stops and refusals only
#   bash organic/run_298.sh matchA | matchB   # the two matches (rules in the report)
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; OUT=organic/runs/298-mh3-search-j2; B=$OUT/b; WT=$ROOT/wt-298b; PY=${PY:-draft-zero/.venv/bin/python}
REV=${REV298:-86a72ea191}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
OLD=$ROOT/organic/liborganic-248c.dylib; NEW=$ROOT/organic/liborganic-298b.dylib
M2=organic/runs/234-mh3-adaptation/M2/final.orgw; J2=organic/runs/239-mh3-joint/J2/final.orgw
DEALER='"unbiased_deal": true, "seen_worlds": true'
mkdir -p "$OUT" "$B"
mh3() { ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 $PY organic/search_248.py match --parallel "$P" --go-threads 1 "$@"; }
tree() {
  git -C gorge-dz fetch -q private gorge/claude/298-build
  if [ ! -d "$WT" ]; then git -C gorge-dz worktree add --detach "$WT" "$REV"; else git -C "$WT" checkout -q --detach "$REV"; fi
  [ -e "$WT/.cards" ] || ln -s ../gorge-up/.cards "$WT/.cards"
  cd "$WT"; git log --oneline -7
  [ "$(git rev-parse HEAD)" = "$(git rev-parse "$REV^{commit}")" ] || { echo "$WT is not at $REV" >&2; exit 1; }
  export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
  make dirac-tables
  git diff --quiet -- dirac/cardset/pools || { echo "card ids moved: networks would misread cards" >&2; exit 1; }
}
case "${1:?build|oracle|same|crashes|smoke|matchA|matchB}" in
  build)
    tree
    export MH3_POOL=$ROOT/draft-zero/data/gorge-mh3/pool.tsv BELIEF_POOL=$ROOT/organic/runs/248-mh3-search-readiness/smoke-b/belief/mh3/pool.tsv
    go vet ./organic/ ./organic/cmd/liborganic
    T='TestUnionPoolKeepsFDN|TestMH3PoolKeepsFDNBLB|TestCardsXStableAcrossPools|TestSearchSlotRecoversEnginePanic|TestStepRecoversEnginePanic|TestPanicStop|TestPlayoutWorkers|HiddenSwap|TestBelief.*248|TestWorldsHidden248|TestSeenCardsStayInWorlds|TestCanon|298$|TestLook|TestPlayoutBatch252|TestVec|TestGoNetC$|TestGoNetRows|TestGoNetWant|TestGoNetDefault'
    ORGW=$ROOT/organic/runs/069-speed/a3.orgw go test -count=1 -timeout 40m -v -run "$T" ./organic/ > "$ROOT/$B/build_tests.log" 2>&1 \
      || { grep -v PANIC_REPLAY "$ROOT/$B/build_tests.log" | tail -60 | cut -c1-400; exit 1; }
    grep -E "^(--- |ok|FAIL)" "$ROOT/$B/build_tests.log"
    for t in TestWorldsHidden248 TestSeenCardsStayInWorlds TestStopsCounted298 TestFillStopped298 TestStallSkipSearch298 TestPanicInSearchLeavesNoRows298 TestCanonCombatDoneWithheld TestCanonCombatOff; do
      grep -q -e "^--- PASS: $t " "$ROOT/$B/build_tests.log" || { echo "$t did not pass" >&2; exit 1; }
    done
    go test -count=1 -timeout 30m -v -run 'TestLifeCostGrantedMana|TestComposedShapesGrantedMana' ./dirac/oracle/ > "$ROOT/$B/fix_tests.log" 2>&1 || { tail -40 "$ROOT/$B/fix_tests.log" | cut -c1-400; exit 1; }
    grep -E '^ *--- |casts of' "$ROOT/$B/fix_tests.log"
    go build -trimpath -buildvcs=false -buildmode=c-shared -o "$NEW.tmp" ./organic/cmd/liborganic
    for k in stall_skip opp_belief_pools canon_combat move_trace gonetCMode; do
      LC_ALL=C grep -aq $k "$NEW.tmp" || { echo "library lacks $k" >&2; exit 1; }
    done
    mv "$NEW.tmp" "$NEW"; rm -f "$ROOT"/organic/liborganic-298b*.h
    echo "{\"lib\": \"organic/liborganic-298b.dylib\", \"gorge\": \"$(git rev-parse --short=10 HEAD)\", \"sha256\": \"$(shasum -a 256 "$NEW" | cut -d' ' -f1)\"}" | tee "$ROOT/$B/build.json" ;;
  oracle)   # passes when nothing fails that the first build (88ece3e2a8, job 298-oracle) didn't fail too
    BASE=$ROOT/$OUT/oracle.log; LOG=$ROOT/$B/oracle.log
    [ -s "$OUT/oracle.json" ] || { echo "298-oracle, the comparison, has not finished" >&2; exit 1; }
    tree
    rc=0; GOMEMLIMIT=6GiB go test -count=1 -p 1 -parallel "$N" -timeout "${ORACLE_TIMEOUT:-170m}" -v ./dirac/oracle/ > "$LOG" 2>&1 || rc=$?
    "$ROOT/$PY" "$ROOT/organic/same_298.py" --oracle "$BASE" "$LOG" | tee "$ROOT/$B/oracle_new_failures.txt" ;;
  same)     # the exact loop kernel: no result depends on how rows are batched
    export ORGANIC_GONET=cloop ORGANIC_SPEED=0 P=$N
    D=$OUT/same; mkdir -p "$D"
    rm -rf "$D"/*_new.* "$D/mh3-new" "$D/same.json"
    PAIRS=${MH3_PAIRS:-120}
    for t in ref new; do   # ref: kept from an earlier run when library, seed and size are the same
      [ $t = ref ] && export ORGANIC_LIB=$OLD || export ORGANIC_LIB=$NEW
      L=$(shasum -a 256 "$ORGANIC_LIB" | cut -c1-16)
      K="$L ${A8_PAIRS:-40}"
      if [ $t = new ] || [ "$(cat "$D/a8_ref.key" 2>/dev/null)" != "$K" ]; then
        rm -f "$D/a8_$t".*
        $PY organic/parity_245.py run --arm a8 --tag $t --pairs "${A8_PAIRS:-40}" --go-threads "$N" --out "$D"
        echo "$K" > "$D/a8_$t.key"
      fi
      K="$L ${MH3_PAIRS:-120} 29805 x10"
      if [ $t = new ] || [ "$(cat "$D/mh3_ref.key" 2>/dev/null)" != "$K" ]; then   # three processes: one alone kept 2.8 cores busy
        rm -rf "$D/mh3-$t" "$D/mh3_$t".*
        pids=() rc=0
        for ((i = 0; i < 3; i++)); do
          mh3 --net $J2 --pairs "${MH3_PAIRS:-120}" --chunk 10 --stripe $i/3 --hours 2 --seed 29805 --out "$D/mh3-$t" \
            --extra "{$DEALER, \"panic_stop_frac\": -1}" 2> "$D/mh3_$t.$i.err" & pids+=($!)
        done
        for p in "${pids[@]}"; do wait "$p" || rc=1; done
        [ $rc = 0 ] || { tail -n 5 "$D/mh3_$t".*.err >&2; exit 1; }
        echo "$K" > "$D/mh3_$t.key"
      fi
    done
    $PY organic/same_298.py "$D" "$PAIRS" ;;
  crashes)  # 248's own settings and network; the crashes were inside imagined games, so only playing the pairs again shows them
    export P=3
    for t in old new; do
      [ $t = old ] && export ORGANIC_LIB=$OLD || export ORGANIC_LIB=$NEW
      rm -rf "$B/crashes-$t"
      mh3 --net $M2 --pairs 600 --seed 24801 --pick 171,540,542 --hours 0.5 --extra "{$DEALER, \"panic_stop_frac\": -1}" --out "$B/crashes-$t" \
        2> >(tee "$B/crashes-$t.err" >&2)
    done
    $PY organic/same_298.py --crashes "$B/crashes-old" "$B/crashes-new" ;;
  smoke)
    export ORGANIC_LIB=$NEW ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1 P=$N
    rm -rf "$B/smoke"
    mh3 --net $J2 --pairs 40 --chunk 8 --hours 0.5 --seed 29809 --extra "{$DEALER, \"stall_skip\": true}" --out "$B/smoke" ;;
  matchA|matchB)
    export ORGANIC_LIB=$NEW ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1 P=$N
    if [ "$1" = matchA ]; then O=$J2 S=29801; else O=$M2 S=29802; fi
    pids=() rc=0
    for ((i = 0; i < 3; i++)); do
      mh3 --net $J2 --opp-net $O --pairs 500 --seed $S --hours "${HOURS:-3.5}" --stripe $i/3 --extra "{$DEALER, \"stall_skip\": true}" --out "$OUT/$1" & pids+=($!)
    done
    for p in "${pids[@]}"; do wait "$p" || rc=1; done
    [ $rc = 0 ] || exit 1
    $PY organic/search_248.py read --out "$OUT/$1" ;;
esac
