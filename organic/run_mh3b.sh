#!/bin/bash
# MH3 rules tests, part B (shared/mh3-rules-tests/HANDOFF.md): the two dirac/gorge divergences from the
# 21 Dec 17,664-game MH3 coverage run. Gorge code: organic/patches/mh3b-divergences.patch (one commit on gorge-organic
# organic-local c904c8d4b): dirac re-caps an announced pay-X-life/energy ceiling after convoke/improvise picks
# (Drossclaw/Toxic Deluge), gorge stamps a delayed Attacks copy's attacker so a blinked attacker is a new object
# (Emissary of Soulfire/Tamiyo), plus two pinned lockstep replays in kfuzz.
#   bash organic/run_mh3b.sh apply   # job mh3b-apply (local-light): git am onto gorge-organic organic-local when the
#                                    # touched paths are clean there, push private gorge/organic-local; always worktree
#                                    # wt-mh3b + private gorge/claude/mh3b-divergences
#   bash organic/run_mh3b.sh check   # job mh3b-check (Mac, 4 cores, ~30 min): tables, the two replay tests + the
#                                    # rules/dirac packages, then std-mh3 + fx-mh3 lockstep (1,500 pairs x both
#                                    # surfaces x mulligans 0/1) with -absolute
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-mh3b; OUT=$ROOT/organic/runs/mh3b-divergences
PATCH=$ROOT/organic/patches/mh3b-divergences.patch
MARK="fix the Drossclaw and Emissary of Soulfire"
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
mkdir -p "$OUT"
G=gorge-organic

case "${1:?apply|check}" in
  apply)
    paths="dirac/lockstepconfig.go dirac/cast_xclamp.go engine/rules/trigger_delayed.go dirac/oracle/cmd/kfuzz"
    if git -C $G log --oneline -30 | grep "$MARK" >/dev/null; then
      echo "mh3b commit already on $(git -C $G rev-parse --abbrev-ref HEAD)"
    elif [ "$(git -C $G rev-parse --abbrev-ref HEAD)" = organic-local ] && [ -z "$(git -C $G status --porcelain -- $paths)" ]; then
      git -C $G -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q -3 "$PATCH" || { git -C $G am --abort; echo "git am failed: organic-local left as it was" >&2; exit 1; }
      for i in 1 2 3 4; do git -C $G push private organic-local:refs/heads/gorge/organic-local && break || sleep $((i*10)); done
    else
      echo "gorge-organic has uncommitted edits under the mh3b paths (or is off organic-local): the patch goes on wt-mh3b only"
    fi
    if [ ! -d "$WT" ]; then
      git -C $G worktree add --detach "$WT" "$(git -C $G rev-parse organic-local)"
    fi
    if ! git -C "$WT" log --oneline -30 | grep "$MARK" >/dev/null; then
      git -C "$WT" -c user.name=mtg-rl -c user.email=mtg-rl@localhost am -q -3 "$PATCH"
    fi
    git -C "$WT" branch -f claude/mh3b-divergences HEAD
    for i in 1 2 3 4; do git -C "$WT" push -f private HEAD:refs/heads/gorge/claude/mh3b-divergences && break || sleep $((i*10)); done
    [ -e "$WT/.cards" ] || ln -s "$ROOT/gorge-up/.cards" "$WT/.cards"
    git -C "$WT" log --oneline -2
    ;;
  check)
    cd "$WT"
    git log --oneline -1
    export GOWORK=off GOMAXPROCS=$N
    nice -n 5 make dirac-tables > "$OUT/tables.log" 2>&1 || { tail -20 "$OUT/tables.log"; exit 1; }
    nice -n 5 go test -count=1 -run 'TestFuzzImprovisePickKeepsTheLifeXCap|TestFuzzDelayedAttacksTriggerSkipsABlinkedAttacker|TestFuzzAutopayX|TestFuzzFullSpree|TestFuzzCleanupLegend|TestFuzzPlottedCast' ./dirac/oracle/cmd/kfuzz
    nice -n 5 go test -count=1 ./engine/rules ./dirac > "$OUT/gotest.log" 2>&1 || { tail -40 "$OUT/gotest.log"; exit 1; }
    tail -3 "$OUT/gotest.log"
    K=$OUT/kfuzz
    nice -n 5 go build -trimpath -o "$K" ./dirac/oracle/cmd/kfuzz
    # the coverage run's own slices (exit 1 = some game diverged: a result, listed in the summary)
    rc=0; KFUZZ=$K POOLS='std-mh3 fx-mh3' WORKERS=$N nice -n 5 bash scripts/dirac-evidence.sh "$OUT/ev" || rc=$?
    echo "evidence-exit $rc"; [ "$rc" -le 1 ]
    grep -h '^bad-game\|absolute:' "$OUT"/ev/*.out | cut -f1-6 > "$OUT/summary.txt" || true
    cat "$OUT/summary.txt"
    ;;
esac
