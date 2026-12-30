"""How busy the machines are and how long their work will last (AUTOPILOT.md, "Idle time and running dry").

Clock: adds up, at every tick of the scheduler, how long the Mac and each Kaggle CPU session had nothing to do, by UTC day. Time in
which the scheduler didn't run (the Mac asleep) isn't counted as idle; `watched_h` says how much was seen. Days before this existed
come from the scheduler's log, which names the running jobs every ten minutes, so they are good to about that.
"The Mac" is a job on its processor or GPU. A program that only watches a cloud machine, or uploads, leaves it idle.

forecast: plays the waiting jobs forward to see when a machine will first have nothing to do. An estimate: job times come from how
long earlier ones took, matches are taken to go on at their looks, and memory is left out.
"""
from __future__ import annotations

import json
import re
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from .interfaces import KAGGLE_CPU, KAGGLE_GPU, Capacities
from .planner import KAGGLE, MAC_FAMILY, SIDE, job_resource, peak_shortfall, resolve_allocation
from .store import ACTIVE_STATUSES, atomic_write

FILE = "organic/runs/queue-v2/usage.json"
LOG = "organic/runs/queue-v2/supervisor.log"
GAP_S = 300.0               # between two ticks: more, and the scheduler was away
BEAT_GAP_S = 900.0          # the same between two heartbeats in the log
DAYS = 21
MAC = MAC_FAMILY | SIDE
SHORT_H, FINE_H = 2.0, 3.0  # warn under the first; a new warning only after it was over the second
SOON_H = 0.25               # a gap this short between two jobs is not running dry
FAR_H = 48.0
RECENT_H = 72.0             # a job that failed longer ago is not offered as something to repair


def stamp(s: Any) -> float | None:
    try:
        return datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _load(path: Path) -> dict:
    try:
        d = json.loads(path.read_text())
        for day in [x for part in ("days", "past") for x in (d.get(part) or {}).values()]:
            sum([day["watched_h"], day["mac_idle_h"], *day["kaggle_idle_h"]])        # TypeError unless they are numbers
        sum([d.get("last") or 0, d.get("since") or 0])
        return d
    except (OSError, ValueError, TypeError, KeyError, AttributeError):       # not ours any more: count from now on
        return {}


# ---- the clock ---------------------------------------------------------------------------------------------------------
def add(days: dict, at: float, dt: float, mac_busy: bool, used: int, sessions: int) -> None:
    """dt seconds that ended at `at`."""
    d = days.setdefault(time.strftime("%Y-%m-%d", time.gmtime(at - dt / 2)), {"watched_h": 0.0, "mac_idle_h": 0.0, "kaggle_idle_h": []})
    h = dt / 3600
    d["watched_h"] += h
    d["mac_idle_h"] += 0.0 if mac_busy else h
    k = d["kaggle_idle_h"]
    k += [0.0] * (sessions - len(k))
    for i in range(used, sessions):          # the sessions have no names: the first is the one in use most
        k[i] += h


def shards(j: dict) -> list[dict]:
    s = j.get("shards_state")
    return [e for e in s.values() if isinstance(e, dict)] if isinstance(s, dict) else []


def busy(jobs: Iterable[dict]) -> tuple[bool, int]:
    """(does the Mac work, Kaggle CPU sessions in use)."""
    run = [j for j in jobs if j.get("status") in ACTIVE_STATUSES]
    return (any(job_resource(j) in MAC for j in run),
            sum(e.get("state") in ("pushing", "running") for j in run if job_resource(j) == KAGGLE_CPU for e in shards(j)))


