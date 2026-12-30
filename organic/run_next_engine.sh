#!/bin/bash
# Last check of the engine after 297's (organic/patches/next-engine on top of patches/297-engine; experiments/handoff/2026-12-23/297-APPLY.md, item 9):
# gorge's rules scenarios and the compliance scenarios, replayed on dirac and gorge in lockstep. Builds no library.
#   bash organic/run_next_engine.sh check   # exit 0: no worse than the committed baselines. Until then the engine must not be used
# Downloads the public scenario repo at the pinned commit if it isn't there. Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-next-engine; OUT=$ROOT/organic/runs/next-engine-check
BASE_REV=ded9a0cb8c; TREE=d2f3b86375f3b600b3c4e58163657d01d0fa0299   # the tree whose oracle suite ran in the cloud, plus 0021 (a test and its recorded game only)
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
[ "${1:?check}" = check ] || exit 2
mkdir -p "$OUT"
[ -d "$WT" ] || git -C gorge-dz worktree add --detach "$WT" $BASE_REV
[ -e "$WT/.cards" ] || ln -s ../gorge-up/.cards "$WT/.cards"
cd "$WT"
if [ "$(git write-tree)" != $TREE ]; then
  git checkout -q --detach $BASE_REV
  git apply --index "$ROOT"/organic/patches/297-engine/0*.patch "$ROOT"/organic/patches/next-engine/00*.patch
fi
[ "$(git write-tree)" = $TREE ] || { echo "$WT is not the tested tree" >&2; exit 1; }
PIN=$(cat dirac/oracle/testdata/scenbridge/COMPLIANCE_PIN); GC=$OUT/gorge-compliance
if [ "$(git -C "$GC" rev-parse -q --verify HEAD 2>/dev/null || true)" != "$PIN" ]; then
  free=$(df -g "$ROOT" | awk 'END {print $4}')   # the queue holds its jobs below 20 GB
  [ "$free" -ge 28 ] || { echo "only $free GB free: not downloading. Reset this job when there are 28" >&2; exit 4; }
  mkdir -p "$GC"; git -C "$GC" init -q
  git -C "$GC" fetch -q --depth 1 https://github.com/adams-shaun/gorge-compliance "$PIN"
  git -C "$GC" checkout -q --detach "$PIN"
fi
export GOWORK=off GOFLAGS= GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
nice -n 5 make dirac-tables > "$OUT/tables.log" 2>&1 || { tail -20 "$OUT/tables.log"; exit 1; }
git diff --quiet -- dirac/cardset/pools || { echo "card ids moved: networks would misread cards" >&2; exit 1; }
rc=0; GORGE_COMPLIANCE=$GC nice -n 5 go test -count=1 -timeout 60m -run 'TestScenarioBridge|TestCompareRatchet' -v ./dirac/oracle/scensuite > "$OUT/tests.log" 2>&1 || rc=$?
grep -E '^ *--- |^(ok|FAIL)' "$OUT/tests.log" | tail -30
[ $rc = 0 ] || { grep -v '^=== ' "$OUT/tests.log" | tail -40 | cut -c1-300; exit 1; }
! grep -q '^ *--- SKIP' "$OUT/tests.log" || { echo "a scenario set was skipped: no result" >&2; exit 1; }
echo "PASS: no worse than the committed baselines"
