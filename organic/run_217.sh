#!/bin/bash
# Exp 217: set census + input audit, and the FDN+BLB union pool for multi-set training. Only run by the queue.
#   bash organic/run_217.sh build    # worktree wt-217 = the crown's game build (63e3911a15) + organic/patches/217-union.patch
#                                    # (pool fdnblb: FDN's rows unchanged, BLB appended; setaudit; TestUnionPoolKeepsFDN),
#                                    # make dirac-tables, the test, bin/setaudit, organic/liborganic-217.dylib
#   bash organic/run_217.sh audit    # setaudit on fdn, fdnblb and the std-<set> evidence pools -> OUT/audit/
#   bash organic/run_217.sh census   # 17Lands downloads + playable-deck census -> OUT/census.{json,md}; BLB deck pool
#   bash organic/run_217.sh pad      # 219 arm A (and a7) padded to the union pool + Go exports -> OUT/{A,a7}-fdnblb/
#   bash organic/run_217.sh smoke    # A on fdn vs padded A on fdnblb: same observations, odds and games; BLB games end
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
OUT=$ROOT/organic/runs/217-set-census
BASE=63e3911a15
WT=$ROOT/wt-217
LIB=organic/liborganic-217.dylib
PY=${PY:-draft-zero/.venv/bin/python}
A=organic/runs/219-id-dropout/A/final.pt
A7=organic/runs/170-retrain-corrected/pick/final.pt
mkdir -p "$OUT"
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
case "${1:-}" in
build)
  if [ ! -d "$WT" ]; then git -C gorge-dz worktree add -b claude/217-union "$WT" $BASE; fi
  cd "$WT"
  if ! git log --oneline -1 | grep -q "exp 217"; then
    git apply --index "$ROOT/organic/patches/217-union.patch"
    git commit -q -m "organic: exp 217 FDN+BLB union pool (fdnblb: FDN's CardIDs unchanged, BLB appended), setaudit (per-card status and what the card export keeps), TestUnionPoolKeepsFDN

"
  fi
  if ! git diff --quiet -- organic/ || [ -n "$(git ls-files --others --exclude-standard organic/)" ]; then
    git add organic/env.go organic/compat217.go organic/union217_test.go organic/cmd/setaudit/main.go   # 217 fixes
    git commit -q -m "organic: exp 217 cards_compat (a union pool's shared rows take the smaller pool's exported card programs: an op's C operand is a table index that shifts as the pool grows); setaudit -names (a set read from the tail pools, MH3 in this build)

"
  fi
  [ -e .cards ] || ln -s ../gorge-up/.cards .cards
  export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N
  make dirac-tables
  if ! git diff --quiet -- dirac/cardset/pools/fdnblb/ids.tsv; then   # kgen appended BLB's CardIDs
    git add dirac/cardset/pools/fdnblb/ids.tsv
    git commit -q -m "organic: exp 217 fdnblb ids.tsv as kgen assigned it (FDN ids 0-309 unchanged)

"
    make dirac-tables   # the key embeds the committed ids
  fi
  head -n "$(wc -l < dirac/cardset/pools/fdn/ids.tsv)" dirac/cardset/pools/fdnblb/ids.tsv | cmp -s - dirac/cardset/pools/fdn/ids.tsv \
    || { echo "fdnblb ids.tsv does not start with fdn's: FDN ids moved" >&2; exit 1; }
  go vet ./organic/ ./organic/cmd/setaudit
  go test -run 'TestUnionPoolKeepsFDN' -count=1 -v -timeout 20m ./organic/ > "$OUT/union_test.log" 2>&1 \
    || { head -80 "$OUT/union_test.log"; exit 1; }
  tail -3 "$OUT/union_test.log"
  mkdir -p "$OUT/bin"
  go build -trimpath -buildvcs=false -o "$OUT/bin/setaudit" ./organic/cmd/setaudit
  go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ROOT/$LIB.tmp" ./organic/cmd/liborganic
  mv "$ROOT/$LIB.tmp" "$ROOT/$LIB"; rm -f "$ROOT/$LIB.h" "$ROOT/$LIB.tmp.h"
  echo "{\"lib\": \"$LIB\", \"gorge\": \"$(git rev-parse --short=10 HEAD)\", \"base\": \"$BASE\", \"cards\": \"$(readlink -f .cards)\"}" \
    | tee "$OUT/build.json"
  for i in 1 2 3 4; do git push private claude/217-union:refs/heads/gorge/claude/217-union && break || sleep $((i*10)); done
  ;;
audit)
  export GORGE_CARDS=$WT/.cards GOMAXPROCS=1
  mkdir -p "$OUT/audit"
  "$OUT/bin/setaudit" -pool mh3 -names "$WT/dirac/cardset/setlists/MH3.txt" -ref fdn -out "$OUT/audit" > "$OUT/audit/mh3.log" 2>&1 \
    || { cat "$OUT/audit/mh3.log"; exit 1; }   # no std-mh3 pool in this build: MH3's cards from the tail pools
  printf '%s\n' fdn fdnblb std-blb std-dsk std-tdm std-dft \
    | xargs -P "$N" -I{} sh -c '"$0/bin/setaudit" -pool {} -ref fdn -out "$0/audit" > "$0/audit/{}.log" 2>&1 || { echo "setaudit {} failed"; cat "$0/audit/{}.log"; exit 1; }' "$OUT"
  for p in fdn fdnblb std-blb std-dsk std-tdm std-dft mh3; do
    python3 -c "import json,sys; d=json.load(open('$OUT/audit/$p.audit.json')); print('$p', d['cards'], d['counts'], 'dup_groups', d['dup_groups'])"
  done
  ;;
census)
  CORES=$N $PY organic/census_217.py --sets BLB,DSK,TDM,DFT,MH3 --write-pool BLB
  ;;
pad)
  export ORGANIC_LIB=$LIB GORGE_CARDS=$WT/.cards CORES=$N
  for pair in "A:$A" "a7:$A7"; do
    tag=${pair%%:*}; src=${pair#*:}
    $PY organic/pad_217.py "$src" "$OUT/$tag-fdnblb/final.pt" --from fdn --to fdnblb
    ORGANIC_SET=fdnblb $PY organic/export_go.py "$OUT/$tag-fdnblb/final.pt"
  done
  ;;
smoke)
  export ORGANIC_LIB=$LIB GORGE_CARDS=$WT/.cards CORES=1
  $PY organic/smoke_217.py "$A" "$OUT/A-fdnblb/final.pt" --pairs 64 --blb-games 40 --out "$OUT/smoke.json"
  ;;
*) echo "usage: run_217.sh build|audit|census|pad|smoke" >&2; exit 2 ;;
esac
