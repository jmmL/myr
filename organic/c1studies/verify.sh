#!/bin/bash
set -euo pipefail
: "${QUEUE_SUBMITTED:?requires queue checkout}"
if [ -n "${C1_QUEUE_ARCHIVE_COMMIT:-}" ]; then
  test "$C1_QUEUE_ARCHIVE_COMMIT" = "$2"
else
  test "$(git -C gorge-src rev-parse HEAD)" = "$2"
fi
out=organic/runs/284-c1-combat/ready
mkdir "$out"
cp -R "$1/tables" "$1/lists" "$out/"
export ORGANIC_LIB="$PWD/$out/liborganic-284-c1full.dylib" GORGE_CARDS="$PWD/$out/tables"
export GOMAXPROCS=${CORES%.*} GOWORK=off CGO_ENABLED=1 GOFLAGS=
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 ORGANIC_GONET=cloop VECLIB_MAXIMUM_THREADS=1
python3 organic/c1studies/engine/install.py gorge-src
(cd gorge-src && go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ORGANIC_LIB" ./organic/cmd/liborganic)
LC_ALL=C grep -aq gonetCMode "$ORGANIC_LIB"
draft-zero/.venv/bin/python organic/deck_lists.py check --lists "$out/lists" | tee "$out/check.log"
python3 organic/c1studies/release.py seal --commit "$2"
