#!/usr/bin/env bash
# Play the human-pretrained opponent on the normal dirac arena.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODEL_DIR="${HUMAN_MODEL_DIR:-$ROOT/organic/runs/283-human-play/pretrained}"
LABEL="Human-pretrained"
if [ -z "${HUMAN_MODEL_DIR:-}" ] && [ ! -s "$MODEL_DIR/verify.json" ]; then
  MODEL_DIR="$ROOT/organic/runs/283-human-play/pilot2-model"
  LABEL="Human-pretrained pilot"
fi

for artifact in fdn.pt fdn.orgw final.pt final.orgw verify.json; do
  if [ ! -s "$MODEL_DIR/$artifact" ]; then
    echo "Human pretraining or native verification is pending ($artifact missing in $MODEL_DIR)." >&2
    exit 1
  fi
done
MODEL_DIR="$(cd "$MODEL_DIR" && pwd)"

export BOT="${BOT:-human-fdn}"
export ORGANIC_LIB="${ORGANIC_LIB:-$ROOT/organic/liborganic-283.dylib}"
exec "$ROOT/play/play-aline.sh" \
  -aline "human-fdn=$MODEL_DIR/fdn.pt,sims=0,gonet=$MODEL_DIR/fdn.orgw,plctr=1,set=fdn,label=$LABEL FDN (17Lands)" \
  -aline "human-mh3=$MODEL_DIR/final.pt,sims=0,gonet=$MODEL_DIR/final.orgw,plctr=1,set=fdnblbmh3,pool=draft-zero/data/gorge-mh3/pool.tsv,belief=6625,label=$LABEL MH3 (17Lands)" \
  "$@"
