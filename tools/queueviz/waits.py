"""What a queued job is waiting for, in words, worked out from the queue's own data (display only).

Nothing here approves, schedules or changes a job. Sources, all optional:
  depends_on        jobs that must finish first
  waits_for         describe-only: {"not_before": "...Z", "after_job": [ids], "text": "..."}; set with
                    `exp_queue.py edit ID 'waits_for={...}'` or in a submitted job file
  approve_when      the queue's own conditional approval (not_before, after_job, if_verdict)
  held_by_author, needs_approval, hold_reason, note, a description starting "HELD"
A hold that names something which has since happened is returned as `stale`, so it can't go out of date unnoticed.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

OPEN_JOB = {"pending", "running"}
OPEN_EXP = {"", "planned", "running", "needs-writeup"}
WAIT_FOR_EXP = re.compile(r"\bwait(?:s|ing)? (?:for|on) (?:exp(?:eriment)? )?(\d{3})\b", re.I)


def _ts(s: Any) -> Optional[float]:
    try:
        d = datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return d.timestamp() if 2000 <= d.year < 2100 else None  # years outside this can't be shown in local time


def day(t: float) -> str:
    d = datetime.fromtimestamp(t)
    return f"{d:%a} {d.day} {d:%b %H:%M}"


def _exp_num(exp_id: Any) -> str:
    m = re.match(r"\d{4}-\d{2}-\d{2}_(\d+)_", str(exp_id or ""))
    return m.group(1) if m else ""


def held_text(job: Mapping[str, Any]) -> str:
    """The job's own hand-written reason for being held, if any."""
    if job.get("hold_reason"):
        return str(job["hold_reason"])
    for key in ("note", "description"):
        t = str(job.get(key) or "")
        if re.match(r"\s*(HOLD|HELD)\b", t):
            return t
    return ""


def first_sentence(t: str, limit: int = 160) -> str:
    s = re.split(r"(?<=[.;])\s", t.strip(), maxsplit=1)[0].rstrip(".;")
    return s if len(s) <= limit else s[:limit - 1] + "…"


def waits_for(job: Mapping[str, Any], by_id: Mapping[str, Mapping[str, Any]], index: Mapping[str, Mapping[str, str]],
              now: float) -> Dict[str, Any]:
    """{"waits": [phrases], "stale": [phrases], "kind": "ready"|"job"|"date"|"person"|"held"} for a pending job."""
    waits: List[str] = []
    stale: List[str] = []
    after: List[str] = []

    def names(v) -> List[str]:  # `edit` doesn't check types, so a hand-set value may be anything
        v = [v] if isinstance(v, str) else v
        return [i for i in v if isinstance(i, str)] if isinstance(v, list) else []

    def unfinished(ids) -> List[str]:
        return [i for i in names(ids) if (by_id.get(i) or {}).get("status", "pending") != "done"]

    after += unfinished(job.get("depends_on"))
    date_wait = person = False
    said = False  # did waits_for / approve_when give anything to show?
    for key in ("waits_for", "approve_when"):
        before = (len(waits), len(after), len(stale))
        named: List[str] = []
        w = job.get(key)
        if not isinstance(w, Mapping) or job.get("approved"):
            continue
        t = _ts(w.get("not_before"))
        if t and t > now:
            waits.append(f"not before {day(t)}")
            date_wait = True
        elif t:
            stale.append(f"its date ({day(t)}) has passed and it is still not released")
        named = names(w.get("after_job"))
        after += [i for i in unfinished(named) if i not in after]
        if named and not unfinished(named):
            stale.append(f"{', '.join(named)} has finished and it is still not released")
        verdicts = w.get("if_verdict")
        for jid, want in (verdicts.items() if isinstance(verdicts, Mapping) else ()):
            waits.append(f"{jid} to read “{want}”")
        if w.get("text"):
            waits.append(str(w["text"]))
        said = said or (len(waits), len(after), len(stale)) != before or bool(unfinished(named))
    if after:
        waits.insert(0, "after " + ", ".join(after[:2]) + (f" and {len(after) - 2} more" if len(after) > 2 else ""))

    held = held_text(job)
    if not job.get("approved"):
        if job.get("needs_approval"):
            waits.append("your yes (" + "; ".join(map(str, job["needs_approval"]))[:120] + ")")
            person = True
        elif not said:
            if held:
                waits.append(first_sentence(re.sub(r"^\s*(HOLD|HELD)[\s:,-]*", "", held)))
            elif job.get("held_by_author"):
                waits.append("its thread to release it")
            else:
                waits.append("approval (no reason recorded)")

    # Hand-written holds that have been overtaken by events.
    for m in WAIT_FOR_EXP.finditer(held if not job.get("approved") else ""):
        num = m.group(1)
        rows = [r for e, r in index.items() if _exp_num(e) == num]
        busy = any(_exp_num(j.get("exp_id")) == num and j.get("status", "pending") in OPEN_JOB
                   for j in by_id.values() if j.get("id") != job.get("id"))
        if rows and rows[0].get("status") not in OPEN_EXP and not busy:
            stale.append(f"says it waits for {num}, which has finished")

    if not waits and not stale:
        kind = "ready"
    elif job.get("approved"):
        kind = "job"
    elif person:
        kind = "person"
    elif date_wait:
        kind = "date"
    else:
        kind = "held"
    return {"waits": waits, "stale": stale, "kind": kind}
