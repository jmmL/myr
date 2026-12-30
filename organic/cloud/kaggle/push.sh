#!/usr/bin/env bash
# Push/monitor/download private Kaggle dataset & GPU kernel(s) for mtg-rl (exp 085).
#
# Prereq: ~/.kaggle/access_token (or ~/.kaggle/kaggle.json), chmod 600.
# Both the dataset and kernels are strictly PRIVATE (AGENTS.md §3: no public activity).
#
# Usage:
#   organic/cloud/kaggle/push.sh dataset [prebuilt_libs_dir]              # upload/update private box.tgz.dat (+ .so libs)
#   organic/cloud/kaggle/push.sh kernel <mode> [slug] [hours] [seed]      # modes: bench | stage2_ppo_2x | stage2_searchgen
#     RUN_CMD="bash organic/run_173.sh G" RUN_OUT=organic/runs/173-.../G RUN_ENV="HOURS=7.5 CPU_HOURS=28" \
#       push.sh kernel command <slug> <hours>                            # any box command (run_kaggle.py MODE command)
#     KERNEL_SOURCES="slug1 slug2" mounts those kernels' outputs under /kaggle/input; EXTRA_DATASETS="slug ..." mounts
#     more private datasets (exp 213 / 275: fits that read earlier kernels' data)
#   organic/cloud/kaggle/push.sh status [slug]                            # check remote run status
#   organic/cloud/kaggle/push.sh output [local_dir] [slug]                # download /kaggle/working/ artifacts
#   organic/cloud/kaggle/push.sh mine                                     # slugs of all our kernels, then LIST COMPLETE
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
KAGGLE=${KAGGLE:-$HOME/.local/bin/kaggle}
command -v "$KAGGLE" >/dev/null 2>&1 || KAGGLE=kaggle
TARBALL=${TARBALL:-$ROOT/organic/runs/085-searchgen/box.tar.gz}
PREBUILT_DEFAULT=$ROOT/organic/runs/085-searchgen/ubuntu24_libs
DS_SLUG=${DS_SLUG:-mtg-rl-box-085}
DEFAULT_KERN_SLUG=${KERN_SLUG:-mtg-rl-085-runner}

resolve_user() {
  if [ -n "${KAGGLE_USERNAME:-}" ]; then
    echo "$KAGGLE_USERNAME"
  elif [ -f "$HOME/.kaggle/kaggle.json" ]; then
    python3 -c "import json; print(json.load(open('$HOME/.kaggle/kaggle.json'))['username'])"
  elif [ -f "$HOME/.kaggle/access_token" ] || [ -n "${KAGGLE_API_TOKEN:-}" ]; then
    $HOME/.local/share/uv/tools/kaggle/bin/python -c \
      "from kaggle.api.kaggle_api_extended import KaggleApi; api=KaggleApi(); api.authenticate(); print(api.get_config_value('username'))" | tail -n 1   # kaggle prints its "outdated version" warning on stdout first
  else
    echo "Missing ~/.kaggle/access_token or ~/.kaggle/kaggle.json." >&2
    exit 1
  fi
}

