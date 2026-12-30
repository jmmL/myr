#!/usr/bin/env bash
# Exp 158 local steps (run by the queue, experiments/QUEUE.json jobs 158-*): pack the Kaggle box and upload it.
#
#   organic/launch_158.sh box      # pack a6 + held-out decks + gorge-organic HEAD, upload dataset mtg-rl-box-158 with
#                                  #   133's Linux libraries (setup only; the match needs 158's, built next)
#   organic/launch_158.sh libs     # re-upload the dataset with the libraries 158-libs built on Kaggle
#
# Both wait until Kaggle reports the dataset ready, so the next queue job can attach it.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
D=organic/runs/158-search-anchor/kaggle
export TARBALL=$ROOT/$D/box.tar.gz DS_SLUG=mtg-rl-box-158 DS_TITLE="mtg-rl box 158"
KAGGLE=${KAGGLE:-$HOME/.local/bin/kaggle}
mkdir -p "$D"

wait_ready() {
  local user
  user=$(python3 -c "import json,os; print(json.load(open(os.path.expanduser('~/.kaggle/kaggle.json')))['username'])" 2>/dev/null || echo "${KAGGLE_USERNAME:?set KAGGLE_USERNAME}")
  for _ in $(seq 1 60); do
    s=$("$KAGGLE" datasets status "$user/$DS_SLUG" 2>&1 || true)
    echo "[$(date -u +%FT%TZ)] dataset status: $s"
    case "$s" in *ready*) return 0 ;; esac
    sleep 30
  done
  echo "dataset not ready after 30 min" >&2
  return 1
}

case "${1:-}" in
  box)
    GORGE_REV=8c348895da CKPT=$ROOT/organic/runs/098-judge-credit/kaggle/J/final.pt NAME=a6 INCLUDE_EVAL=1 \
      ORGANIC_LIB=$ROOT/organic/liborganic-158.dylib nice -n 10 bash organic/cloud/pack.sh "$TARBALL"
    tar -xzOf "$TARBALL" mtg-rl/BUILD_INFO
    tar -tzf "$TARBALL" | grep -q "mtg-rl/organic/deck_results.py" || { echo "box lacks deck_results.py" >&2; exit 1; }
    bash organic/cloud/kaggle/push.sh dataset "$ROOT/organic/runs/133-search-rr/kaggle/libs/ubuntu24_libs_a5"
    wait_ready
    ;;
  libs)
    L=$D/libs/ubuntu24_libs_a5
    [ -f "$L/liborganic.so" ] || L=$(dirname "$(find "$D" -name liborganic.so -path '*ubuntu24_libs_a5*' | head -1)")
    python3 -c "import sys; b=open('$L/liborganic.so','rb').read(); sys.exit(0 if b'playout_prior_floor' in b else 'libs lack playout_prior_floor')"
    bash organic/cloud/kaggle/push.sh dataset "$ROOT/$L"
    wait_ready
    ;;
  *)
    echo "usage: $0 box|libs" >&2
    exit 2
    ;;
esac
