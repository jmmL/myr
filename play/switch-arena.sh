#!/usr/bin/env bash
# Moves Battlesphere on one port to the engine in wt-arena-next (the commit that play/battlesphere.json names). Games being played on that port are lost; other ports are left alone.
#   play/switch-arena.sh next
# Way back: check out the commits before the change in wt-arena-next and in this repository, and run it again.
# PORT=8081 by default; DATA=<folder> for another data folder; other settings as in play-aline.sh.
set -euo pipefail
cd "$(dirname "$0")/.."; ROOT=$PWD; PORT=${PORT:-8081}; DATA=${DATA:-$ROOT/play/data-aline}
case "${1:-}" in
next) GORGE=$ROOT/wt-arena-next; NAME=playaline-next ;;
*) echo "usage: play/switch-arena.sh next" >&2; exit 2 ;;
esac
# build first, so that a failed build leaves the running arena alone
BUILD_ONLY=1 PORT=$PORT LAN=0 GORGE=$GORGE BIN=$ROOT/play/bin/$NAME MODFILE=$ROOT/play/bin/go.$NAME.mod GOTOOLCHAIN=go1.27.4 ./play/play-aline.sh
pids=$(pgrep -f "/playaline[^ ]* .*-addr 127\.0\.0\.1:$PORT( |\$)" || true)   # not the forwarder to the home network
[ -z "$pids" ] || kill $pids
for _ in $(seq 1 40); do curl -fs -o /dev/null "http://127.0.0.1:$PORT/api/decks" || break; sleep 0.5; done
mkdir -p "$DATA"
organic/expq/start_detached.sh "$DATA/arena.log" -- env PORT="$PORT" GORGE="$GORGE" BIN="$ROOT/play/bin/$NAME" \
  MODFILE="$ROOT/play/bin/go.$NAME.mod" GOTOOLCHAIN=go1.27.4 ./play/play-aline.sh -dir "$DATA" >/dev/null
for _ in $(seq 1 150); do
  if curl -fs -o /dev/null "http://127.0.0.1:$PORT/api/decks"; then echo "the arena on $PORT now runs the $1 engine: http://127.0.0.1:$PORT"; exit 0; fi
  sleep 1
done
echo "the arena on $PORT did not come up; see $DATA/arena.log" >&2; exit 1
