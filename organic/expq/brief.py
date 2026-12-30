"""`exp_queue.py status`: a ~20-line queue summary for agents (token saving, 21 Dec trial).

A few sections, each capped so the whole output stays short whatever the queue holds:
  RUNNING          every running job (capped), with resource, cores and elapsed time
  NEXT             the next pending jobs per machine (resource), in queue order; '*' = waiting on a dependency
  DECIDED (24h)    planned looks at a match that ended it, with what the rule said ("win", "stop: no gain")
  FAILED (24h)     jobs that failed, or finished with a failing gate, in the last 24 hours

Use the full table (`status --full`) only when the brief view is not enough.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Iterable

from .store import ACTIVE_STATUSES, deps_satisfied

MAX_RUNNING = 8
NEXT_PER_MACHINE = 3
MAX_FAILED = 5
NOTE_W = 60


def _parse_utc(s: Any) -> dt.datetime | None:
    if not isinstance(s, str):
        return None
    try:
        return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def _dur(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60}h{m % 60:02d}m" if m >= 60 else f"{m}m"


def _short(s: Any, w: int = NOTE_W) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= w else s[: w - 1] + "…"


def _more(n: int) -> list[str]:
    return [f"  … {n} more"] if n > 0 else []


def brief_lines(jobs: Iterable[dict[str, Any]], now: dt.datetime | None = None) -> list[str]:
    jobs = list(jobs)
    now = now or dt.datetime.now(dt.timezone.utc)
    by_id = {str(j.get("id")): j for j in jobs}
    status = lambda j: j.get("status", "pending")  # noqa: E731

    running = [j for j in jobs if status(j) in ACTIVE_STATUSES]
    pending = [j for j in jobs if status(j) == "pending"]
    cutoff = now - dt.timedelta(hours=24)
    failed, decided = [], []
    for j in jobs:
        fin = _parse_utc(j.get("finished_utc"))
        if fin is None or fin < cutoff:
            continue
        gr = j.get("gate_result") or {}
        if status(j) == "failed":
            failed.append((fin, j, j.get("fail_reason") or f"exit {j.get('exit_code')}"))
        elif status(j) == "done" and j.get("look"):         # it exits 1 when the match is over, whoever won
            if "threshold" in gr and not str(gr["threshold"]).endswith(": play on"):
                decided.append((fin, j, f"{gr['threshold']} (score {gr.get('observed')})"))
        elif status(j) == "done" and gr and not gr.get("passed", True):
            failed.append((fin, j, f"gate FAIL {gr.get('observed')} {gr.get('op')} {gr.get('threshold')}"))
    failed.sort(key=lambda t: t[0], reverse=True)
    decided.sort(key=lambda t: t[0], reverse=True)

    out = [f"Queue {now.strftime('%Y-%m-%d %H:%MZ')}: {len(running)} running, {len(pending)} pending, "
           f"{len(failed)} failed in 24h"]

    out.append("RUNNING")
    for j in running[:MAX_RUNNING]:
        st = _parse_utc(j.get("started_utc"))
        el = _dur((now - st).total_seconds()) if st else "?"
        cores = f" {j['cores']}c" if j.get("cores") else ""
        out.append(f"  {j['id']:26s} {j.get('resource', 'mac-cpu')}{cores} {el}")
    out += _more(len(running) - MAX_RUNNING)
    if not running:
        out.append("  (none)")

    out.append("NEXT (per machine, queue order; * = waits on deps, ! = unapproved)")
    machines: dict[str, list[dict[str, Any]]] = {}
    for j in pending:
        machines.setdefault(j.get("resource", "mac-cpu"), []).append(j)
    for res, js in machines.items():
        names = []
        for j in js[:NEXT_PER_MACHINE]:
            mark = ("" if deps_satisfied(j, by_id) else "*") + ("" if j.get("approved") else "!")
            names.append(j["id"] + mark)
        extra = f" (+{len(js) - NEXT_PER_MACHINE})" if len(js) > NEXT_PER_MACHINE else ""
        out.append(f"  {res:11s} {', '.join(names)}{extra}")
    if not machines:
        out.append("  (none)")

    if decided:
        out.append("DECIDED (24h)")
        for fin, j, why in decided[:MAX_FAILED]:
            out.append(f"  {j['id']:26s} {fin.strftime('%H:%MZ')} {_short(why)}")
        out += _more(len(decided) - MAX_FAILED)
    if failed:
        out.append("FAILED (24h)")
        for fin, j, why in failed[:MAX_FAILED]:
            out.append(f"  {j['id']:26s} {fin.strftime('%H:%MZ')} {_short(why)}")
        out += _more(len(failed) - MAX_FAILED)
    return out


def print_brief(data: dict[str, Any], now: dt.datetime | None = None) -> None:
    print("\n".join(brief_lines(data.get("jobs", []), now)))
