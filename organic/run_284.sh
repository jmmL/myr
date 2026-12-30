#!/bin/bash
# Exp 284 (experiments/2026-12-21_284_dirac-scenario-bridge.md): gorge's rules scenarios replayed on dirac.
# Gorge code: organic/patches/284-scenbridge.patch (one commit on gorge organic-local c904c8d4b).
#   bash organic/run_284.sh apply   # job 284-apply (light): worktree wt-284 at organic-local + the patch, .cards link,
#                                   # push private gorge/claude/284-scenbridge. organic-local itself is left alone.
#   bash organic/run_284.sh run     # job 284-run (4 cores, ~5 min): go tests (suite, compliance baseline, gorge gate),
#                                   # then MH3 / FDN / whole-corpus reports and the dirac coverage they reach
#   bash organic/run_284.sh adopt   # optional (light): git am the patch onto gorge-organic organic-local when its
#                                   # paths are clean, push private gorge/organic-local. Changes dirac's table key:
#                                   # every later job rebuilds tables (make dirac-tables, ~1 min).
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-284; OUT=$ROOT/organic/runs/284-dirac-scenario-bridge
PATCH=$ROOT/organic/patches/284-scenbridge.patch
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
mkdir -p "$OUT"
G=gorge-organic
PATHS="engine/rules dirac/oracle dirac/kgen dirac/support dirac/docs dirac/README.md dirac/scenario_standin.go"

case "${1:?apply|run|adopt}" in
  apply)
    if [ ! -d "$WT" ]; then
      git -C $G worktree add --detach "$WT" "$(git -C $G rev-parse organic-local)"
    fi
    if ! git -C "$WT" log --oneline -3 | grep -q "exp 284"; then
      git -C "$WT" -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q -3 "$PATCH"
      git -C "$WT" branch -f claude/284-scenbridge HEAD
      for i in 1 2 3 4; do git -C "$WT" push private HEAD:refs/heads/gorge/claude/284-scenbridge && break || sleep $((i*10)); done
    fi
    [ -e "$WT/.cards" ] || ln -s "$ROOT/gorge-up/.cards" "$WT/.cards"
    git -C "$WT" log --oneline -2
    ;;
  run)
    cd "$WT"
    git log --oneline -1
    export GOWORK=off GOMAXPROCS=$N GOTOOLCHAIN=auto
    GC=$OUT/gorge-compliance
    PIN=$(cat dirac/oracle/testdata/scenbridge/COMPLIANCE_PIN)
    if [ ! -d "$GC/.git" ]; then
      git clone -q https://github.com/adams-shaun/gorge-compliance "$GC"
    fi
    git -C "$GC" fetch -q origin || true
    git -C "$GC" checkout -q --detach "$PIN"
    # the patch adds a dirac source file, so dirac's table key changes: rebuild tables first (~1 min)
    nice -n 5 make dirac-tables > "$OUT/tables.log" 2>&1 || { tail -20 "$OUT/tables.log"; exit 1; }
    nice -n 5 go vet ./engine/rules ./dirac/oracle/scensuite ./dirac/oracle/cmd/scenbridge
    nice -n 5 go test -count=1 -run '^TestGorgeGateCardsNotLowered$' ./dirac/kgen
    GORGE_COMPLIANCE=$GC nice -n 5 go test -count=1 -run 'TestScenarioBridge|TestCompareRatchet' -v ./dirac/oracle/scensuite 2>&1 \
      | grep -v '^=== ' | tee "$OUT/tests.log" | tail -40
    nice -n 5 go build -o "$OUT/scenbridge" ./dirac/oracle/cmd/scenbridge
    for S in "" MH3 FDN; do
      name=${S:-all}; name=$(echo "$name" | tr 'A-Z' 'a-z')
      rc=0; nice -n 5 "$OUT/scenbridge" -suite -compliance "$GC" ${S:+-set $S} -workers $N -out "$OUT/$name.tsv" \
        -json "$OUT/$name.jsonl" 2> "$OUT/$name.log" || rc=$?
      echo "$name (exit $rc; 1 = some scenario diverges, a result): $(tail -1 "$OUT/$name.log")"
    done
    # coverage: the main package must be in -coverpkg, or no counters are written
    nice -n 5 go build -cover -coverpkg=./dirac,./dirac/kop,./dirac/oracle/cmd/scenbridge -o "$OUT/scenbridge-cover" ./dirac/oracle/cmd/scenbridge
    rm -rf "$OUT/cov"; mkdir -p "$OUT/cov"
    GOCOVERDIR=$OUT/cov nice -n 5 "$OUT/scenbridge-cover" -suite -compliance "$GC" -workers $N -out /dev/null 2>/dev/null || true
    go tool covdata percent -i "$OUT/cov" | tee "$OUT/cov_percent.txt"
    go tool covdata func -i "$OUT/cov" > "$OUT/cov_func.txt"
    python3 "$ROOT/organic/scenbridge_cov_284.py" "$ROOT/organic/scenbridge_never_run_284.txt" "$OUT/cov_func.txt" "$OUT/never_run_now_run.tsv"
    ;;
  adopt)
    if git -C $G log --oneline -30 | grep -q "exp 284"; then
      echo "284 commit already on $(git -C $G rev-parse --abbrev-ref HEAD)"; exit 0
    fi
    if [ "$(git -C $G rev-parse --abbrev-ref HEAD)" != organic-local ] || [ -n "$(git -C $G status --porcelain -- $PATHS)" ]; then
      echo "gorge-organic is off organic-local or has uncommitted edits under the 284 paths: not adopted" >&2; exit 1
    fi
    git -C $G -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q -3 "$PATCH" || { git -C $G am --abort; echo "git am failed: organic-local left as it was" >&2; exit 1; }
    for i in 1 2 3 4; do git -C $G push private organic-local:refs/heads/gorge/organic-local && break || sleep $((i*10)); done
    ;;
esac
