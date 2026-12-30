#!/bin/bash
# Test arena on a separate port from the merged branch (wt-arena-merge): web unit tests for the hand chips, then one FDN and
# one MH3 game start driven in Chrome with screenshots. Starts and stops only its own server. Part of the gorge-up retirement.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=$PWD; OUT=$REPO/organic/runs/gorge-up-retire/games; PORT=${SMOKE_PORT:-8099}
mkdir -p "$OUT/data"
if lsof -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then echo "port $PORT busy"; exit 2; fi
echo "== web unit tests (hand chips)"
( cd wt-arena-merge/web && PLAYWRIGHT_BROWSERS_PATH=/nonexistent npx vitest run src/components/HandFan.svelte.test.ts src/lib 2>&1 | tail -15 )
echo "== test arena on :$PORT"
( BIN="$OUT/playaline" MODFILE="$OUT/go.aline.mod" GORGE="$REPO/wt-arena-merge" PORT=$PORT LAN=0 ./play/play-aline.sh -dir "$OUT/data" ) >"$OUT/arena.log" 2>&1 &
pid=$!
cleanup() { pkill -P $pid 2>/dev/null || true; kill $pid 2>/dev/null || true; pkill -f "$OUT/playaline" 2>/dev/null || true; }
trap cleanup EXIT
for i in $(seq 1 90); do curl -fs -o /dev/null "http://127.0.0.1:$PORT/" && break; kill -0 $pid 2>/dev/null || { echo "arena died"; tail -5 "$OUT/arena.log"; exit 1; }; sleep 2; done
node organic/arena_games_check.mjs "http://127.0.0.1:$PORT" "$OUT/shots"
