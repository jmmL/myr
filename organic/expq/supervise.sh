#!/bin/bash
# Keep the queue scheduler running (exp 171). Loops `exp_queue.py run [ARGS...]`:
#   exit 0 (drained, stopped, --until-empty)  -> the supervisor exits too
#   exit 2 (usage error, another scheduler holds the pid lock, adoption refused) or 4 (attached to a Claude
#          session) -> exits: restarting would not help
#   anything else (crash, kill -9, exit 3 = a legacy runner still owns the queue) -> waits 30 s and restarts
# Start it detached so closing a Claude session cannot kill it:
#   organic/expq/start_detached.sh organic/runs/queue-v2/supervisor.out [-- organic/expq/supervise.sh ARGS...]
# Stop it cleanly with `python3 organic/exp_queue.py stop` (or drain). SIGTERM to the supervisor forwards to the
# scheduler (which stops cleanly, leaving jobs running for the next one) and exits.
# Env: SUPERVISE_LOG (default organic/runs/queue-v2/supervisor.log), SUPERVISE_RESTART_S (30), QUEUE_PYTHON (python3).
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
log=${SUPERVISE_LOG:-$repo/organic/runs/queue-v2/supervisor.log}
py=${QUEUE_PYTHON:-python3}
restart_s=${SUPERVISE_RESTART_S:-30}
mkdir -p "$(dirname "$log")"
cd "$repo"
say() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) supervisor[$$]: $*" >>"$log"; }
child=0
term() {
  say "got a stop signal: forwarding to the scheduler (pid $child) and exiting"
  [ "$child" -gt 0 ] && kill -TERM "$child" 2>/dev/null && wait "$child"
  exit 0
}
trap term TERM INT HUP
say "start (ppid $PPID): $py organic/exp_queue.py run $*"
while true; do
  "$py" "$repo/organic/exp_queue.py" run "$@" >>"$log" 2>&1 &
  child=$!
  wait "$child"; rc=$?
  child=0
  case $rc in
    0) say "scheduler exited 0 (drained or stopped): supervisor exits"; exit 0 ;;
    2|4) say "scheduler exited $rc: not restarting (see the lines above)"; exit "$rc" ;;
  esac
  say "scheduler exited $rc: restarting in ${restart_s}s"
  sleep "$restart_s" &
  child=$!
  wait "$child"
  child=0
done