class Clock:
    def __init__(self, root: Path):
        self.path = Path(root) / FILE

    def tick(self, jobs: list[dict], sessions: int, now: float) -> None:
        d = _load(self.path)
        dt = now - float(d.get("last") or 0)
        days = d.setdefault("days", {})
        d.setdefault("since", now)
        if 0 < dt <= GAP_S:
            add(days, now, dt, *busy(jobs), sessions)
        d["last"] = now
        d["days"] = {k: days[k] for k in sorted(days)[-DAYS:]}
        atomic_write(self.path, json.dumps(d, indent=1))

    def wants_past(self) -> bool:
        d = _load(self.path)
        return "since" in d and "past" not in d

    def past(self, log: Path, jobs: list[dict], sessions: int) -> dict:
        """The days before the clock began. Asked for once."""
        d = _load(self.path)
        try:
            with log.open(errors="replace") as fh:
                days = from_log(fh, jobs, sessions, d["since"])
        except OSError:
            days = {}
        return {k: days[k] for k in sorted(days)[-DAYS:]}

    def keep_past(self, days: dict) -> None:
        atomic_write(self.path, json.dumps(_load(self.path) | {"past": days}, indent=1))

    def table(self) -> dict:
        """{day: hours}, the clock's own and what the log gave for the time before it, together."""
        d, out = _load(self.path), {}
        for part, src in (("log", d.get("past") or {}), ("clock", d.get("days") or {})):
            for day, x in src.items():
                o = out.setdefault(day, {"watched_h": 0.0, "mac_idle_h": 0.0, "kaggle_idle_h": [], "from": []})
                o["from"].append(part)
                for k in ("watched_h", "mac_idle_h"):
                    o[k] += x[k]
                a, b = o["kaggle_idle_h"], x["kaggle_idle_h"]
                o["kaggle_idle_h"] = [(a[i] if i < len(a) else 0.0) + (b[i] if i < len(b) else 0.0) for i in range(max(len(a), len(b)))]
        return {day: {"watched_h": round(o["watched_h"], 2), "mac_idle_h": round(o["mac_idle_h"], 2),
                      "kaggle_idle_h": [round(x, 2) for x in o["kaggle_idle_h"]], "from": " and ".join(o["from"])} for day, o in sorted(out.items())[-DAYS:]}


BEAT = re.compile(r"\[queue (\S+)\] heartbeat: running (.*?); started now ")


def from_log(lines: Iterable[str], jobs: list[dict], sessions: int, until: float) -> dict:
    by_id = {j["id"]: j for j in jobs}
    parts = []                                # when each Kaggle part ran, as far as the queue still knows
    for j in jobs:
        if job_resource(j) == KAGGLE_CPU:
            for e in shards(j):
                a, b = stamp(e.get("pushed_utc")), stamp(e.get("collected_utc")) or stamp(j.get("finished_utc"))
                if a:
                    parts.append((a, b or until))
    days: dict = {}
    last = None
    for ln in lines:
        m = BEAT.match(ln)
        at = stamp(m[1]) if m else None
        if at is None or at > until:
            continue
        if last and 0 < at - last[0] <= BEAT_GAP_S:
            t0 = last[0]
            ids = [] if last[1] == "nothing" else last[1].split(", ")
            mac = any(i not in by_id or job_resource(by_id[i]) in MAC for i in ids)          # a job since removed counts as work
            add(days, at, at - t0, mac, min(sessions, sum(a <= t0 < b for a, b in parts)), sessions)
        last = (at, m[2])
    return days


# ---- the forecast --------------------------------------------------------------------------------------------------------
class Times:
    """How long jobs take, as a share of their limit: like the last ones with the same script, else like all recent ones."""

    def __init__(self, jobs: list[dict]):
        self.by_script: dict[str, float] = {}
        mac, kag = [], []
        for j in sorted((j for j in jobs if j.get("status") == "done"), key=lambda j: str(j.get("finished_utc"))):
            if job_resource(j) in KAGGLE:
                cap = float((j.get("kaggle") or {}).get("hours") or 0)
                for e in shards(j):
                    a, b = stamp(e.get("pushed_utc")), stamp(e.get("collected_utc"))
                    if a and b and cap:
                        kag.append(min(1.2, (b - a) / 3600 / cap))
            elif j.get("wall_s") and j.get("wall_cap_h"):
                share = min(1.0, float(j["wall_s"]) / 3600 / float(j["wall_cap_h"]))
                mac.append(share)
                self.by_script[self.key(j)] = share
        self.mac = statistics.median(mac[-30:]) if mac else 0.5
        self.kaggle = statistics.median(kag[-60:]) if kag else 0.9

    @staticmethod
    def key(j: dict) -> str:
        return " ".join(map(str, (j.get("run") or j.get("command") or [j["id"]])[:3]))

    def hours(self, j: dict) -> float:
        if job_resource(j) in KAGGLE:
            return max(0.05, float((j.get("kaggle") or {}).get("hours") or 9) * self.kaggle)
        return max(0.01, float(j.get("wall_cap_h") or 8) * self.by_script.get(self.key(j), self.mac))


