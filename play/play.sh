#!/usr/bin/env bash
# Launch the Myr browser arena on the dirac engine.
#
#   ./play/play.sh          then open http://127.0.0.1:8081
#
# Set Mulligans to 2 and pick bot `a4-po` to play the crowned bot (about 1 s per move).
set -euo pipefail

PLAY_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$PLAY_DIR/.." && pwd)"
GORGE="${GORGE_DIR:-$ROOT/../gorge}"
CARDS="${GORGE_CARDS:-$ROOT/.cards}"
BIN="$PLAY_DIR/bin/playaline"

if [ ! -d "$CARDS/cardsfolder" ]; then
  echo "Card scripts not found at $CARDS. Run 'make cards' first (or set GORGE_CARDS)." >&2
  exit 1
fi

if [ ! -f "$GORGE/server/gorged/webdist/index.html" ]; then
  echo "Building gorge web client (requires Node 20.19+)..." >&2
  (cd "$GORGE" && make web)
fi

echo "Building playaline..." >&2
mkdir -p "$PLAY_DIR/bin"
(cd "$ROOT" && go build -o "$BIN" ./play/aline)

A4="${A4:-models/a4/final.pt}"
A4_GO="${A4_GO:-models/a4/final.orgw}"
PORT="${PORT:-8081}"

if [ ! -f "$ROOT/$A4" ] && [ ! -f "$A4" ]; then
  echo "Model checkpoint not found at $A4. Download the a4 release weights into models/a4/ or set A4=... A4_GO=..." >&2
  exit 1
fi

BOT_ARGS=(
  -aline "a4-po=$A4,sims=1,playout=144,gonet=$A4_GO,label=a4 + play-out search (crowned; ~1 s/move)"
  -aline "a4-raw=$A4,sims=0,label=a4 raw (no search)"
)
if [ -n "${A3:-}" ] && [ -n "${A3_GO:-}" ]; then
  BOT_ARGS+=(
    -aline "a3-po=$A3,sims=1,playout=144,gonet=$A3_GO,label=a3 + play-out search"
    -aline "a3-raw=$A3,sims=0,label=a3 raw (no search)"
  )
fi

echo "Starting Myr arena at http://127.0.0.1:$PORT" >&2
cd "$GORGE"
exec "$BIN" \
  -root "$ROOT" \
  -aline-cards "$CARDS" \
  "${BOT_ARGS[@]}" \
  -engine dirac \
  -dirac-autopay \
  -seats 2 \
  -addr "127.0.0.1:$PORT" \
  -cards "$CARDS" \
  -dir "$PLAY_DIR/data" \
  -decks "$PLAY_DIR/decks-aline" \
  -art-dir "$PLAY_DIR/art" \
  -vsbot \
  -tables 0 \
  -prewarm=false \
  -site-name "Myr — MTG Bot Arena" \
  "$@"
