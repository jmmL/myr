"""Is this process attached to a Claude session? (exp 171; 2026-12-14)

Archiving or closing a Claude session kills the processes it started: on 14 Dec that killed the main queue runner
and the 158 runner mid-job. The scheduler must run detached (organic/expq/start_detached.sh: own session, parent
launchd, pid 1). `exp_queue.py run` refuses to start when an ancestor is a Claude process or a Claude shell snapshot,
unless its parent is pid 1 or --allow-attached is given.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable


def _ps_table() -> str:
    return subprocess.run(["ps", "-ax", "-o", "pid=,ppid=,command="], capture_output=True, text=True,
                          timeout=20).stdout


def _is_claude(command: str) -> bool:
    if "shell-snapshots" in command:
        return True
    for tok in command.split()[:2]:          # the program and, for node/python launchers, its script
        if "claude" in Path(tok).name.lower():
            return True
    return False


def claude_ancestor(pid: int | None = None, ps_fn: Callable[[], str] = _ps_table) -> str | None:
    """The first ancestor of `pid` (default: this process) that is a Claude process, as 'pid N: command', else None.
    A parent of pid 1 means detached: None."""
    pid = os.getpid() if pid is None else pid
    table: dict[int, tuple[int, str]] = {}
    for line in ps_fn().splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            table[int(parts[0])] = (int(parts[1]), parts[2] if len(parts) > 2 else "")
    if pid not in table:
        return None
    if table[pid][0] == 1:
        return None
    seen = set()
    cur = table[pid][0]
    while cur > 1 and cur in table and cur not in seen:
        seen.add(cur)
        ppid, cmd = table[cur]
        if _is_claude(cmd):
            return f"pid {cur}: {cmd[:160]}"
        cur = ppid
    return None
