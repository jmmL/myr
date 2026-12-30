#!/bin/bash
# Exp 319 (experiments/2026-12-24_319_quick-check.md): the engine for its match on the Mac. The match itself is organic/run_sets.sh.
#   bash organic/run_319.sh build   # organic/liborganic-319.dylib = the next engine (297-engine + next-engine 0014-0021, tree d2f3b86375f3)
#                                   # + 319-stop-step (search settings only, off by default). Own worktree; no other build is touched
# Only ever started by the queue, after next-engine-check has passed.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-319; NEW=$ROOT/organic/liborganic-319.dylib; OUT=$ROOT/organic/runs/319-quick-check
BASE_REV=ded9a0cb8c; TREE=2e6ad5fef03da256cd8c6a046f8c772b02d4cb25   # the tree the Linux tests and the Linux library are from
N=${CORES:-5}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
[ "${1:?build}" = build ] || exit 2
mkdir -p "$OUT"
[ -d "$WT" ] || git -C gorge-dz worktree add --detach "$WT" $BASE_REV
[ -e "$WT/.cards" ] || ln -s ../gorge-up/.cards "$WT/.cards"
cd "$WT"
if [ "$(git write-tree)" != $TREE ]; then
  git checkout -q --detach $BASE_REV
  P=$ROOT/organic/patches
  git apply --index "$P"/297-engine/0*.patch "$P"/next-engine/00*.patch "$P"/319-stop-step/0*.patch
fi
[ "$(git write-tree)" = $TREE ] || { echo "$WT is not the tested tree" >&2; exit 1; }
export CGO_ENABLED=1 GOWORK=off GOFLAGS= GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
nice -n 5 make dirac-tables > "$OUT/tables.log" 2>&1 || { tail -20 "$OUT/tables.log"; exit 1; }
git diff --quiet -- dirac/cardset/pools || { echo "card ids moved: networks would misread cards" >&2; exit 1; }
go vet ./organic/ ./organic/cmd/liborganic
L=$OUT/build_tests.log; T='TestStopStep319 TestDropRule310 TestPlayoutEarlyStop TestWorldsHidden248'
BELIEF_POOL=$ROOT/organic/runs/248-mh3-search-readiness/smoke-b/belief/mh3/pool.tsv MH3_POOL=$ROOT/draft-zero/data/gorge-mh3/pool.tsv \
  nice -n 5 go test -count=1 -timeout 60m -v -run "^($(echo $T | tr ' ' '|')|TestSeenCardsStayInWorlds)\$" ./organic/ > "$L" 2>&1 || { grep -v PANIC_REPLAY "$L" | tail -40 | cut -c1-300; exit 1; }
grep -E "^--- " "$L"   # TestSeenCardsStayInWorlds skips without the sample decks; it passed on the Linux build
for t in $T; do grep -q -e "^--- PASS: $t " "$L" || { echo "$t did not pass" >&2; exit 1; }; done
go build -trimpath -buildvcs=false -buildmode=c-shared -o "$NEW.tmp" ./organic/cmd/liborganic
for k in playout_stop_steps playout_stop_early_z playout_drop_from playout_drop_z look_ext stall_skip opp_belief_pools opp_seen_worlds PoSeatNanos; do
  LC_ALL=C grep -aq $k "$NEW.tmp" || { echo "library lacks $k" >&2; exit 1; }
done
mv "$NEW.tmp" "$NEW"; rm -f "$ROOT"/organic/liborganic-319*.h
echo "{\"lib\": \"organic/liborganic-319.dylib\", \"tree\": \"$TREE\", \"sha256\": \"$(shasum -a 256 "$NEW" | cut -d' ' -f1)\"}" | tee "$OUT/build.json"
