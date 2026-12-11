#!/usr/bin/env bash
# Pack what a rented box needs to make search data (exp 085): the engine source at its committed HEAD, the Python
# files searchgen.py uses, a4 (checkpoint + Go export + parity positions), the deck pool's TRAIN decks only (the eval
# split never leaves the Mac, so data can't touch held-out decks), the 80 sample decks the Go tests use, and the card
# data. Run on the Mac:
#
#   organic/cloud/pack.sh [out.tar.gz]        # default organic/runs/085-searchgen/box.tar.gz
#
# then copy it to the box and run organic/cloud/setup.sh there (see organic/cloud/README.md).
# Nothing here rents, uploads or spends anything.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=${1:-$ROOT/organic/runs/085-searchgen/box.tar.gz}
CKPT=${CKPT:-$ROOT/organic/runs/074-a4/A/final.pt}
PY=${PY:-python3}
LIB=${ORGANIC_LIB:-$ROOT/organic/liborganic-085.dylib}  # any library with the 085 calls; used only to export a4

if [ "${ALLOW_DIRTY:-0}" != "1" ] && ! git -C "$ROOT/gorge-organic" diff --quiet HEAD -- organic; then
  echo "gorge-organic/organic has uncommitted edits: commit first, so the box builds exactly what was tested (or set ALLOW_DIRTY=1 to archive HEAD anyway)" >&2
  exit 1
fi

TMP=$(mktemp -d /tmp/mtg-pack.XXXXXX)
trap 'rm -rf "$TMP"' EXIT
S=$TMP/mtg-rl
mkdir -p "$S/organic/model" "$S/organic/cloud" "$S/draft-zero/data/gorge/decks" "$S/draft-zero/assets/sample"

git -C "$ROOT/gorge-organic" archive --format=tar --prefix=gorge-organic/ HEAD | tar -x -C "$S"
mkdir -p "$S/gorge-organic/.cards"
cp -RL "$ROOT/gorge-organic/.cards/." "$S/gorge-organic/.cards/"  # cards.lock included: the library needs it

cp "$ROOT"/organic/{env,model,rollout,searchgen,export_go,train_a4,bench_train,guesser}.py "$S/organic/"
cp "$ROOT"/organic/cloud/{setup.sh,speedtest.sh,bench_gpu_train.sh,colab.ipynb,README.md} "$S/organic/cloud/"

cp "$CKPT" "$S/organic/model/a4.pt"
# a fresh export with its parity positions (differs from the run's own .orgw by float rounding only, ~1e-6)
ORGANIC_LIB=$LIB nice -n 19 "$PY" "$ROOT/organic/export_go.py" "$CKPT" "$S/organic/model/a4.orgw" >/dev/null

cp -R "$ROOT/draft-zero/assets/sample/decks" "$S/draft-zero/assets/sample/"  # 80 small decks: the Go tests' fixtures

POOL=$ROOT/draft-zero/data/gorge/pool.tsv
awk -F'\t' 'NR == 1 || $2 == "train"' "$POOL" > "$S/draft-zero/data/gorge/pool.tsv"
awk -F'\t' 'NR > 1 && $2 == "train" {print $1 ".json"}' "$POOL" > "$TMP/decks.txt"
tar -C "$ROOT/draft-zero/data/gorge/decks" -cf - -T "$TMP/decks.txt" | tar -C "$S/draft-zero/data/gorge/decks" -xf -

{
  echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "gorge_organic=$(git -C "$ROOT/gorge-organic" rev-parse HEAD)"
  echo "mtg_rl=$(git -C "$ROOT" rev-parse HEAD)"
  echo "go=$(go env GOVERSION)"
  echo "torch_mac=$("$PY" -c 'import torch; print(torch.__version__)')"
  echo "ckpt=$CKPT"
  echo "train_decks=$(wc -l < "$TMP/decks.txt" | tr -d ' ')"
} > "$S/BUILD_INFO"

mkdir -p "$(dirname "$OUT")"
COPYFILE_DISABLE=1 tar -czf "$OUT" -C "$TMP" mtg-rl
ls -lh "$OUT"
cat "$S/BUILD_INFO"
