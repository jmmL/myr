#!/usr/bin/env bash
# Make a new private box dataset from an existing one plus a few repo files, without the Mac (exp 213): the source
# dataset's box.tgz.dat gets FILES appended under mtg-rl/ (same paths as in the repo) and a BUILD_INFO_OVERLAY note;
# its .so libraries are uploaded unchanged. Needs the kaggle CLI and credentials (~/.kaggle). Private, like push.sh.
#
#   SRC=<dir with the source dataset's files> DS_SLUG=mtg-rl-box-213 FILES="organic/gen_213.py ..." \
#     organic/cloud/kaggle/overlay_box.sh
# The source dir comes from `kaggle datasets download <user>/mtg-rl-box-202 -p <dir> --unzip`.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
: "${SRC:?set SRC}" "${DS_SLUG:?set DS_SLUG}" "${FILES:?set FILES}"
KAGGLE=${KAGGLE:-$HOME/.local/bin/kaggle}
command -v "$KAGGLE" >/dev/null 2>&1 || KAGGLE=kaggle
[ -f "$SRC/box.tgz.dat" ] || { echo "no $SRC/box.tgz.dat" >&2; exit 1; }
USER=${KAGGLE_USERNAME:?set KAGGLE_USERNAME}
TMP=$(mktemp -d /tmp/mtg-overlay.XXXXXX)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/ds" "$TMP/add/mtg-rl"
for f in $FILES; do
  case "$f" in /*|..*|*/../*) echo "FILES must be repo-relative: $f" >&2; exit 1 ;; esac
  [ -e "$ROOT/$f" ] || { echo "missing $ROOT/$f" >&2; exit 1; }
  mkdir -p "$TMP/add/mtg-rl/$(dirname "$f")"
  cp -RL "$ROOT/$f" "$TMP/add/mtg-rl/$f"
done
{
  echo "overlay_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "overlay_from=$(basename "$SRC")"
  echo "overlay_mtg_rl=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
  echo "overlay_files=$FILES"
} > "$TMP/add/mtg-rl/BUILD_INFO_OVERLAY"
gzip -dc "$SRC/box.tgz.dat" > "$TMP/box.tar"
tar -rf "$TMP/box.tar" -C "$TMP/add" mtg-rl
gzip -c "$TMP/box.tar" > "$TMP/ds/box.tgz.dat"
rm -f "$TMP/box.tar"
for f in "$SRC"/*.so*; do [ -e "$f" ] && cp -L "$f" "$TMP/ds/"; done
tar -tzf "$TMP/ds/box.tgz.dat" > "$TMP/list"  # a file, not a pipe (pipefail + grep -q)
for f in $FILES; do grep -qxF "mtg-rl/$f" "$TMP/list" || { echo "overlay lacks $f" >&2; exit 1; }; done
cat > "$TMP/ds/dataset-metadata.json" <<META
{"title": "mtg-rl box ${DS_SLUG#mtg-rl-box-}", "id": "$USER/$DS_SLUG", "licenses": [{"name": "other"}]}
META
ls -lh "$TMP/ds"
if "$KAGGLE" datasets status "$USER/$DS_SLUG" >/dev/null 2>&1; then
  "$KAGGLE" datasets version -p "$TMP/ds" -m "overlay: $FILES"
else
  "$KAGGLE" datasets create -p "$TMP/ds"   # private by default
fi
for _ in $(seq 1 60); do
  s=$("$KAGGLE" datasets status "$USER/$DS_SLUG" 2>&1 || true)
  echo "[$(date -u +%FT%TZ)] dataset status: $s"
  case "$s" in *ready*) exit 0 ;; esac
  sleep 30
done
echo "dataset not ready after 30 min" >&2
exit 1
