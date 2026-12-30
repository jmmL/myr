#!/bin/bash
# Exp 326: the first jobs submitted to the queue from a cloud thread (organic/expq/AUTOPILOT.md).
#   run_326.sh first     writes one file to the results folder
#   run_326.sh build     the engine library from the queue's checkout of the engine (gorge-src), then loads it. No card tables: it is
#                        only a test of building inside the limits, and nothing should play with it
#   run_326.sh gpu       a minute of training on the GPU
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/326-queue-self-run
mkdir -p "$OUT"
case "${1:-}" in
  first)
    { echo "utc $(date -u +%FT%TZ)"; echo "commit $(git rev-parse HEAD 2>/dev/null || echo unknown)"; sw_vers 2>/dev/null || uname -sr; python3 --version; } > "$OUT/first.txt"
    cat "$OUT/first.txt" ;;
  build)
    N=${CORES:-4}; N=${N%.*}; LIB=$PWD/organic/liborganic-326.dylib
    export CGO_ENABLED=1 GOFLAGS= GOWORK=off GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
    (cd gorge-src; go vet ./organic/cmd/liborganic
      go build -trimpath -buildvcs=false -buildmode=c-shared -ldflags "-X main.buildCommit=$(git rev-parse HEAD)" -o "$LIB" ./organic/cmd/liborganic)
    rm -f organic/liborganic-326.h
    python3 - "$LIB" <<'PY' | tee "$OUT/build.json"
import ctypes, sys
lib = ctypes.CDLL(sys.argv[1])
lib.org_build_info.restype = ctypes.c_char_p
print(lib.org_build_info().decode())
PY
    ;;
  gpu) "${PY:-draft-zero/.venv/bin/python}" organic/check_326.py --out "$OUT/gpu.json" ;;
  *) echo "usage: run_326.sh first|build|gpu" >&2; exit 2 ;;
esac
