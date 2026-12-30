#!/usr/bin/env bash
# Run one cloud check (organic/expq/kcloud.py) in a cloud container. The Kaggle key is a network secret that the
# container's proxy adds to each request, so the tool only needs a placeholder to start. KAGGLE_USERNAME must be set (Kaggle's list, which would tell it, is often
# refused from the cloud). Arguments go to kcloud.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
VENV=${KAGGLE_VENV:-$HOME/.cache/kaggle-venv}
if [ ! -x "$VENV/bin/kaggle" ]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" -q --disable-pip-version-check install kaggle==2.2.6
fi
export KAGGLE="$VENV/bin/kaggle"
unset KAGGLE_API_TOKEN
export KAGGLE_KEY=${KAGGLE_KEY:-00000000000000000000000000000000}
[ -n "${KAGGLE_USERNAME:-}" ] || { echo "PROBLEM: KAGGLE_USERNAME is not set"; echo "RESULT: problem"; exit 1; }
export KAGGLE_USERNAME
cd "$ROOT/organic"
exec python3 -m expq.kcloud "$@"
