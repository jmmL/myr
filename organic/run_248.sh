#!/bin/bash
# Exp 248 (experiments/2026-12-20_248_mh3-search-readiness.md): make search work on MH3.
# Library liborganic-248.dylib from gorge claude/248 = claude/245-unify 893ee496b0 + organic/patches/268-fork-canon-quiet.patch
# + organic/patches/248-belief-sets.patch (belief248.go: per-set closed lists, Config opp_belief_pools; off unless set).
#   bash organic/run_248.sh build    # job 248-build (Mac, 4 cores, ~20 min): worktree wt-248, Go tests, the library,
#                                    # and a replay of 234's recovered MH3 panics on it (panics.json)
#   bash organic/run_248.sh smoke    # job 248-smoke (Mac, ~10 min): 8 searched-vs-raw MH3 pairs, plumbing + ms/move
#   bash organic/run_248.sh match    # job 248-match (Mac, whole machine, <= 3 h): 600 held-out MH3 pairs dealt,
#                                    # of which about 1 in 6 is refused (search_248.py), so about 500 played
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-248; OUT=organic/runs/248-mh3-search-readiness
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
export ORGANIC_LIB=${ORGANIC_LIB:-$ROOT/organic/liborganic-248.dylib} ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1
# 21 Dec: run on the MH3 model we have (234's M2) before 239; repeat on 239's J2 with NET=... TAG=j2 if J2 is kept
NET=${NET:-organic/runs/234-mh3-adaptation/M2/final.orgw}; TAG=${TAG:-m2}
# Dealer repairs on (exps 134, 193; in 270's place): without them a drawn deck list that overflows the hidden cards
# always loses its highest-numbered cards, which on this pool are the MH3 ones
DEALER='{"unbiased_deal": true, "seen_worlds": true}'
mkdir -p "$OUT"
m248() { CORES=$N $PY organic/search_248.py "$@" --net "$NET" --extra "$DEALER" --parallel "$N" --go-threads 1; }

case "${1:?build|smoke|match|read}" in
  build)
    export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
    BASE=893ee496b0
    git -C gorge-dz cat-file -e $BASE^{commit} 2>/dev/null || git -C gorge-dz fetch -q private gorge/claude/245-unify
    if [ ! -d "$WT" ]; then git -C gorge-dz worktree add -b claude/248 "$WT" $BASE; fi
    if ! git -C "$WT" log --oneline -6 | grep -q "exp 248"; then
      git -C "$WT" -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q \
        "$ROOT/organic/patches/268-fork-canon-quiet.patch" "$ROOT/organic/patches/248-belief-sets.patch"
    fi
    [ -e "$WT/.cards" ] || ln -s ../gorge-up/.cards "$WT/.cards"
    cd "$WT"; git log --oneline -6
    go vet ./organic/
    make dirac-tables
    go test -count=1 -timeout 30m -v -run 'TestBelief.*248|TestPanicStop|TestSearchSlotRecoversEnginePanic' ./organic/ \
      > "$ROOT/$OUT/build_tests.log" 2>&1 || { tail -60 "$ROOT/$OUT/build_tests.log"; exit 1; }
    grep -E "^(--- |ok|FAIL)|per-set" "$ROOT/$OUT/build_tests.log"
    # 234's recovered MH3 panics replayed on this engine: still panics, diverges (the engine now offers another menu:
    # a fix changed the line) or plays through
    RP=$ROOT/organic/runs/234-mh3-adaptation/panic_replays_20dec.jsonl
    if [ -f "$RP" ]; then
      n=$(grep -c PANIC_REPLAY "$RP" || true); res="{"
      for ((k = 1; k <= n; k++)); do
        o=$(RP_FILE=$RP RP_LINE=$k RP_MULL=2 RP_ROOT=$ROOT go test -count=1 -run '^TestPanicReplay$' -v ./organic/ 2>&1 || true)
        if grep -qE "panic after|^panic:" <<<"$o"; then v=panics; elif grep -q "desync" <<<"$o"; then v=diverges
        elif grep -q "without a panic" <<<"$o"; then v=plays; else v=error; fi
        res="$res\"$k\": \"$v\", "
      done
      echo "${res%, }}" | tee "$ROOT/$OUT/panics.json"
    else
      echo "no $RP: panic replay skipped" | tee "$ROOT/$OUT/panics.json"
    fi
    go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ORGANIC_LIB.tmp" ./organic/cmd/liborganic
    for k in opp_belief_pools fork_finish_look_rule panic_stop_frac playout_batch look_cache_mb playout_look_tau; do
      LC_ALL=C grep -aq $k "$ORGANIC_LIB.tmp" || { echo "library lacks $k" >&2; exit 1; }
    done
    mv "$ORGANIC_LIB.tmp" "$ORGANIC_LIB"; rm -f "$ROOT"/organic/liborganic-248*.h
    echo "{\"lib\": \"organic/liborganic-248.dylib\", \"gorge\": \"$(git rev-parse --short=10 HEAD)\", \"base\": \"$BASE\"}" | tee "$ROOT/$OUT/build.json"
    for i in 1 2 3 4; do git push -q private claude/248:refs/heads/gorge/claude/248 && break || sleep $((i * 10)); done ;;
  smoke)
    [ -f "$NET" ] || { echo "missing $NET" >&2; exit 1; }
    for k in unbiased_deal seen_worlds; do LC_ALL=C grep -aq $k "$ORGANIC_LIB" || { echo "library lacks $k" >&2; exit 1; }; done
    D=$OUT/${SMOKE:-smoke}; rm -rf "$D"   # SMOKE=smoke-b PAIRS=40: a second smoke, e.g. on another ORGANIC_LIB
    m248 match --out "$D" --pairs ${PAIRS:-8} --chunk 8 --hours 0.4 --seed 24809 ;;
  match)
    P=${PROCS:-1} pids=() rc=0   # PROCS=3: three processes share the chunks (one alone keeps about 2.4 cores busy)
    for ((i = 0; i < P; i++)); do
      m248 match --out "$OUT/match-$TAG" --pairs ${PAIRS:-600} --hours ${HOURS:-2.8} --seed 24801 --stripe $i/$P & pids+=($!)
    done
    for p in "${pids[@]}"; do wait "$p" || rc=1; done
    [ $rc = 0 ] || exit 1
    m248 read --out "$OUT/match-$TAG"
    cp "$OUT/match-$TAG/result.json" "$OUT/result.json" ;;
  read)
    m248 read --out "$OUT/match-$TAG" ;;
esac
