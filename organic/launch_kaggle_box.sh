#!/usr/bin/env bash
# Generic Kaggle box steps for a queued eval (generalises organic/launch_158.sh; queue-utilisation thread, 2026-12-14).
#
#   D=<run dir> DS_SLUG=<dataset> GORGE_REV=<gorge-organic commit> BOX_LIB=<Mac library for the model export> \
#     [EXTRA="a3=path.pt ..."] [EXTRA_JSON="open=path.json ..."] [EXTRA_FILES="path ..."] organic/launch_kaggle_box.sh box
#       pack a6 + extras + held-out decks + gorge-organic at GORGE_REV, upload DS_SLUG with 133's Linux libraries
#       (enough for setup; the match needs libraries built from GORGE_REV, made by a build_libs Kaggle job next)
#   D=... DS_SLUG=... organic/launch_kaggle_box.sh libs
#       re-upload DS_SLUG with the libraries that build_libs job wrote under $D (checks the 126 stop rule is in them)
#
# Both wait until Kaggle reports the dataset ready, so the next queue job can attach it.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
: "${D:?set D}" "${DS_SLUG:?set DS_SLUG}"
export TARBALL=$ROOT/$D/box.tar.gz DS_SLUG DS_TITLE="mtg-rl box ${DS_SLUG#mtg-rl-box-}"
KAGGLE=${KAGGLE:-$HOME/.local/bin/kaggle}
mkdir -p "$D"

# Same credential lookup as organic/cloud/kaggle/push.sh (env, kaggle.json, or the access_token the queue's jobs use).
resolve_user() {
  if [ -n "${KAGGLE_USERNAME:-}" ]; then
    echo "$KAGGLE_USERNAME"
  elif [ -f "$HOME/.kaggle/kaggle.json" ]; then
    python3 -c "import json; print(json.load(open('$HOME/.kaggle/kaggle.json'))['username'])"
  elif [ -f "$HOME/.kaggle/access_token" ] || [ -n "${KAGGLE_API_TOKEN:-}" ]; then
    "$HOME/.local/share/uv/tools/kaggle/bin/python" -c \
      "from kaggle.api.kaggle_api_extended import KaggleApi; api=KaggleApi(); api.authenticate(); print(api.get_config_value('username'))" | tail -n 1   # kaggle prints its "outdated version" warning on stdout first
  else
    echo "Missing ~/.kaggle/access_token or ~/.kaggle/kaggle.json." >&2
    return 1
  fi
}

wait_ready() {
  local user s
  user=$(resolve_user)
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
    : "${GORGE_REV:?set GORGE_REV}" "${BOX_LIB:?set BOX_LIB}"
    GORGE_REV=$GORGE_REV CKPT=$ROOT/organic/runs/098-judge-credit/kaggle/J/final.pt NAME=a6 INCLUDE_EVAL=1 \
      EXTRA="${EXTRA:-}" EXTRA_JSON="${EXTRA_JSON:-}" EXTRA_FILES="${EXTRA_FILES:-}" ORGANIC_LIB=$ROOT/$BOX_LIB \
      nice -n 10 bash organic/cloud/pack.sh "$TARBALL"
    tar -xzOf "$TARBALL" mtg-rl/BUILD_INFO
    if [ -n "${EXTRA_FILES:-}" ]; then  # kaggle-command-mode: files a queued job's own command reads
      tar -tzf "$TARBALL" > "$D/box.list"   # a file, not a pipe: grep -q closing early would trip pipefail
      for f in $EXTRA_FILES; do
        grep -qxF "mtg-rl/$f" "$D/box.list" || grep -qF "mtg-rl/$f/" "$D/box.list" || { echo "box lacks $f (EXTRA_FILES)" >&2; exit 1; }
      done
    fi
    tar -tzf "$TARBALL" | grep -q "mtg-rl/organic/playout_eval.py" || { echo "box lacks playout_eval.py" >&2; exit 1; }
    bash organic/cloud/kaggle/push.sh dataset "${PREBUILT_LIBS:-$ROOT/organic/runs/133-search-rr/kaggle/libs/ubuntu24_libs_a5}"
    wait_ready
    ;;
  libs)
    L=$(dirname "$(find "$D" -name liborganic.so -path '*ubuntu24_libs_a5*' -newer "$D/box.tar.gz" | head -1)")
    [ -f "$L/liborganic.so" ] || { echo "no freshly built liborganic.so under $D" >&2; exit 1; }
    python3 -c "import sys; b=open('$L/liborganic.so','rb').read(); sys.exit(0 if b'playout_stop_eq' in b else 'libs lack the 126 stop rule')"
    grep -h gorge_organic "$L/BUILD_INFO"
    bash organic/cloud/kaggle/push.sh dataset "$ROOT/$L"
    wait_ready
    ;;
  wait) wait_ready ;;   # a dataset another script uploaded (run_239k.sh)
  *)
    echo "usage: $0 box|libs|wait" >&2
    exit 2
    ;;
esac
