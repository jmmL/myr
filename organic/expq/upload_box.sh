#!/bin/bash
# Upload a Kaggle package that a submitted job packed (autopilot.py). The queue's own step: it has the Kaggle sign-in, the job
# that packed doesn't. TARBALL, DS_SLUG, DS_TITLE and D are set by the queue; the argument is the folder with the Linux libraries.
set -euo pipefail
cd "$(dirname "$0")/../.."
no() { echo "REFUSED: $1"; exit 90; }
[ -f "$TARBALL" ] || no "no package at ${TARBALL#"$PWD"/}"
[ -d "$1" ] && [ -z "$(find "$1" -type l)" ] || no "$1 is missing or holds links"
python3 -c 'import os, sys
top, *paths = (os.path.realpath(p) for p in sys.argv[1:])
sys.exit(not all(p.startswith(top + "/") for p in paths))' "$D" "$TARBALL" "$1" || no "the package is not in $D"
bash organic/cloud/kaggle/push.sh dataset "$1"
bash organic/launch_kaggle_box.sh wait
