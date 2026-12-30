#!/bin/bash
# Start a command fully detached from the calling session (exp 171; AGENTS.md, 2026-12-14): its own session,
# parent launchd (pid 1), stdin /dev/null, stdout+stderr appended to <log>. Archiving or closing the Claude session
# (or terminal) that ran this script then cannot kill it. macOS has no setsid command, so python3 does
# fork / setsid / fork / exec. Prints the detached pid; exits non-zero if its parent is not pid 1.
#
#   organic/expq/start_detached.sh <log> -- <command...>   # any command
#   organic/expq/start_detached.sh <log> [-- ]             # no command: the queue scheduler via supervise.sh
#   organic/expq/start_detached.sh <log> -- organic/expq/supervise.sh --adopt-legacy-kaggle 158-L
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
if [ $# -lt 1 ]; then
  sed -n '2,10p' "$0" >&2
  exit 2
fi
log=$1; shift
if [ "${1:-}" = "--" ]; then shift; fi
if [ $# -eq 0 ]; then set -- "$here/supervise.sh"; fi
mkdir -p "$(dirname "$log")"
exec /usr/bin/env python3 -c '
import os, subprocess, sys, time
log, cmd = sys.argv[1], sys.argv[2:]
r, w = os.pipe()
pid = os.fork()
if pid == 0:                                   # first child: new session, then fork again and exit
    os.close(r)
    os.setsid()
    pid2 = os.fork()
    if pid2:
        os.write(w, str(pid2).encode())
        os._exit(0)
    os.close(w)
    fd = os.open("/dev/null", os.O_RDONLY)
    os.dup2(fd, 0)
    lf = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.dup2(lf, 1)
    os.dup2(lf, 2)
    os.closerange(3, 4096)                    # drop inherited pipes of the calling session
    try:
        os.execvp(cmd[0], cmd)
    except OSError as e:
        os.write(2, ("start_detached: exec %r failed: %s\n" % (cmd, e)).encode())
        os._exit(127)
os.close(w)
os.waitpid(pid, 0)
got = os.read(r, 32).decode().strip()
if not got:
    sys.exit("start_detached: no pid from the detaching child")
gpid = int(got)
ppid = ""
for _ in range(50):                            # the reparent to launchd is near-instant
    ppid = subprocess.run(["ps", "-o", "ppid=", "-p", str(gpid)], capture_output=True, text=True).stdout.strip()
    if ppid == "1" or not ppid:
        break
    time.sleep(0.1)
print(gpid)
if ppid != "1":
    sys.exit("start_detached: pid %d has parent %r, not 1 (exited already? see %s)" % (gpid, ppid or "none", log))
' "$log" "$@"
