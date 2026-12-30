#!/bin/bash
# Restart the queue visualiser so it picks up new code (run as a light queue job on the Mac). It runs under launchd
# (label found by name); kickstart -k restarts it in place. Without a launchd job, the old server is stopped and a
# detached one started. Then checks the page answers and records one build's profile under organic/runs/queueviz/.
set -uo pipefail
cd "$(dirname "$0")/../.."
OUT=organic/runs/queueviz
mkdir -p "$OUT"
PORT=${QUEUEVIZ_PORT:-8765}

label=$(launchctl list 2>/dev/null | awk '{print $3}' | grep -i -E 'queueviz|queue-?viz|visuali[sz]er' | head -1)
if [ -n "$label" ]; then
  echo "launchd job: $label"
  launchctl kickstart -k "gui/$(id -u)/$label"
else
  pids=$(pgrep -f 'tools/queueviz/server.py' || true)
  echo "no launchd job found; old server pid(s): ${pids:-none}"
  [ -n "$pids" ] && kill -TERM $pids
  sleep 8
  # a supervisor (launchd KeepAlive under another label) may have restarted it already: don't start a second one
  if pgrep -f 'tools/queueviz/server.py' >/dev/null; then
    echo "restarted by its supervisor: $(pgrep -f 'tools/queueviz/server.py' | tr '\n' ' ')"
  else
    organic/expq/start_detached.sh "$OUT/server.out" -- nice -n 5 python3 tools/queueviz/server.py --port "$PORT"
  fi
fi

ok=""
for i in $(seq 30); do
  sleep 2
  if curl -fsS -m 5 "http://127.0.0.1:$PORT/api/cache" >/dev/null 2>&1; then ok=1; break; fi
done
[ -n "$ok" ] || { echo "visualiser did not answer on port $PORT within 60 s" >&2; exit 1; }
echo "visualiser up on port $PORT: $(pgrep -f 'tools/queueviz/server.py' | tr '\n' ' ')"

# one profiled build with the new code (cold caches: the slowest case), at low priority
nice -n 10 python3 tools/queueviz/server.py --profile "$OUT/profile-$(date -u +%Y%m%dT%H%M%SZ).txt"