CMD=${1:-}
case "$CMD" in
  dataset)
    [ -f "$TARBALL" ] || { echo "Missing $TARBALL — run organic/cloud/pack.sh first" >&2; exit 1; }
    LIBS_DIR=${2:-$PREBUILT_DEFAULT}
    USER=$(resolve_user)
    TMP=$(mktemp -d /tmp/mtg-kaggle-ds.XXXXXX)
    trap 'rm -rf "$TMP"' EXIT
    # Name as .dat so Kaggle stores the 102 MB archive as one opaque file instead of auto-extracting 28k deck JSONs
    ln "$TARBALL" "$TMP/box.tgz.dat" 2>/dev/null || cp "$TARBALL" "$TMP/box.tgz.dat"
    if [ -d "$LIBS_DIR" ]; then
      echo "Including prebuilt Ubuntu 24.04 .so libraries from $LIBS_DIR (offline Kaggle mode)"
      cp -L "$LIBS_DIR"/*.so* "$TMP/"
    fi
    cat > "$TMP/dataset-metadata.json" <<EOF
{
  "title": "${DS_TITLE:-mtg-rl box 085}",
  "id": "$USER/$DS_SLUG",
  "licenses": [{"name": "other"}]
}
EOF
    if "$KAGGLE" datasets status "$USER/$DS_SLUG" >/dev/null 2>&1; then
      echo "Updating existing PRIVATE dataset $USER/$DS_SLUG ..."
      "$KAGGLE" datasets version -p "$TMP" -m "update box.tgz.dat + ubuntu24 libs"
    else
      echo "Creating PRIVATE dataset $USER/$DS_SLUG ..."
      "$KAGGLE" datasets create -p "$TMP"   # private by default (no --public)
    fi
    ;;

  kernel)
    MODE=${2:-bench}
    SLUG=${3:-$DEFAULT_KERN_SLUG}
    HOURS=${4:-7.0}
    SEED=${5:-8601}
    PSTART=${6:-0}; PEND=${7:-0}
    # exp 191 confirmation: a job that plays a later part of a fixed pair list (the queue splits [0, total_pairs) over its
    # shards; EVAL_PAIR_OFFSET shifts every shard's range by that many pairs). Unset: unchanged.
    case "${EVAL_PAIR_OFFSET:-0}" in ''|*[!0-9]*) echo "EVAL_PAIR_OFFSET must be a whole number" >&2; exit 1 ;; esac
    if [ "${EVAL_PAIR_OFFSET:-0}" -gt 0 ]; then PSTART=$((PSTART + EVAL_PAIR_OFFSET)); PEND=$((PEND + EVAL_PAIR_OFFSET)); fi
    GPU=${ENABLE_GPU:-true}   # ENABLE_GPU=false: a CPU-only kernel (uses no GPU quota)
    NET=${ENABLE_INTERNET:-$GPU}      # GPU kernels train, and fetch PyTorch 2.16 (organic/torch216.py)
    USER=$(resolve_user)
    # MODE command (kaggle-command-mode): RUN_CMD / RUN_OUT / RUN_ENV are patched in as Python strings, so refuse
    # characters that would break the sed or the string; RUN_COPY_MIN must be a number
    for v in RUN_CMD RUN_OUT RUN_ENV; do
      case "${!v:-}" in *'"'*|*'\'*|*'|'*|*'&'*|*$'\n'*)
        echo "$v must not contain double quotes, backslashes, |, & or newlines: ${!v}" >&2; exit 1 ;; esac
    done
    case "${RUN_COPY_MIN:-1}" in ''|*[!0-9.]*) echo "RUN_COPY_MIN must be a number" >&2; exit 1 ;; esac
    TMP=$(mktemp -d /tmp/mtg-kaggle-kern.XXXXXX)
    trap 'rm -rf "$TMP"' EXIT
    sed -e "s/^MODE = \".*\"/MODE = \"$MODE\"/" \
        -e "s/^RUN_HOURS = .*/RUN_HOURS = $HOURS/" \
        -e "s/^BASE_SEED = .*/BASE_SEED = $SEED/" \
        -e "s/^PAIR_START = .*/PAIR_START = $PSTART/" \
        -e "s/^PAIR_END = .*/PAIR_END = $PEND/" \
        ${EVAL_MODEL0:+-e "s/^EVAL_MODEL0 = .*/EVAL_MODEL0 = \"$EVAL_MODEL0\"/"} \
        ${EVAL_MODEL1:+-e "s/^EVAL_MODEL1 = .*/EVAL_MODEL1 = \"$EVAL_MODEL1\"/"} \
        ${EVAL_TOTAL_PAIRS:+-e "s/^EVAL_TOTAL_PAIRS = .*/EVAL_TOTAL_PAIRS = $EVAL_TOTAL_PAIRS/"} \
        ${EVAL_CHUNK:+-e "s/^EVAL_CHUNK = .*/EVAL_CHUNK = $EVAL_CHUNK/"} \
        ${EVAL_PLAYOUT:+-e "s/^EVAL_PLAYOUT = .*/EVAL_PLAYOUT = $EVAL_PLAYOUT/"} \
        ${EVAL_STOP_Z:+-e "s/^EVAL_STOP_Z = .*/EVAL_STOP_Z = $EVAL_STOP_Z/"} \
        ${EVAL_STOP_EQ:+-e "s/^EVAL_STOP_EQ = .*/EVAL_STOP_EQ = $EVAL_STOP_EQ/"} \
        ${EVAL_STOP_STEP:+-e "s/^EVAL_STOP_STEP = .*/EVAL_STOP_STEP = $EVAL_STOP_STEP/"} \
        ${EVAL_TURNS:+-e "s/^EVAL_TURNS = .*/EVAL_TURNS = $EVAL_TURNS/"} \
        ${EVAL_DEPTH:+-e "s/^EVAL_DEPTH = .*/EVAL_DEPTH = $EVAL_DEPTH/"} \
        ${EVAL_TAG:+-e "s/^EVAL_TAG = .*/EVAL_TAG = \"$EVAL_TAG\"/"} \
        ${EVAL_WORKERS:+-e "s/^EVAL_WORKERS = .*/EVAL_WORKERS = $EVAL_WORKERS/"} \
        ${EVAL_USE_REAL_SPLIT:+-e "s/^EVAL_USE_REAL_SPLIT = .*/EVAL_USE_REAL_SPLIT = $EVAL_USE_REAL_SPLIT/"} \
        ${EVAL_EXTRA:+-e "s|^EVAL_EXTRA = .*|EVAL_EXTRA = \"$EVAL_EXTRA\"|"} \
        ${RUN_CMD:+-e "s|^RUN_CMD = .*|RUN_CMD = \"$RUN_CMD\"|"} \
        ${RUN_OUT:+-e "s|^RUN_OUT = .*|RUN_OUT = \"$RUN_OUT\"|"} \
        ${RUN_ENV:+-e "s|^RUN_ENV = .*|RUN_ENV = \"$RUN_ENV\"|"} \
        ${RUN_COPY_MIN:+-e "s/^RUN_COPY_MIN = .*/RUN_COPY_MIN = $RUN_COPY_MIN/"} \
        "$ROOT/organic/cloud/kaggle/run_kaggle.py" > "$TMP/run_kaggle.py"
    TITLE=$(echo "$SLUG" | tr '-' ' ')
    cat > "$TMP/kernel-metadata.json" <<EOF
{
  "id": "$USER/$SLUG",
  "title": "$TITLE",
  "code_file": "run_kaggle.py",
  "language": "python",
  "kernel_type": "script",
  "is_private": true,
  "enable_gpu": $GPU,
  "enable_internet": $NET,
$([ "$GPU" = true ] && echo '  "machine_shape": "NvidiaTeslaT4",')
  "dataset_sources": ["$USER/$DS_SLUG"$(for k in ${EXTRA_DATASETS:-}; do printf ', "%s/%s"' "$USER" "$k"; done)],
  "competition_sources": [],
  "kernel_sources": [$(SEP=; for k in ${KERNEL_SOURCES:-}; do printf '%s"%s/%s"' "$SEP" "$USER" "$k"; SEP=", "; done)]
}
EOF
    KIND=$([ "$GPU" = true ] && echo "GPU" || echo "CPU-only")
    echo "Pushing PRIVATE offline Kaggle $KIND kernel $USER/$SLUG (MODE=$MODE, HOURS=$HOURS, SEED=$SEED) ..."
    if [ "$GPU" = true ]; then "$KAGGLE" kernels push -p "$TMP" --accelerator NvidiaTeslaT4
    else "$KAGGLE" kernels push -p "$TMP"; fi
    echo "Check status with: organic/cloud/kaggle/push.sh status $SLUG"
    ;;

  status)
    SLUG=${2:-$DEFAULT_KERN_SLUG}
    USER=$(resolve_user)
    "$KAGGLE" kernels status "$USER/$SLUG"
    ;;

  mine)
    # Every kernel of ours, one slug a line. "LIST COMPLETE" comes last, only after Kaggle said there are no more pages.
    for p in $(seq 1 60); do
      T=$("$KAGGLE" kernels list --mine --page-size 200 --sort-by dateCreated -p "$p" --csv)
      if grep -q '^Not found' <<<"$T"; then [ "$p" -gt 1 ] && echo "LIST COMPLETE"; exit 0; fi
      grep -q '^ref,' <<<"$T" || { echo "unexpected kernel list, page $p: ${T:0:300}" >&2; exit 1; }
      sed -nE 's#^[^, ]+/([^, ]+),.*#\1#p' <<<"$T"
    done
    echo "kernel list never ended" >&2; exit 1
    ;;

  output)
    OUT_DIR=${2:-$ROOT/organic/runs/085-searchgen/kaggle}
    SLUG=${3:-$DEFAULT_KERN_SLUG}
    USER=$(resolve_user)
    mkdir -p "$OUT_DIR"
    # Without the imagined-opponent deck files (belief/<pool>/decks, one small file a deck, rebuilt from the pool when needed):
    # 311's 6,000 a session took longer than the queue's 30-minute limit (24 Dec). OUT_PATTERN overrides.
    "$KAGGLE" kernels output "$USER/$SLUG" -p "$OUT_DIR" --page-size 200 --file-pattern "${OUT_PATTERN:-^(?!.*/belief/.*/decks/)}"
    ls -lh "$OUT_DIR"
    ;;

  *)
    echo "Usage: $0 {dataset [libs_dir]|kernel <mode> [slug] [hours] [seed]|status [slug]|output [dir] [slug]}" >&2
    exit 1
    ;;
esac
