#!/bin/bash
# Exp 337 (experiments/2026-12-25_337_joined-engine.md): the joined engine on the Mac. Only ever started by the queue.
#   run_337.sh build   organic/liborganic-337.dylib from gorge-src (87b4185a62, 297's bundle + 299 + 249) + patches 328-harness,
#                      neon-fixes, joined-engine; the tree must be the reviewed one
#   run_337.sh check   the library plays the games of liborganic-305 (switches off; that engine refuses no pair and has the same
#                      play code), and the trainer's rows are the same with 1 and 16 rounds a call, switches off and on
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; OUT=organic/runs/337-joined-engine; LIB=$ROOT/organic/liborganic-337.dylib
TREE=ba96f435efb245d2bce8c047b395496e8ce813ec
N=${CORES:-4}; N=${N%.*}; PY=${PY:-draft-zero/.venv/bin/python}
mkdir -p "$OUT"
case "${1:-}" in
build)
  export CGO_ENABLED=1 GOFLAGS= GOWORK=off GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
  cd gorge-src
  git apply --index "$ROOT"/organic/patches/{328-harness,neon-fixes,joined-engine}/0*.patch
  [ "$(git write-tree)" = $TREE ] || { echo "not the reviewed tree" >&2; exit 1; }
  go vet ./organic ./organic/cmd/liborganic
  go build -trimpath -buildvcs=false -buildmode=c-shared -o "$LIB" ./organic/cmd/liborganic
  rm -f "$ROOT/organic/liborganic-337.h"
  for k in org_step_rounds keep_hand all_options look_deal_same look_ext cache_key128 playout_drop_z gonetCMode; do
    LC_ALL=C grep -aq $k "$LIB" || { echo "library lacks $k" >&2; exit 1; }
  done
  echo "{\"lib\": \"organic/liborganic-337.dylib\", \"tree\": \"$TREE\", \"sha256\": \"$(shasum -a 256 "$LIB" | cut -d' ' -f1)\"}" | tee "$ROOT/$OUT/build.json" ;;
check)
  export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 GOMAXPROCS=$N VECLIB_MAXIMUM_THREADS=1
  NET=${NET:-organic/runs/301-mh3-joint-more/K2/final.orgw}; NET2=${NET2:-organic/runs/239-mh3-joint/J2/final.orgw}
  ON='{"all_options": true, "opp_all_options": true, "keep_hand": [true, true]}'
  OLD=${OLD:-$ROOT/organic/liborganic-305.dylib}; NEW=${NEW:-$LIB}; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
  for s in gorge-mh3 gorge; do
    P=draft-zero/data/$s/pool.tsv
    for l in old new; do   # the exact loops: no result depends on the vector library
      [ $l = old ] && L=$OLD || L=$NEW
      ORGANIC_LIB=$L ORGANIC_GONET=cloop $PY organic/games_337.py play $NET $P "$T/$s-$l.jsonl" --games "${GAMES:-1000}"
    done
    $PY organic/games_337.py same "$T/$s-old.jsonl" "$T/$s-new.jsonl" --refused-ok
    for x in '{}' "$ON"; do
      EXTRA=$x NET=$NET NET2=$NET2 POOL=$P ORGANIC_LIB=$NEW ORGANIC_GONET=${GONET:-vecblas} ORGANIC_LEANROW=1 $PY organic/test_rounds_331.py
    done
    ORGANIC_LIB=$NEW ORGANIC_GONET=${GONET:-vecblas} ORGANIC_LEANROW=1 $PY organic/games_337.py play $NET $P "$T/$s-on.jsonl" --games 4000 --extra "$ON"
  done 2>&1 | tee "$OUT/check.log"
  echo "PASS: same games with the switches off, same rows, no panic" | tee -a "$OUT/check.log" ;;
*) echo "usage: run_337.sh build|check" >&2; exit 2 ;;
esac
