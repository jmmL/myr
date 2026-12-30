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
NAME=${NAME:-a4}  # the packed model's file name: organic/model/$NAME.pt and $NAME.orgw (098+: NAME=a5)
PY=${PY:-$ROOT/draft-zero/.venv/bin/python}
LIB=${ORGANIC_LIB:-$ROOT/organic/liborganic-085.dylib}  # any library with the 085 calls; used only to export a4

REV=${GORGE_REV:-HEAD}  # exp 158: pack a fixed engine commit (the dirty check then does not apply)
if [ "$REV" = HEAD ] && [ "${ALLOW_DIRTY:-0}" != "1" ] && ! git -C "$ROOT/gorge-organic" diff --quiet HEAD -- organic; then
  echo "gorge-organic/organic has uncommitted edits: commit first, so the box builds exactly what was tested (or set ALLOW_DIRTY=1 to archive HEAD anyway)" >&2
  exit 1
fi

TMP=$(mktemp -d /tmp/mtg-pack.XXXXXX)
trap 'rm -rf "$TMP"' EXIT
S=$TMP/mtg-rl
mkdir -p "$S/organic/model" "$S/organic/cloud" "$S/draft-zero/data/gorge/decks" "$S/draft-zero/assets/sample"

# The engine's files at REV: its folder in a commit of top/main, or the whole tree of a commit of an old gorge/ branch
REPO=$(git -C "$ROOT/gorge-organic" rev-parse --show-toplevel)
git -C "$REPO" cat-file -e "$REV^{commit}" 2>/dev/null || REPO=$ROOT/gorge-dz   # an old branch that was never joined
TREE=$(git -C "$REPO" rev-parse -q --verify "$REV:gorge-organic") || TREE=$REV
! git -C "$REPO" cat-file -e "$TREE:experiments/INDEX.tsv" 2>/dev/null || { echo "no engine in $REV: neither a commit with gorge-organic/ nor one of a gorge/ branch" >&2; exit 1; }
git -C "$REPO" archive --format=tar --prefix=gorge-organic/ "$TREE" | tar -x -C "$S"
mkdir -p "$S/gorge-organic/.cards"
cp -RL "$ROOT/gorge-organic/.cards/." "$S/gorge-organic/.cards/"  # cards.lock included: the library needs it

