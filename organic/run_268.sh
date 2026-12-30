#!/bin/bash
# Exps 267/268/269 (experiments/2026-12-21_26{7,8,9}_*.md): one library, liborganic-268.dylib, from gorge claude/268
# (built from organic/patches/268-fork-canon-quiet.patch on claude/245-unify 25a112843d; pushed to private
# gorge/claude/268) = claude/245-unify + 268's coupled-fork screen (fork268.go, Config fork_log) + 267's
# canonical combat order (canon267.go, canon_combat) + 269's quiet play-outs and close-finalist second stage
# (quiet269.go, po_quiet / po_stage2) + 277's probe B history log (hist277.go, hist_log). Every switch is off by
# default (a8 plays as crowned).
#   bash organic/run_268.sh build      # job 268-build (Mac, 4 cores, ~25 min): worktree wt-268, Go tests, the library
#   bash organic/run_268.sh smoke      # job 268-smoke (Mac, ~10 min): 8 source games through the screen, no verdict
#   bash organic/run_268.sh validate   # job 268-validate (Mac, whole machine, ~2.5 h): the two calibration pairs
#                                      # (214, 191-confirm: logged results, no new match) -> $OUT/validate.json
#   bash organic/run_268.sh screen ARM JSON [extra fork_268.py args]   # any arm: a8 + JSON (model 0's keys) vs a8
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-268; OUT=organic/runs/268-coupled-fork-gate
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
export ORGANIC_LIB=${ORGANIC_LIB:-$ROOT/organic/liborganic-268.dylib}
mkdir -p "$OUT"
# N games at once, 2 Go threads each for their play-out workers: N/2 x 2 = N cores busy (rows answered in Go)
fork() { CORES=$N $PY organic/fork_268.py "$@" --parallel $(( N > 1 ? N : 2 )) --go-threads 2; }

case "${1:?build|smoke|validate|screen}" in
  build)
    # the worktree: 245's merged engine (25a112843d) + organic/patches/268-fork-canon-quiet.patch (four commits:
    # 268, 267, 269, 277 probe B), branch claude/268, pushed to private gorge/claude/268 once its tests pass
    export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
    BASE=25a112843d
    git -C gorge-dz cat-file -e $BASE^{commit} 2>/dev/null || git -C gorge-dz fetch -q private gorge/claude/245-unify
    if [ ! -d "$WT" ]; then git -C gorge-dz worktree add -b claude/268 "$WT" $BASE; fi
    if ! git -C "$WT" log --oneline -3 | grep -q "exp 277"; then
      git -C "$WT" -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q "$ROOT/organic/patches/268-fork-canon-quiet.patch"
    fi
    [ -e "$WT/.cards" ] || ln -s ../gorge-up/.cards "$WT/.cards"
    cd "$WT"; git log --oneline -4
    go vet ./organic/ ./dirac/
    make dirac-tables
    go test -count=1 -timeout 60m -v -run 'TestFork|TestCanon|TestQuietStage2|TestHist277|TestLookRuleAndLog|TestPlayoutBatch252|TestLookCache251' ./organic/ \
      > "$ROOT/$OUT/build_tests.log" 2>&1 || { tail -60 "$ROOT/$OUT/build_tests.log"; exit 1; }
    grep -E "^(--- |ok|FAIL)|sampled|declarations checked|quiet:|hist:" "$ROOT/$OUT/build_tests.log"
    go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ORGANIC_LIB.tmp" ./organic/cmd/liborganic
    for k in fork_finish_look_rule hist_log canon_combat po_stage2 po_quiet playout_batch look_cache_mb open_rule playout_look_tau; do
      LC_ALL=C grep -aq $k "$ORGANIC_LIB.tmp" || { echo "library lacks $k" >&2; exit 1; }
    done
    mv "$ORGANIC_LIB.tmp" "$ORGANIC_LIB"; rm -f "$ROOT"/organic/liborganic-268*.h
    echo "{\"lib\": \"organic/liborganic-268.dylib\", \"gorge\": \"$(git rev-parse --short=10 HEAD)\", \"base\": \"$BASE\"}" | tee "$ROOT/$OUT/build.json"
    for i in 1 2 3 4; do git push -q private claude/268:refs/heads/gorge/claude/268 && break || sleep $((i * 10)); done ;;
  smoke)
    rm -rf "$OUT/smoke"
    CORES=$N /usr/bin/time -l $PY organic/fork_268.py run --out "$OUT/smoke" --arm same --games 8 --chunk 8 --hours 0.5 --seed 26809 \
      --parallel $(( N > 1 ? N : 2 )) --go-threads 2 \
      2> "$OUT/smoke_time.txt" || { cat "$OUT/smoke_time.txt"; exit 1; }
    grep -E "maximum resident|real" "$OUT/smoke_time.txt" || true ;;
  validate)
    fork validate --out "$OUT/validate" --games ${GAMES:-3000} --hours ${ARM_HOURS:-1.15} --seed 26801
    cp "$OUT/validate/validate.json" "$OUT/validate.json" ;;
  screen)
    ARM=${2:?arm name}; CAND=${3:?candidate JSON}; shift 3
    fork run --out "$OUT/screens" --arm "$ARM" --cand "$CAND" --games ${GAMES:-3000} --hours ${HOURS:-1.5} "$@" ;;
esac
