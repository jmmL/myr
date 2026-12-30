#!/bin/bash
# Restart the queue runner so that it loads new organic/expq code, without touching any running job (exp 253 repair).
#   bash organic/expq/restart_runner.sh check     # read only: may it be restarted now?
#   bash organic/expq/restart_runner.sh restart
# Running Mac jobs keep running and are picked up again by pid and start time. Running Kaggle kernels never depended on the
# runner: the new one reads their saved names from QUEUE.json and only asks for their status and downloads them. The one
# unsafe moment is a push in progress, so this first stops new starts (drain), waits until no push is open, then stops the
# runner with --leave-running (a plain `stop` would END the Mac jobs), waits until its processes are gone, and starts one
# new runner. It ends by checking that every job that ran is still running with the same Kaggle pushes, or has finished.
set -uo pipefail
cd "$(dirname "$0")/../.."
MODE=${1:-check}
SNAP=organic/runs/queue-v2/restart_before.json
PIDF=experiments/.queue-runner.pid
LOG=organic/runs/queue-v2/supervisor.log

look() {   # look check|push|save|compare: exit 0 = fine
  python3 - "$1" "$SNAP" <<'PY'
import json, sys, time
mode, snap = sys.argv[1:]
jobs = {j["id"]: j for j in json.load(open("experiments/QUEUE.json"))["jobs"]}
run = {i: j for i, j in jobs.items() if j.get("status") == "running"}
shards = lambda j: {e["slug"]: e for e in (j.get("shards_state") or {}).values()}
# "pushing" with a retry time still ahead is only waiting (e.g. all sessions in use): nothing is on its way to Kaggle
opened = [s for j in run.values() for s, e in shards(j).items()
          if e["state"] == "pushing" and float(e.get("retry_after") or 0) < time.time() + 120]
timed = [i for i, j in run.items() if j.get("timing_sensitive") or j.get("exclusive")]
ident = {i: {"attempt": j.get("attempt_id"), "pid": j.get("pid"),
             "pushed": {s: e.get("pushed_utc") for s, e in shards(j).items() if e["state"] != "pushing"}}
         for i, j in run.items()}
if mode == "check":
    for i, j in run.items():
        print(f"running: {i} ({j.get('resource')})", " ".join(f"{s}={e['state']}" for s, e in shards(j).items()))
    if timed:
        print("WAIT: a timed job is running:", *timed)
    if opened:
        print("WAIT: a push to Kaggle is open:", *opened)
    sys.exit(1 if timed or opened else 0)
if mode == "push":
    sys.exit(1 if opened else 0)
if mode == "save":
    json.dump(ident, open(snap, "w"), indent=1)
    sys.exit(0)
bad = 0
for i, b in json.load(open(snap)).items():
    j = jobs.get(i) or {}
    now = {s: e.get("pushed_utc") for s, e in shards(j).items()}
    moved = [s for s, t in b["pushed"].items() if now.get(s) != t]
    ok = j.get("attempt_id") == b["attempt"] and j.get("pid") == b["pid"] and not moved \
        and j.get("status") in ("running", "done")
    print(("ok: " if ok else "LOOK: ") + f"{i} is {j.get('status', 'not in the queue')}"
          + (f", {len(now)} Kaggle session(s), pushed once" if now and not moved else "")
          + (f", PUSHED AGAIN: {moved}" if moved else "") + ("" if ok else f" {j.get('fail_reason', '')}"))
    bad += not ok
sys.exit(1 if bad else 0)
PY
}
alive() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null; }

look check || exit 1
[ "$MODE" = check ] && { echo "fine to restart now"; exit 0; }
[ "$MODE" = restart ] || { echo "usage: restart_runner.sh check|restart" >&2; exit 2; }
R=$(cat "$PIDF" 2>/dev/null); alive "$R" || { echo "no runner is running (see $PIDF); start one yourself" >&2; exit 1; }
S=$(ps -o ppid= -p "$R" | tr -d ' ')
ps -o command= -p "$S" | grep -q supervise.sh || { echo "the runner's parent ($S) is not supervise.sh; stopping here" >&2; exit 1; }
python3 organic/exp_queue.py drain || exit 1
sleep "${SETTLE_S:-65}"          # two runner ticks (30 s): the drain is read and anything started before it is saved
for _ in $(seq 120); do look push && break; sleep 5; done
look push || { echo "a push stayed open for 10 min: the runner is draining (starts nothing new) but NOT stopped" >&2; exit 1; }
look save
python3 organic/exp_queue.py stop --leave-running || exit 1
for _ in $(seq 300); do alive "$R" || alive "$S" || break; sleep 2; done
if alive "$R" || alive "$S"; then
  echo "the old runner ($R) or supervisor ($S) is still there after 10 min (a long download?). No new one started: wait" \
       "until both are gone, then run: bash organic/expq/start_detached.sh organic/runs/queue-v2/supervisor.out" >&2
  exit 1
fi
START=$(wc -l < "$LOG")
bash organic/expq/start_detached.sh organic/runs/queue-v2/supervisor.out || exit 1
sleep "${SETTLE_S:-65}"
tail -n "+$((START + 1))" "$LOG" | grep -E "supervisor\[|adopted|refusing" | cut -c1-200
N=$(cat "$PIDF" 2>/dev/null)
alive "$N" && [ "$N" != "$R" ] || { echo "NO new runner: see $LOG" >&2; exit 1; }
look compare && echo "restarted: runner $R -> $N, nothing lost"
