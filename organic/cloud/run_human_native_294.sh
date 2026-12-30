#!/usr/bin/env bash
# CPU-only Kaggle native fork evaluation, built from pinned source and patch.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$PWD
OUT=$ROOT/organic/runs/294-human-vs-a8
N=${CORES:-4}; N=${N%.*}; [ "$N" -ge 1 ] || N=1
export PY=python3 ORGANIC_GONET=go
if ! go version 2>/dev/null | grep -q go1.27.4; then
  curl -fsSL https://go.dev/dl/go1.27.4.linux-amd64.tar.gz -o /tmp/go294.tgz
  rm -rf /tmp/go && tar -C /tmp -xzf /tmp/go294.tgz && rm /tmp/go294.tgz
  export PATH=/tmp/go/bin:$PATH
fi
dpkg -s libopenblas-dev >/dev/null 2>&1 || (apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libopenblas-dev)
G=$ROOT/wt-294-cloud; mkdir -p "$G"
tar -xzf "$OUT/gorge294.tgz" -C "$G"
rm "$OUT/gorge294.tgz"
(cd "$G" && patch -p1 < "$ROOT/organic/patches/294-fork-context.patch")
ln -s "$ROOT/gorge-organic/.cards" "$G/.cards"
export ORGANIC_LIB=$ROOT/organic/liborganic-294.so
(cd "$G" && export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N && make dirac-tables && go test -tags openblas -v -count=1 -timeout 40m -run 'TestFork268|TestFork294RawCandidate|TestForkConfigChecks' ./organic/ > "$OUT/build_tests.log" 2>&1 && grep -q '^--- PASS: TestFork268 ' "$OUT/build_tests.log" && grep -q '^--- PASS: TestFork294RawCandidate ' "$OUT/build_tests.log" && go build -tags openblas -trimpath -buildvcs=false -buildmode=c-shared -o "$ORGANIC_LIB" ./organic/cmd/liborganic)
bash organic/run_294.sh prepare
(cd "$G" && ORGW="$OUT/a7-fdn.orgw" go test -tags openblas -v -run '^TestGoNetParity$' ./organic/ && ORGW="$OUT/a7-joint.orgw" go test -tags openblas -v -run '^TestGoNetParity$' ./organic/) > "$OUT/export_parity.log" 2>&1
bash organic/run_294.sh FDN
bash organic/run_294.sh MH3
