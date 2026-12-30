#!/bin/bash
# Restart the a-line arena (port 8081) once no table has been touched for IDLE seconds, so a UI rebuild never
# ends a game someone is playing. Run detached: organic/expq/start_detached.sh <log> -- play/restart-arena-when-idle.sh
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IDLE=${IDLE:-600}
DATA="$ROOT/play/data-aline"
for _ in $(seq 1 288); do  # give up after 24 h
  newest=$(stat -f %m "$DATA"/g*/1.events 2>/dev/null | sort -n | tail -1)
  now=$(date +%s)
  if [ -z "$newest" ] || [ $((now - newest)) -ge "$IDLE" ]; then
    pids=$(pgrep -f 'play/bin/playaline .*-addr [^ ]*:8081')
    [ -n "$pids" ] && kill $pids && sleep 3
    echo "=== restarted when idle $(date -u +%FT%TZ) ===" >> "$DATA/arena-launch.log"
    exec "$ROOT/organic/expq/start_detached.sh" "$DATA/arena-launch.log" -- "$ROOT/play/play-aline.sh"
  fi
  sleep 300
done