cp "$ROOT"/organic/{env,card_rows,deck_lists,cores,heavy_guard,model,rollout,deck_results,searchgen,export_go,train_a4,bench_train,board_327,guesser,playout_eval,stoprule,bottom_gen,bottom_fit,bottom_eval,open_gen,open_fit,open_eval,compiled_learner,few_ops,inputs3,learner_opts,play_nice,sealed,torch216,formats,loops_325,avg_saves,smoke_gpu,verify_273,verify_244,habits,rival_make,value_213,sealed_lists,token_table,packed_cards,gpu_answers}.py "$S/organic/"
cp "$ROOT/organic/formats.json" "$S/organic/"
mkdir -p "$S/organic/card_rows"; cp "$ROOT"/organic/card_rows/*.npz "$S/organic/card_rows/"
mkdir -p "$S/organic/sealed" "$S/organic/runs/280-searched-anchors"   # the decks kept for deciding matches: habits.py leaves them out
cp "$ROOT"/organic/sealed/*.tsv "$S/organic/sealed/"; cp "$ROOT"/organic/runs/280-searched-anchors/crown_decks.tsv "$S/organic/runs/280-searched-anchors/"
mkdir -p "$S/organic/rivals"; cp "$ROOT"/organic/rivals/held_out.json "$S/organic/rivals/"   # the opponents that training must refuse
cp "$ROOT"/organic/cloud/{check_332.py,check_compile_300.py,setup.sh,speedtest.sh,bench_gpu_train.sh,colab.ipynb,README.md,utillog.py} "$S/organic/cloud/"
if [ -n "${BOTTOM_NET:-}" ]; then
  cp "$BOTTOM_NET" "$S/organic/model/bottom_p12.json"
fi
for kv in ${EXTRA_JSON:-}; do
  cp "$ROOT/${kv#*=}" "$S/organic/model/${kv%%=*}.json"
done

cp "$CKPT" "$S/organic/model/$NAME.pt"
# a fresh export with its parity positions (differs from the run's own .orgw by float rounding only, ~1e-6)
ORGANIC_LIB=$LIB nice -n 19 "$PY" "$ROOT/organic/export_go.py" "$CKPT" "$S/organic/model/$NAME.orgw" >/dev/null
# EXTRA="a4=organic/runs/074-a4/A/final.pt ..." packs more frozen models beside it (e.g. for 086's swap opinions)
for kv in ${EXTRA:-}; do
  cp "$ROOT/${kv#*=}" "$S/organic/model/${kv%%=*}.pt"
  ORGANIC_LIB=$LIB nice -n 19 "$PY" "$ROOT/organic/export_go.py" "$ROOT/${kv#*=}" "$S/organic/model/${kv%%=*}.orgw" >/dev/null
done

# EXTRA_FILES="organic/run_173.sh organic/runs/098-judge-credit/kaggle/J/final.pt ..." copies files or folders
# verbatim, at the same path relative to the repo root (kaggle-command-mode: what a queued job's own command reads)
for f in ${EXTRA_FILES:-}; do
  case "$f" in /*|..*|*/../*|*/..) echo "EXTRA_FILES entries must be relative paths under the repo: $f" >&2; exit 1 ;; esac
  [ -e "$ROOT/$f" ] || { echo "EXTRA_FILES: missing $ROOT/$f" >&2; exit 1; }
  mkdir -p "$S/$(dirname "$f")"
  cp -RL "$ROOT/$f" "$S/$f"
done

cp -R "$ROOT/draft-zero/assets/sample/decks" "$S/draft-zero/assets/sample/"  # 80 small decks: the Go tests' fixtures

POOL=$ROOT/draft-zero/data/gorge/pool.tsv
if [ "${INCLUDE_EVAL:-0}" = "1" ]; then
  awk -F'\t' 'NR == 1 || $2 == "train" || $2 == "eval"' "$POOL" > "$S/draft-zero/data/gorge/pool.tsv"
  awk -F'\t' 'NR > 1 && ($2 == "train" || $2 == "eval") {print $1 ".json"}' "$POOL" > "$TMP/decks.txt"
else
  awk -F'\t' 'NR == 1 || $2 == "train"' "$POOL" > "$S/draft-zero/data/gorge/pool.tsv"
  awk -F'\t' 'NR > 1 && $2 == "train" {print $1 ".json"}' "$POOL" > "$TMP/decks.txt"
fi
tar -C "$ROOT/draft-zero/data/gorge/decks" -cf - -T "$TMP/decks.txt" | tar -C "$S/draft-zero/data/gorge/decks" -xf -

{
  echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "gorge_organic=$(git -C "$ROOT/gorge-organic" rev-parse "$REV")"
  echo "mtg_rl=$(git -C "$ROOT" rev-parse HEAD)"
  echo "go=$(go env GOVERSION)"
  echo "torch_mac=$("$PY" -c 'import torch; print(torch.__version__)')"
  echo "ckpt=$CKPT"
  echo "model=$NAME"
  echo "extra=${EXTRA:-}"
  echo "include_eval=${INCLUDE_EVAL:-0}"
  echo "packed_decks=$(wc -l < "$TMP/decks.txt" | tr -d ' ')"
  if [ -n "${EXTRA_FILES:-}" ]; then echo "extra_files=$EXTRA_FILES"; fi
} > "$S/BUILD_INFO"

mkdir -p "$(dirname "$OUT")"
COPYFILE_DISABLE=1 tar -czf "$OUT" -C "$TMP" mtg-rl
ls -lh "$OUT"
cat "$S/BUILD_INFO"
