#!/bin/bash
# Exp 209: build organic/liborganic-209.dylib from gorge-organic branch claude/209-anatomy = 202's look-ahead build
# (claude/202-look 928bf2db74) + organic/patches/209-anatomy.patch (look209.go: look_rule / playout_look_rule,
# look_greedy, look_log + look_fork_p). The branch was committed and pushed to the private remote from the cloud
# (gorge/claude/209-anatomy c8d89a1626); this fetches it, or re-applies the patch if the fetch fails. Go tests first:
# the coupling's marginals, rule parsing, and with a7: an always-look rule and the log with forks leave 202's games
# unchanged, a never-look rule plays a7 raw; plus 202's look tests and the hidden-swap suite. Only run by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
PATCH=$ROOT/organic/patches/209-anatomy.patch
BASE=928bf2db74
WANT=c8d89a1626
WT=$ROOT/wt-209
OUT=$ROOT/organic/runs/209-lookahead-anatomy
mkdir -p "$OUT"
if [ ! -d "$WT" ]; then
  if git -C gorge-dz fetch private gorge/claude/209-anatomy && git -C gorge-dz cat-file -e "$WANT^{commit}"; then
    git -C gorge-dz worktree add -B claude/209-anatomy "$WT" $WANT
  else
    git -C gorge-dz worktree add -B claude/209-anatomy "$WT" $BASE
  fi
fi
cd "$WT"
if ! git log --oneline -1 | grep -q "exp 209"; then
  git apply --index "$PATCH"
  git commit -q -m "organic: exp 209 look-ahead anatomy (organic/patches/209-anatomy.patch re-applied)

"
fi
[ -e .cards ] || ln -s ../gorge-up/.cards .cards
git log --oneline -3
export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=${CORES:-2}
go vet ./organic/
go test -run 'TestCoupledPolicyMove|TestLookRuleParse|TestLookRuleAndLog|TestLook|TestHiddenSwapsLeaveObservationUnchanged' \
  -count=1 -timeout 50m -v ./organic/ 2>&1 | tee "$OUT/build_tests.log" | grep -E '^(---|ok|FAIL|PASS)|look209_test' || true
grep -q '^ok' "$OUT/build_tests.log" || { echo "Go tests failed (see $OUT/build_tests.log)" >&2; exit 1; }
grep -q -- '--- SKIP: TestLookRuleAndLog' "$OUT/build_tests.log" && { echo "TestLookRuleAndLog skipped: a7 or the pool is missing" >&2; exit 1; }
go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ROOT/organic/liborganic-209.dylib.tmp" ./organic/cmd/liborganic
grep -q look_fork_p "$ROOT/organic/liborganic-209.dylib.tmp" || { echo "built library lacks look_fork_p" >&2; exit 1; }
mv "$ROOT/organic/liborganic-209.dylib.tmp" "$ROOT/organic/liborganic-209.dylib"
rm -f "$ROOT/organic/liborganic-209.dylib.h" "$ROOT/organic/liborganic-209.dylib.tmp.h"
echo "{\"lib\": \"organic/liborganic-209.dylib\", \"gorge\": \"$(git rev-parse --short=10 HEAD)\", \"base\": \"$BASE\"}" \
  | tee "$OUT/build.json"
for i in 1 2 3 4; do git push private claude/209-anatomy:refs/heads/gorge/claude/209-anatomy && break || sleep $((i*10)); done
