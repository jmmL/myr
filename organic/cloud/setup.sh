#!/usr/bin/env bash
# Set up a rented Linux box (Ubuntu 22.04/24.04, x86_64 or arm64) from pack.sh's tarball (exp 085). Run inside the
# unpacked mtg-rl folder:
#
#   tar -xzf box.tar.gz && cd mtg-rl && organic/cloud/setup.sh
#
# Installs OpenBLAS and Go (official go.dev tarball, the version the Mac built with), builds the engine library with
# the OpenBLAS matrix maths, makes a Python venv with torch (CUDA build when an NVIDIA GPU is present, CPU build
# otherwise; an already installed torch is reused), then checks the Go network against PyTorch on a4's parity
# positions. Writes env.sh for the speed test and runs. Stops on the first failure.
set -euo pipefail
cd "$(dirname "$0")/../.."
HERE=$PWD
GOV=$(sed -n 's/^go=//p' BUILD_INFO)
SUDO=""
[ "$(id -u)" -eq 0 ] || SUDO=sudo

echo "== packages"
$SUDO apt-get update -qq
env DEBIAN_FRONTEND=noninteractive $SUDO apt-get install -y -qq build-essential libopenblas-dev python3-venv python3-pip curl rsync

echo "== Go $GOV"
case $(uname -m) in x86_64) GA=amd64 ;; aarch64|arm64) GA=arm64 ;; *) echo "unknown arch $(uname -m)" >&2; exit 1 ;; esac
if ! /usr/local/go/bin/go version 2>/dev/null | grep -q "$GOV "; then
  curl -fsSL "https://go.dev/dl/$GOV.linux-$GA.tar.gz" -o /tmp/go.tgz
  $SUDO rm -rf /usr/local/go
  $SUDO tar -C /usr/local -xzf /tmp/go.tgz
fi
export PATH=/usr/local/go/bin:$PATH
go version

echo "== engine libraries"
# go mode: the network in Go on OpenBLAS. torch mode: torch answers the network, so its library leaves OpenBLAS out
# (an OpenMP OpenBLAS beside torch's own OpenMP runtime aborts the process; seen with Homebrew's on the Mac).
(cd gorge-organic && go build -tags openblas -buildmode=c-shared -o "$HERE/organic/liborganic.so" ./organic/cmd/liborganic)
(cd gorge-organic && go build -buildmode=c-shared -o "$HERE/organic/liborganic-torch.so" ./organic/cmd/liborganic)

echo "== Python"
python3 -m venv --system-site-packages .venv
if ! .venv/bin/python -c "import torch" 2>/dev/null; then
  if command -v nvidia-smi >/dev/null; then
    .venv/bin/pip install -q torch numpy          # Linux wheels on PyPI are the CUDA build
  else
    .venv/bin/pip install -q torch numpy --index-url https://download.pytorch.org/whl/cpu
  fi
fi
.venv/bin/python -c "import torch, numpy; print('torch', torch.__version__, 'cuda', torch.cuda.is_available(), 'numpy', numpy.__version__)"

cat > env.sh <<EOF
export PATH=/usr/local/go/bin:\$PATH
export OPENBLAS_NUM_THREADS=1
export OMP_NUM_THREADS=1
export ORGANIC_LIB=$HERE/organic/liborganic.so
export ORGANIC_LIB_TORCH=$HERE/organic/liborganic-torch.so
export GORGE_CARDS=$HERE/gorge-organic/.cards
export PY=$HERE/.venv/bin/python
export A4_PT=$HERE/organic/model/a4.pt
export A4_GO=$HERE/organic/model/a4.orgw
EOF
. ./env.sh

echo "== checks"
(cd gorge-organic && ORGW=$A4_GO go test -tags openblas ./organic -run 'TestGoNetParity|TestRecordAct' -bench GoNet -benchtime 2000x -v 2>&1 \
  | grep -E 'max \||ns/op|record rows|^(ok|FAIL|---)')
nproc
command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,memory.total --format=csv || true
chmod +x "$HERE"/organic/cloud/*.sh
echo "setup done: . ./env.sh && organic/cloud/speedtest.sh && organic/cloud/bench_gpu_train.sh"
