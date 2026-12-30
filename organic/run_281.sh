#!/bin/bash
# Exp 281 (experiments/2026-12-21_281_mh3-option-coverage.md), phase 2-3: offer counters + forced starts.
# Gorge code: organic/patches/281-offers.patch (one commit on gorge-organic organic-local bdefc1297a).
#   bash organic/run_281.sh apply   # job 281-apply (local-light): git am the patch onto gorge-organic organic-local
#                                   # when the paths it touches are clean there (else only onto worktree wt-281),
#                                   # push private gorge/organic-local (or gorge/claude/281-offers), worktree wt-281
#   bash organic/run_281.sh ev      # job 281-ev (Mac, 4 cores, ~20-40 min): tables, kfuzz, std-mh3 + fx-mh3 evidence
#                                   # with -offers, 386 forced starts x 20 pairs x both surfaces, never-offered summary
#   bash organic/run_281.sh read    # summary only (from files already written)
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-281; OUT=$ROOT/organic/runs/281-mh3-option-coverage
PATCH=$ROOT/organic/patches/281-offers.patch
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
mkdir -p "$OUT"
G=gorge-organic
summary() {
  python3 "$WT/scripts/dirac-offers-summary.py" "$OUT/ev" "$OUT/sco/autopay" "$OUT/sco/full" \
    --focus-dir "$OUT/sc" --out "$OUT/offers_summary.tsv" > "$OUT/offers_summary.txt"
  head -1 "$OUT/offers_summary.txt"
  grep -c '^never-offered' "$OUT/offers_summary.txt" || true
}

case "${1:?apply|ev|read}" in
  apply)
    paths="dirac/oracle testkit/cardcov scripts/dirac-evidence.sh scripts/dirac-offers-summary.py"
    if git -C $G log --oneline -20 | grep -q "exp 281"; then
      echo "281 commit already on $(git -C $G rev-parse --abbrev-ref HEAD)"
    elif [ "$(git -C $G rev-parse --abbrev-ref HEAD)" = organic-local ] && [ -z "$(git -C $G status --porcelain -- $paths)" ]; then
      git -C $G -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q "$PATCH" || { git -C $G am --abort; echo "git am failed: organic-local left as it was" >&2; exit 1; }
      for i in 1 2 3 4; do git -C $G push private organic-local:refs/heads/gorge/organic-local && break || sleep $((i*10)); done
    else
      echo "gorge-organic has uncommitted edits under the 281 paths (or is off organic-local): the patch goes on wt-281 only"
    fi
    if [ ! -d "$WT" ]; then
      git -C $G worktree add --detach "$WT" "$(git -C $G rev-parse organic-local)"
    fi
    if ! git -C "$WT" log --oneline -3 | grep -q "exp 281"; then
      git -C "$WT" -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q "$PATCH"
      git -C "$WT" branch -f claude/281-offers HEAD
      for i in 1 2 3 4; do git -C "$WT" push private HEAD:refs/heads/gorge/claude/281-offers && break || sleep $((i*10)); done
    fi
    [ -e "$WT/.cards" ] || ln -s "$ROOT/gorge-up/.cards" "$WT/.cards"
    git -C "$WT" log --oneline -2
    ;;
  ev)
    cd "$WT"
    git log --oneline -1
    export GOWORK=off GOMAXPROCS=$N
    nice -n 5 make dirac-tables > "$OUT/tables.log" 2>&1 || { tail -20 "$OUT/tables.log"; exit 1; }
    nice -n 5 go test -count=1 -run 'TestOfferInventoryPinsMH3Shapes|TestOfferKeyWords' ./testkit/cardcov
    nice -n 5 go test -count=1 -run 'TestOfferCountersInGame|TestCoverageBranchKeysInGame' ./dirac/oracle
    K=$OUT/kfuzz
    nice -n 5 go build -trimpath -o "$K" ./dirac/oracle/cmd/kfuzz
    # 1. the evidence corpus with offer counters (exit 1 = some game diverged: a result, not a failure)
    rc=0; KFUZZ=$K POOLS='std-mh3 fx-mh3' WORKERS=$N nice -n 5 bash scripts/dirac-evidence.sh "$OUT/ev" || rc=$?
    echo "evidence-exit $rc"; [ "$rc" -le 1 ]
    # 2. forced starts: one per supported std-mh3 card (+ a no-wanted-key twin), both surfaces
    rm -rf "$OUT/sc"; "$K" -synth std-mh3 -scenario "$OUT/sc" -gen-offer-scenarios | tail -3
    for sf in autopay full; do
      rc=0; nice -n 5 "$K" -synth std-mh3 -scenario "$OUT/sc" -pairs 20 -seed 281 -surface $sf -workers $N -absolute \
        -keep-going -shrink 0 -coverage "$OUT/sco/$sf" -offers "$OUT/sco/$sf" -out "$OUT/sco/$sf" > "$OUT/sco_$sf.log" 2>&1 || rc=$?
      echo "scenarios $sf exit $rc: starts with a divergent game: $(grep -cE ' clean, [1-9][0-9]* divergent' "$OUT/sco_$sf.log" || true)"
    done
    summary
    ;;
  read) summary ;;
esac