def _parts(j: dict) -> int:
    return max(1, int((j.get("kaggle") or {}).get("shards") or 1))


def _by_itself(jobs: list[dict], stuck: dict[str, str], now: float) -> dict[str, tuple[set[str], float]]:
    """{waiting job that will start without anybody: (what it waits for, not before)}."""
    by_id = {j["id"]: j for j in jobs}
    out: dict[str, tuple[set[str], float]] = {}
    for j in jobs:
        if j.get("status", "pending") != "pending" or j["id"] in stuck:
            continue
        when = j.get("approve_when") or {}
        if j.get("approved") or (when and not when.get("if_verdict")):
            deps = set(j.get("depends_on") or []) | (set() if j.get("approved") else set(when.get("after_job") or []))
            out[j["id"]] = (deps, now if j.get("approved") else stamp(when.get("not_before")) or now)
    while True:          # take out what waits for a job that needs somebody
        bad = [i for i, (deps, _) in out.items() if any(d not in out and by_id.get(d, {}).get("status") not in ("done", *ACTIVE_STATUSES) for d in deps)]
        if not bad:
            return out
        for i in bad:
            del out[i]


def forecast(jobs: list[dict], caps: Capacities, now: float, times: Times, stuck: dict[str, str]) -> dict[str, float | None]:
    """{"mac", "kaggle"}: hours until the Mac has nothing to run, and until a Kaggle CPU session has nothing. None: not within FAR_H."""
    auto = _by_itself(jobs, stuck, now)
    order = [j for j in jobs if j["id"] in auto]
    room = {"mac": float(caps.mac_cores), KAGGLE_CPU: caps.kaggle_cpu_sessions, KAGGLE_GPU: caps.kaggle_gpu_sessions}
    left = {j["id"]: _parts(j) if job_resource(j) in KAGGLE else 1 for j in order}         # parts still to start
    going: list[tuple[float, str, str, float]] = []            # end, job, pool, what it holds
    open_: dict[str, int] = {}

    def size(j: dict) -> tuple[str, float]:
        r = job_resource(j)
        if r in KAGGLE:
            return r, 1
        a = resolve_allocation(j, caps)
        if r not in MAC or isinstance(a, str):
            return "", 0.0
        return "mac", min(room["mac"], room["mac"] if a.exclusive else max(0.5, a.cores))

    def start(j: dict, t: float, hours: float) -> None:
        pool, n = size(j)
        going.append((t + hours * 3600, j["id"], pool, n))
        open_[j["id"]] = open_.get(j["id"], 0) + 1

    for j in jobs:
        if j.get("status") not in ACTIVE_STATUSES:
            continue
        h = times.hours(j)
        if job_resource(j) in KAGGLE:
            st = shards(j)
            for e in st:
                if e.get("state") in ("pushing", "running"):
                    start(j, now, max(0.1, h - (now - (stamp(e.get("pushed_utc")) or now)) / 3600))
            more = _parts(j) - len(st)
            if more > 0:
                order.insert(0, j)
                left[j["id"]] = more
                auto[j["id"]] = (set(), now)
            elif not open_.get(j["id"]):
                going.append((now + 360, j["id"], "", 0.0))          # only its files are still coming
                open_[j["id"]] = 1
        else:
            start(j, now, max(0.1, h - (now - (stamp(j.get("started_utc")) or now)) / 3600))
    done = {j["id"] for j in jobs if j.get("status") == "done"}
    dry: dict[str, float | None] = {"mac": None, "kaggle": None}
    t = now
    while True:
        for j in order:
            deps, first = auto[j["id"]]
            while left[j["id"]] and t >= first and deps <= done:
                pool, n = size(j)
                if pool and sum(x[3] for x in going if x[2] == pool) + n > room[pool] + 1e-9 and any(x[2] == pool for x in going):
                    break
                start(j, t, times.hours(j))
                left[j["id"]] -= 1
        for name, idle in (("mac", not any(x[2] == "mac" for x in going)), ("kaggle", sum(x[2] == KAGGLE_CPU for x in going) < room[KAGGLE_CPU])):
            if not idle and dry[name] is not None and t - dry[name] <= SOON_H * 3600:
                dry[name] = None
            elif idle and dry[name] is None:
                dry[name] = t
        ahead = [x[0] for x in going] + [auto[j["id"]][1] for j in order if left[j["id"]] and auto[j["id"]][1] > t]
        settled = all(x is not None and t - x > SOON_H * 3600 for x in dry.values())
        if not ahead or settled or min(ahead) - now > FAR_H * 3600:
            break
        t = min(ahead)
        for x in [x for x in going if x[0] <= t]:
            going.remove(x)
            open_[x[1]] -= 1
            if not open_[x[1]] and not left.get(x[1]):
                done.add(x[1])
    return {k: None if v is None else round((v - now) / 3600, 2) for k, v in dry.items()}


