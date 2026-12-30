#!/usr/bin/env bash
set -euo pipefail

PLAY_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$PLAY_DIR/.." && pwd)"
WEBDIST_SRC="$ROOT/wt-arena-ux/server/gorged/webdist"
if [ -f "$WEBDIST_SRC/index.html" ]; then
  rsync -a --delete "$WEBDIST_SRC/" "$ROOT/gorge-up/server/gorged/webdist/"
fi
WEBDIST="$ROOT/gorge-up/server/gorged/webdist/index.html"
BIN="$PLAY_DIR/bin/playbots"
SRC="$PLAY_DIR/cmd/playbots/main.go"

if [ ! -f "$WEBDIST" ]; then
  echo "error: web client bundle not built ($WEBDIST missing)" >&2
  echo "run: cd \"$ROOT/wt-arena-ux/web\" && npm run build" >&2
  exit 1
fi

if [ ! -x "$BIN" ] || [ "$SRC" -nt "$BIN" ] || [ "$WEBDIST" -nt "$BIN" ]; then
  echo "building playbots..." >&2
  mkdir -p "$PLAY_DIR/bin"
  (cd "$PLAY_DIR" && CGO_ENABLED=0 go build -o "$BIN" ./cmd/playbots)
fi

latest_gen_net() {
  local pattern="$1"
  local latest=""
  # Sort lexicographically; g000, g001, ... / v0001, v0002, ...
  for f in $pattern; do
    if [ -f "$f" ]; then
      latest="$f"
    fi
  done
  printf '%s' "$latest"
}

NETBOT_ARGS=()
shopt -s nullglob

BASELINE_NET="$(latest_gen_net "$ROOT/runs/gym/baseline-3h/gens/g*/model.dzgw")"
if [ -n "$BASELINE_NET" ]; then
  # 1,600 sims: the highest budget shown to add strength (exp 048: 1,600 v 400 = 0.526 ± 0.017; 5,000 v 1,600
  # unresolved). About 0.3 s per move on the Mac. The 100-sim bot stays for comparison.
  NETBOT_ARGS+=(-netbot "gym-baseline=$BASELINE_NET,sims=1600,cpuct=0.5,topk=6")
  NETBOT_ARGS+=(-netbot "gym-baseline-100=$BASELINE_NET,sims=100,cpuct=0.5,topk=6")
  NETBOT_ARGS+=(-netbot "gym-baseline-raw=$BASELINE_NET,prior_only=true,topk=6")
fi

SHORT_NET="$(latest_gen_net "$ROOT/runs/gym/short-1h/gens/g*/model.dzgw")"
if [ -n "$SHORT_NET" ]; then
  NETBOT_ARGS+=(-netbot "gym-short=$SHORT_NET,sims=100,cpuct=0.5,topk=6")
fi

DZ_E1_NET="$(latest_gen_net "$ROOT/runs/local-e1/versions/player/v*/model.dzgw")"
if [ -n "$DZ_E1_NET" ]; then
  NETBOT_ARGS+=(-netbot "dz-e1=$DZ_E1_NET,sims=100,cpuct=0.25,topk=6")
fi

# Generation-0 MCTS baseline (no neural network) on the exact same FDN pool
NETBOT_ARGS+=(-netbot "az-fdn-nonet=none,sims=100,cpuct=0.5")

PORT="${PORT:-8080}"
echo "Starting Battlesphere at http://127.0.0.1:$PORT" >&2
for arg in "${NETBOT_ARGS[@]}"; do
  if [ "$arg" != "-netbot" ]; then
    echo "  registered: $arg" >&2
  fi
done

cd "$ROOT/gorge-up"
exec "$BIN" \
  -addr "127.0.0.1:$PORT" \
  -cards "$ROOT/gorge-up/.cards" \
  -decks "$ROOT/gorge-up/testkit/testutil/decks" \
  -default-net-decks "$ROOT/gorge-up/dirac/testdata/bench/fdn" \
  -default-net-belief "$ROOT/gorge-up/dirac/testdata/bench/fdn" \
  -dir "$PLAY_DIR/data" \
  -art-dir "$PLAY_DIR/art" \
  -vsbot \
  -tables 0 \
  -prewarm=false \
  -bot-search-slots 2 \
  -site-name "Battlesphere" \
  "${NETBOT_ARGS[@]}" \
  "$@"
