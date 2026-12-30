#!/bin/bash
# Exp 253: speed check of an engine library against the last passing one (organic/speed_check.py). Queue only: the
# scheduler adds `speed-<build job>` after every job that builds organic/liborganic-*.dylib (organic/expq/speedhook.py).
#   bash organic/run_253.sh check organic/liborganic-252.dylib [speed_check.py flags]   # 3 phases, ~3-4 min
#   bash organic/run_253.sh learner                                                      # learner rows/s only
#   bash organic/run_253.sh status
#   bash organic/run_253.sh confirm organic/liborganic-247.dylib   # does the check itself work on this Mac? ~7 min:
#     every metric gives a number (same library in both arms: the noise), the learner twice, the 17 Dec chunk change is
#     flagged, and a learner that can't run fails with exit 3. The last three steps use a throwaway folder, no events
set -uo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-draft-zero/.venv/bin/python}
export PY
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
MODE=${1:?check LIB|learner|status}; shift
case "$MODE" in
  check) LIB=${1:?check needs the library path}; shift
         exec $PY organic/speed_check.py check --lib "$LIB" --cores $N "$@" ;;
  learner|status) exec $PY organic/speed_check.py "$MODE" --cores $N "$@" ;;
  confirm) LIB=${1:?confirm needs the library path}
         T=organic/runs/253-speed-check/confirm-$(date -u +%Y%m%dT%H%M%SZ); BAD=0
         sc() { $PY organic/speed_check.py "$@" --cores "$N"; }
         want() { local w=$1 name=$2 rc; shift 2; "$@"; rc=$?
                  if [ "$rc" = "$w" ]; then echo "[confirm] ok: $name (exit $rc)"
                  else echo "[confirm] FAILED: $name: exit $rc, expected $w"; BAD=1; fi; }
         want 0 "every metric measured" sc check --lib "$LIB" --force-ab --reps 5
         want 0 "learner measured again" sc learner --lib "$LIB"
         want 0 "learner at 8 chunks stored" sc learner --lib "$LIB" --base-dir "$T" --learner-settings '{"len_chunks": 8}' --accept
         want 0 "32 chunks flagged as slower" sc learner --lib "$LIB" --base-dir "$T" --learner-settings '{"len_chunks": 32}' --expect-regression
         want 3 "a learner that can't run fails the check" sc learner --lib "$LIB" --base-dir "$T" --learner-settings '{"minibatch": "broken"}' --warn-only
         [ "$BAD" = 0 ] && echo "[confirm] all 5 passed"
         exit $BAD ;;
  *) echo "usage: run_253.sh check LIB|learner|status|confirm LIB" >&2; exit 2 ;;
esac