def stuck_now(jobs: list[dict], notes: Iterable[str], caps: Capacities) -> dict[str, str]:
    """Approved jobs that the planner won't start as they are, and why."""
    out = {}
    for n in notes:
        jid, _, why = n.partition(": ")
        if re.match(r"blocked: ", why) or "held until" in why or "it can never start" in why:
            out[jid] = why.removeprefix("blocked: ")
    for j in jobs:            # the notes don't look past what a job waits for
        if j.get("status", "pending") == "pending" and j.get("approved") and job_resource(j) in MAC:
            a = resolve_allocation(j, caps)
            why = a if isinstance(a, str) else peak_shortfall(j, a)
            if why:
                out.setdefault(j["id"], why)
    return out


def openers(jobs: list[dict], stuck: dict[str, str], now: float, times: Times, failed: Callable[[dict], str]) -> dict[str, list[dict]]:
    """For the Mac and Kaggle: the waiting jobs one act would set going, most work first: {"job", "needs", "jobs", "hours", "thread"}."""
    by_id = {j["id"]: j for j in jobs}
    auto = _by_itself(jobs, stuck, now)
    behind: dict[str, list[str]] = {}
    for j in jobs:
        if j.get("status", "pending") in ("pending", "skipped") and j["id"] not in auto:
            for d in j.get("depends_on") or []:
                behind.setdefault(d, []).append(j["id"])
    out: dict[str, list[dict]] = {"mac": [], "kaggle": []}
    for j in jobs:
        jid, st = j["id"], j.get("status", "pending")
        if any(by_id.get(d, {}).get("status") != "done" for d in j.get("depends_on") or []):
            continue
        if st == "pending" and jid in stuck:
            needs = f"a change on the Mac: {stuck[jid]}"
        elif st == "pending" and not j.get("approved") and jid not in auto:
            text = (j.get("waits_for") or {}).get("text")
            needs = ("its own thread to release it" if j.get("held_by_author") and not j.get("needs_approval") else
                     "approval on the Mac" + (f" ({'; '.join(j['needs_approval'])})" if j.get("needs_approval") else "")) + (f"; it waits for: {text}" if text else "")
        elif st == "failed" and not j.get("replaced_by") and now - (stamp(j.get("finished_utc")) or 0) < RECENT_H * 3600:
            needs = f"a repair: it failed ({failed(j)[:120]})"
        else:
            continue
        opens, todo = [], [jid]
        while todo:
            x = todo.pop()
            if x not in opens:
                opens.append(x)
                todo += behind.get(x, [])
        for name in out:
            mine = [by_id[x] for x in opens if (job_resource(by_id[x]) in MAC if name == "mac" else job_resource(by_id[x]) == KAGGLE_CPU)]
            if mine:
                h = sum(times.hours(x) * (_parts(x) if name == "kaggle" else 1) for x in mine)
                out[name].append({"job": jid, "needs": needs, "jobs": len(mine), "hours": round(h, 1), "thread": j.get("thread", "")})
    return {k: sorted(v, key=lambda x: -x["hours"])[:5] for k, v in out.items()}


WHAT = {"mac": "the Mac has", "kaggle": "at least one Kaggle CPU session has"}


def warning(name: str, hours: float, could: list[dict]) -> str:
    unit = "session-hours" if name == "kaggle" else "hours"
    head = f"{WHAT[name]} " + ("nothing to run" if hours < 0.05 else f"about {hours:.1f} hours of work left (an estimate)")
    if not could:
        return head + "; no waiting job could be set going by an approval or a repair, so it needs new jobs"
    return head + ". What would give it work: " + "; ".join(f"{x['job']} ({x['jobs']} jobs, about {x['hours']:g} {unit}) needs {x['needs']}" for x in could[:4])
