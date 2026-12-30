#!/usr/bin/env bash
# Exp 335: the T4 session's package, from 325-t4's own, which stays as it is: the same engine, cards, decks and networks, with
# this commit's Python code. In the cloud. Uploads nothing unless UPLOAD=1.
#   SRC=<dir with mtg-rl-box-325t4's files> OUT=<new dir> bash organic/cloud/box_335.sh
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd); : "${SRC:?}" "${OUT:?}"
sum() { sha256sum "$1" | cut -d' ' -f1; }
[ "$(sum "$SRC/box.tgz.dat")" = 3e07ce57f715340d58014712af337ed845d23df3b18abd7f341873bab2554c29 ] || { echo "SRC is not 325-t4's package" >&2; exit 1; }
[ "$(sum "$SRC/liborganic.so")" = 8c3c510f2ced0d6a86c2032e50451641e12bb267791e4564844d3db5d9d68d9b ] || { echo "SRC does not hold 331's engine" >&2; exit 1; }
[ ! -e "$OUT" ] || { echo "$OUT exists" >&2; exit 1; }
git -C "$ROOT" diff --quiet HEAD -- organic || { echo "uncommitted changes in organic/" >&2; exit 1; }
mkdir -p "$OUT/libs"; tar -xzf "$SRC/box.tgz.dat" -C "$OUT" 2> /dev/null
B=$OUT/mtg-rl; rm -f "$B"/organic/*.py "$B"/organic/cloud/*.py
git -C "$ROOT" archive HEAD -- ':(glob)organic/*.py' organic/card_rows ':(glob)organic/cloud/*.py' | tar -xf - -C "$B"
cp "$SRC"/*.so* "$OUT/libs/"
echo "exp335=Python code of mtg_rl $(git -C "$ROOT" rev-parse HEAD)" >> "$B/BUILD_INFO"
tar -czf "$OUT/box.tar.gz" -C "$OUT" mtg-rl; ls -lh "$OUT/box.tar.gz"
[ "${UPLOAD:-}" = 1 ] || exit 0
export TARBALL=$OUT/box.tar.gz DS_SLUG=${DS_SLUG:-mtg-rl-box-335b} DS_TITLE="mtg-rl box 335b"
! "${KAGGLE:-kaggle}" datasets status "${KAGGLE_USERNAME:?}/$DS_SLUG" > /dev/null 2>&1 || { echo "$DS_SLUG exists already" >&2; exit 1; }
bash "$ROOT/organic/cloud/kaggle/push.sh" dataset "$OUT/libs"
