#!/bin/bash
# The Linux engine package that setup_308.json names, from a gorge source tree with its compiled card tables (.cards).
#   pack_engine_308.sh GORGE_TREE OUT.tgz [LIBS]     LIBS: folder with libopenblas.so.0 and libgfortran.so.5 (an older package's base/libs)
# Prints engine_sha256 and engine_lib for setup_308.json. Needs Go and libopenblas-dev.
set -euo pipefail
G=$(cd "$1" && pwd) OUT=$(realpath -m "$2") LIBS=$(realpath "${3:?}")
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; mkdir -p "$T/base/libs" "$(dirname "$OUT")"
(cd "$G" && go build -trimpath -buildvcs=false -tags openblas -ldflags="-s -w" -buildmode=c-shared -o "$T/base/libs/liborganic.so" ./organic/cmd/liborganic)
rm -f "$T/base/libs/liborganic.h"; cp -L "$LIBS"/libopenblas.so.0 "$LIBS"/libgfortran.so.5 "$T/base/libs/"
mkdir "$T/base/cards"; tar -C "$G/.cards" --exclude=./cardsfolder --exclude=./kernel-synth-tables -cf - . | tar -C "$T/base/cards" -xf -
tar -I "gzip -1" -cf "$OUT" -C "$T" base
echo "engine_sha256 $(sha256sum "$OUT" | cut -d' ' -f1)"
echo "engine_lib $(sha256sum "$T/base/libs/liborganic.so" | cut -c1-16)"
