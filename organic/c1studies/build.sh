#!/bin/bash
# Compile only in the disposable source checkout supplied by the queue.
set -euo pipefail
: "${QUEUE_SUBMITTED:?requires a queue checkout}"
export GOMAXPROCS=${CORES%.*} GOWORK=off CGO_ENABLED=1 GOFLAGS=
export ORGANIC_LIB="$PWD/organic/liborganic-284-c1study.dylib"
export GORGE_CARDS="$PWD/organic/runs/284-c1-inputs/tables"
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 VECLIB_MAXIMUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1
out=organic/runs/284-c1-combat
mkdir -p "$out/lists"
test "$(git -C gorge-src rev-parse HEAD)" = 8a6455dd389ac005eb4a4425393d8ec41b589327
python3 organic/c1studies/engine/install.py gorge-src
(cd gorge-src && go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ORGANIC_LIB" ./organic/cmd/liborganic)
LC_ALL=C grep -aq gonetCMode "$ORGANIC_LIB"
export ORGANIC_GONET=cloop
export PYTHONPATH="$PWD/organic/runs/284-c1-inputs/deps"
py=draft-zero/.venv/bin/python
cp organic/pools/bo1-dec25/fdn.* "$out/lists/"
if [ ! -f "$out/lists/mh3.tsv.gz" ]; then
  "$py" organic/deck_lists.py build --set MH3 --corpus organic/runs/284-c1-inputs/corpus --out "$out/lists"
fi
"$py" organic/deck_lists.py check --lists "$out/lists" | tee "$out/check.log"
shasum -a 256 "$ORGANIC_LIB" "$out"/lists/*.tsv.gz | tee "$out/verified.sha256"
