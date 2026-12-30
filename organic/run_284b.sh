#!/bin/bash
# Exp 284b (experiments/2026-12-21_284b_dirac-fdn-divergence-fixes.md): the 4 FDN divergences of the 284 scenario
# bridge, fixed. Gorge code: organic/patches/284-scenbridge.patch then organic/patches/284b-fdn-fixes.patch (two
# commits on gorge organic-local c904c8d4b).
#   bash organic/run_284b.sh apply   # job 284b-apply (light): worktree wt-284b at organic-local + both patches,
#                                    # .cards link, push private gorge/claude/284b-fdn-fixes. organic-local untouched.
#   bash organic/run_284b.sh run     # job 284b-run (4 cores, ~15 min): tables, vet, kop/kgen/canon/effects tests,
#                                    # suite + compliance baseline tests, all/MH3/FDN bridge reports
#   bash organic/run_284b.sh adopt   # optional (light, not queued): git am both patches onto gorge-organic
#                                    # organic-local when its paths are clean, push private gorge/organic-local.
#                                    # Supersedes `run_284.sh adopt`. Changes dirac's table key.
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-284b; OUT=$ROOT/organic/runs/284b-dirac-fdn-fixes
P1=$ROOT/organic/patches/284-scenbridge.patch
P2=$ROOT/organic/patches/284b-fdn-fixes.patch
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
mkdir -p "$OUT"
G=gorge-organic
PATHS="engine/rules engine/effects/prevent_damage.go dirac"
am() { git -C "$1" -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q -3 "$2"; }

case "${1:?apply|run|adopt}" in
  apply)
    if [ ! -d "$WT" ]; then
      git -C $G worktree add --detach "$WT" "$(git -C $G rev-parse organic-local)"
    fi
    git -C "$WT" log --oneline -5 | grep "exp 284)" >/dev/null || am "$WT" "$P1"
    if ! git -C "$WT" log --oneline -3 | grep "exp 284b" >/dev/null; then
      am "$WT" "$P2"
      git -C "$WT" branch -f claude/284b-fdn-fixes HEAD
      for i in 1 2 3 4; do git -C "$WT" push private HEAD:refs/heads/gorge/claude/284b-fdn-fixes && break || sleep $((i*10)); done
    fi
    [ -e "$WT/.cards" ] || ln -s "$ROOT/gorge-up/.cards" "$WT/.cards"
    git -C "$WT" log --oneline -3
    ;;
  run)
    cd "$WT"
    git log --oneline -1
    export GOWORK=off GOMAXPROCS=$N GOTOOLCHAIN=auto
    GC=$OUT/gorge-compliance
    [ -d "$GC/.git" ] || GC=$ROOT/organic/runs/284-dirac-scenario-bridge/gorge-compliance
    PIN=$(cat dirac/oracle/testdata/scenbridge/COMPLIANCE_PIN)
    if [ ! -d "$GC/.git" ]; then
      GC=$OUT/gorge-compliance
      git clone -q https://github.com/adams-shaun/gorge-compliance "$GC"
    fi
    git -C "$GC" fetch -q origin || true
    git -C "$GC" checkout -q --detach "$PIN"
    nice -n 5 make dirac-tables > "$OUT/tables.log" 2>&1 || { tail -20 "$OUT/tables.log"; exit 1; }
    nice -n 5 go vet ./engine/effects ./dirac/oracle ./dirac/canon ./dirac/kop ./dirac/oracle/scensuite
    nice -n 5 go test -count=1 ./dirac/kop ./dirac/canon 2>&1 | tee "$OUT/unit.log" | tail -5
    nice -n 5 go test -count=1 -run 'Prevent|Radiance|SpecContextLayerBindCensus' ./engine/effects 2>&1 | tee -a "$OUT/unit.log" | tail -3
    nice -n 5 go test -count=1 -run '^TestGorgeGateCardsNotLowered$' ./dirac/kgen
    GORGE_COMPLIANCE=$GC nice -n 5 go test -count=1 -run 'TestScenarioBridge|TestCompareRatchet' -v ./dirac/oracle/scensuite 2>&1 \
      | grep -v '^=== ' | tee "$OUT/tests.log" | tail -20
    nice -n 5 go build -o "$OUT/scenbridge" ./dirac/oracle/cmd/scenbridge
    for S in "" MH3 FDN; do
      name=${S:-all}; name=$(echo "$name" | tr 'A-Z' 'a-z')
      rc=0; nice -n 5 "$OUT/scenbridge" -suite -compliance "$GC" ${S:+-set $S} -workers $N -out "$OUT/$name.tsv" \
        -json "$OUT/$name.jsonl" 2> "$OUT/$name.log" || rc=$?
      echo "$name (exit $rc; 1 = some scenario diverges, a result): $(tail -1 "$OUT/$name.log")"
    done
    ;;
  adopt)
    if git -C $G log --oneline -30 | grep "exp 284b" >/dev/null; then
      echo "284b commit already on $(git -C $G rev-parse --abbrev-ref HEAD)"; exit 0
    fi
    if [ "$(git -C $G rev-parse --abbrev-ref HEAD)" != organic-local ] || [ -n "$(git -C $G status --porcelain -- $PATHS)" ]; then
      echo "gorge-organic is off organic-local or has uncommitted edits under the 284/284b paths: not adopted" >&2; exit 1
    fi
    if ! git -C $G log --oneline -30 | grep "exp 284)" >/dev/null; then
      am $G "$P1" || { git -C $G am --abort; echo "git am 284 failed: organic-local left as it was" >&2; exit 1; }
    fi
    am $G "$P2" || { git -C $G am --abort; echo "git am 284b failed (284 may now be applied): read git log" >&2; exit 1; }
    for i in 1 2 3 4; do git -C $G push private organic-local:refs/heads/gorge/organic-local && break || sleep $((i*10)); done
    ;;
esac
