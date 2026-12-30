"""Detect live legacy queue runners from the process table (exp 171 cutover safety).

Legacy runners run main's old code (or the serial path) and set jobs `running` without an attempt id the packing
scheduler knows, so the scheduler must keep its hands off whatever they may start next:

- `hand_chain.py ID ID ...`: every listed job id not yet terminal is reserved for that runner.
- `exp_queue.py --only P[,P]` (no `run` subcommand): jobs whose id starts with those prefixes are reserved.
- bare legacy `exp_queue.py` (no `run`, no `--only`, not a one-shot command such as --status): owns the whole queue.
  The scheduler refuses to start while one lives, and starts nothing new if one appears later.
- `kaggle_runner_loop.sh`: re-runs `exp_queue.py --only <P>` every 2 min; reserves the prefixes named in the script
  (the whole queue if they can't be read).
- any other python process whose argv names non-terminal queue job ids: those ids are reserved (conservative; covers
  ad-hoc scripts that import exp_queue and run jobs by id).

Processes in the scheduler's own process groups (its jobs) and the scheduler itself are ignored. The `ps` reader is
injectable (`ps_fn`, returning `ps -A -o pid=,ppid=,pgid=,stat=,time=,lstart=,command=` text) for tests.
"""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .local import parse_ps, run_ps
from .store import LIVE_ROOT
from .store import ROOT as STORE_ROOT

ONE_SHOT_FLAGS = {"--status", "--dry-run", "--approve", "--reset", "-h", "--help"}
ONE_SHOT_SUBCOMMANDS = {"add", "edit", "move", "approve", "reset", "retry", "limit", "disable", "drain", "stop"}


@dataclass
class LegacyRunners:
    reserved_ids: dict[str, int] = field(default_factory=dict)        # job id -> pid of the legacy runner
    reserved_prefixes: dict[str, int] = field(default_factory=dict)   # id prefix -> pid
    bare_pids: list[int] = field(default_factory=list)                # legacy runners that own the whole queue
    described: list[str] = field(default_factory=list)                # one line per detected process
    ps_failed: str = ""                                               # why the process table couldn't be read

    def reason_for(self, job_id: str) -> str | None:
        if self.bare_pids:
            return f"reserved by legacy runner pid {self.bare_pids[0]} (bare exp_queue.py owns the whole queue)"
        if job_id in self.reserved_ids:
            return f"reserved by legacy runner pid {self.reserved_ids[job_id]}"
        for p, pid in self.reserved_prefixes.items():
            if job_id.startswith(p):
                return f"reserved by legacy runner pid {pid} (--only {p})"
        return None


def _argv(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _is_python(argv: list[str]) -> bool:
    return bool(argv) and "python" in os.path.basename(argv[0]).lower()


def _only_prefixes(args: list[str]) -> list[str] | None:
    for i, a in enumerate(args):
        if a == "--only" and i + 1 < len(args):
            return [x for x in args[i + 1].split(",") if x]
        if a.startswith("--only="):
            return [x for x in a.split("=", 1)[1].split(",") if x]
    return None


def detect(job_ids: Iterable[str], terminal_ids: Iterable[str] = (), ps_fn: Callable[[], str] = run_ps,
           own_pids: Iterable[int] = (), own_pgids: Iterable[int] = (), root: Path | None = None) -> LegacyRunners:
    """Classify live processes. job_ids: all queue job ids; terminal_ids: those already done/failed/skipped/disabled
    (never reserved)."""
    ids = set(job_ids)
    terminal = set(terminal_ids)
    own_p = set(own_pids) | {os.getpid()}
    own_g = {g for g in own_pgids if g}
    out = LegacyRunners()
    try:
        rows = parse_ps(ps_fn())
    except Exception as exc:   # fail closed: the caller keeps its last reservations and starts nothing this tick
        out.ps_failed = f"{type(exc).__name__}: {exc}"[:200]
        return out
    for r in rows:
        if r.pid in own_p or r.pgid in own_g or r.zombie:
            continue
        argv = _argv(r.command)
        if not argv:
            continue
        names = [os.path.basename(a) for a in argv]
        if "kaggle_runner_loop.sh" in names:
            k = names.index("kaggle_runner_loop.sh")
            prefixes = None
            script = Path(argv[k])
            cands = [script] if script.is_absolute() else [
                b / script for b in (root, STORE_ROOT, LIVE_ROOT) if b is not None]
            for c in cands:
                try:
                    prefixes = _only_prefixes(_argv(" ".join(
                        ln for ln in c.read_text().splitlines()
                        if "exp_queue.py" in ln and not ln.lstrip().startswith("#"))))
                except OSError:
                    continue
                if prefixes:
                    break
            if prefixes:
                for p in prefixes:
                    out.reserved_prefixes.setdefault(p, r.pid)
                out.described.append(f"pid {r.pid}: kaggle_runner_loop.sh (reserves {','.join(prefixes)}*)")
            else:
                out.bare_pids.append(r.pid)
                out.described.append(f"pid {r.pid}: kaggle_runner_loop.sh (prefixes unknown: whole queue)")
            continue
        if not _is_python(argv):
            continue
        if "hand_chain.py" in names:
            k = names.index("hand_chain.py")
            mine = [a for a in argv[k + 1:] if a in ids and a not in terminal]
            for a in mine:
                out.reserved_ids.setdefault(a, r.pid)
            out.described.append(f"pid {r.pid}: hand_chain.py (reserves {', '.join(mine) or 'nothing left'})")
            continue
        if "exp_queue.py" in names:
            rest = argv[names.index("exp_queue.py") + 1:]
            # the first positional after the flags that take a value is the subcommand, if any
            sub = None
            skip = False
            for a in rest:
                if skip:
                    skip = False
                    continue
                if a in ("--queue", "--locks-file", "--audit-lock", "--root", "--only", "--max-jobs", "--poll-s",
                         "--approve", "--reset"):
                    skip = True
                    continue
                if not a.startswith("-"):
                    sub = a
                    break
            if sub == "run":
                continue                      # a packing scheduler: the pid lock handles it
            if sub in ONE_SHOT_SUBCOMMANDS or ONE_SHOT_FLAGS & set(rest):
                continue                      # short-lived, starts nothing
            prefixes = _only_prefixes(rest)
            if prefixes:
                for p in prefixes:
                    out.reserved_prefixes.setdefault(p, r.pid)
                out.described.append(f"pid {r.pid}: legacy exp_queue.py --only {','.join(prefixes)}")
            else:
                out.bare_pids.append(r.pid)
                out.described.append(f"pid {r.pid}: bare legacy exp_queue.py (owns the whole queue)")
            continue
        named = [a for a in argv[1:] if a in ids and a not in terminal]
        if named:
            for a in named:
                out.reserved_ids.setdefault(a, r.pid)
            out.described.append(f"pid {r.pid}: python process naming jobs {', '.join(named)}")
    return out

