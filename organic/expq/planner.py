"""Planner: which jobs start now, and which get a reservation (exp 171 §2.3-2.6, §8).

Two things live here:
- `select_next_job`: the legacy serial runner's choice (first eligible pending job in file order), moved unchanged.
- `plan(state, now) -> Plan`: the packing scheduler's pure planner. Frozen signature; phase 1 (planner builder)
  implements it with simulated-clock tests. Contract in interfaces.py and INTERFACES.md.

Owner in phase 1: the planner builder.
"""
from __future__ import annotations

import calendar
import math
import re
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

from .interfaces import (AGENT, KAGGLE_CPU, KAGGLE_GPU, LOCAL_LIGHT, MAC_CPU, MAC_GPU, MAC_GPU_SIDE, MAC_NPU, MODAL_CPU,
                         MODAL_GPU, Allocation, Capacities, JobView, Plan, QueueState, Reservation, Start)
from .locks import active_lock_conflicts
from .store import deps_satisfied

EXCLUSIVE_RESOURCES = {"mac-gpu", "mac-cpu"}


def select_next_job(
    jobs: list[dict[str, Any]],
    locks_path: Path,
    run_unapproved: bool = False,
    only: tuple[str, ...] = (),
) -> tuple[dict[str, Any] | None, list[str]]:
    """Return the first eligible pending job and any lock-conflict messages encountered. With only, consider just
    the jobs whose id starts with one of those prefixes (a second runner for one experiment's cloud jobs leaves the
    other jobs to the main runner)."""
    by_id = {j["id"]: j for j in jobs}
    lock_notes: list[str] = []
    for j in jobs:
        if j.get("status", "pending") != "pending":
            continue
        if only and not j["id"].startswith(only):
            continue
        if not run_unapproved and not j.get("approved", False):
            continue
        if not deps_satisfied(j, by_id):
            continue
        exclusive = j.get("exclusive", j.get("resource", "mac-cpu") in EXCLUSIVE_RESOURCES)
        conflicts = active_lock_conflicts(locks_path, exclusive, j.get("scope_paths", ""))
        if conflicts:
            lock_notes.append(f"{j['id']}: {'; '.join(conflicts)}")
            continue
        return j, lock_notes
    return None, lock_notes




# =====================================================================================================================
# Packing planner (exp 171 §2.3-2.7, §8)
# =====================================================================================================================
# How it works. Every resource except Kaggle is a dimension of one capacity vector. Running jobs, foreign jobs, jobs
# started earlier in this plan and reservations are intervals [start, end) on a timeline, each holding a demand vector;
# a job ends at the latest at its wall cap (started + wall_cap_h), never at an estimate. A ready job starts now only
# if its demand fits at every point of [now, now + its wall cap): that is "fits now, and either ends before the
# reservation or leaves the reserved resources free" in one test. The first ready job of each resource family
# (Mac, light, Neural Engine, GPU side, Modal) that can't start is booked at the earliest time its demand fits, and
# that booking is added to the timeline so later jobs can't push it back (conservative backfill; no starvation).
# Kaggle is handed out by session: one shard per free session, in priority order, shared by all Kaggle jobs.

STRAGGLER_DEBOUNCE_S = 120.0   # live_procs must stay below the peak this long before cores go back to the pool
OVERRUN_GRACE_S = 60.0         # a job past its wall cap is assumed to hold its resources this much longer
_WHOLE = 1000                  # "mac" tokens: a whole-Mac job takes all of them, a packed job one

MAC_FAMILY = {MAC_CPU, MAC_GPU}
SIDE = {MAC_NPU, MAC_GPU_SIDE}
LOCAL = MAC_FAMILY | SIDE | {LOCAL_LIGHT, AGENT}
KAGGLE = {KAGGLE_CPU, KAGGLE_GPU}
MODAL = {MODAL_CPU, MODAL_GPU}

_DIM_WORDS = {
    "mac": "Mac CPU share", "cores": "cores", "mem": "GB of memory", "procs": "match processes",
    "light": "light slots", "agent": "agent (code job) slot", "npu": "Neural Engine slot", "gside": "GPU slot", "modal": "Modal slots",
}

Demand = dict  # dim -> amount


def _fmt_t(t: float) -> str:
    if math.isinf(t):
        return "an unknown time (a running job has no wall cap)"
    return time.strftime("%H:%M UTC", time.gmtime(t))


def _num(x: float) -> str:
    return f"{x:g}"


def _capacity(c: Capacities) -> Demand:
    return {"mac": _WHOLE, "cores": c.mac_cores, "mem": c.mac_mem_gb, "procs": c.match_procs,
            "light": c.light_slots, "npu": c.npu_slots, "gside": c.gpu_side_slots,
            "modal": c.modal_slots if c.modal_enabled else 0, "agent": c.agent_slots}


def _family(resource: str) -> str:
    if resource in MAC_FAMILY:
        return "mac"
    return {LOCAL_LIGHT: "light", AGENT: "agent", MAC_NPU: "npu", MAC_GPU_SIDE: "gpu-side"}.get(resource, resource)


def _wall_s(spec: Mapping[str, Any]) -> float:
    w = spec.get("wall_cap_h")
    try:
        return float(w) * 3600.0 if w is not None and float(w) > 0 else math.inf
    except (TypeError, ValueError):
        return math.inf


_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
              "ten": 10}
_PROC_RE = re.compile(r"(?<![\w.~])(\d+|one|two|three|four|five|six|seven|eight|nine|ten)(?:\s*-\s*(\d+))?"
                      r"\s+((?:[\w-]+\s+){0,2}?)(process(?:es)?|games?)\b", re.I)

DEFAULT_CORES = None     # a Mac CPU job that says nothing about its size gets the whole Mac (2026-12-14: the fixed share is
                         # usually 100% per experiment); `cores` = what a job can use
DEFAULT_GPU_CORES = 1.0  # a mac-gpu job that says nothing
DEFAULT_MEM_GB = 3.0     # per job, unless mem_gb is given
LIGHT_MEM_GB = 0.5       # local-light / agent jobs, unless mem_gb is given (counted since 2026-12-15)


def job_resource(spec: Mapping[str, Any]) -> str:
    """The job's resource: `kind: "code"` jobs always use `agent`; otherwise `resource`, default mac-cpu."""
    if spec.get("kind") == "code":
        return AGENT
    return str(spec.get("resource", MAC_CPU))


def is_timing(spec: Mapping[str, Any] | None) -> bool:
    """`timing_sensitive: true` (or its synonym `exclusive: true`) marks a Mac job that must run alone (timing
    benchmarks); light and side jobs wait for it too. Everything else packs (2026-12-14)."""
    if not spec or job_resource(spec) not in MAC_FAMILY:
        return False
    return spec.get("timing_sensitive") is True or spec.get("exclusive") is True


def parse_cpu_claim(claim: Any) -> tuple[int, bool] | None:
    """Process count from a free-text cpu_claim: "mac-cpu (4 cheap-search processes, nice 5)" -> (4, True). The bool
    says whether they are play-out match processes (the words mention search or match). A range "4-6" takes the top.
    "games" count as processes but not as match processes. None if no count is found."""
    if not isinstance(claim, str):
        return None
    m = _PROC_RE.search(claim)
    if not m:
        return None
    lo = m.group(1).lower()
    n = _NUM_WORDS.get(lo) or int(lo)
    if m.group(2):
        n = max(n, int(m.group(2)))
    words = (m.group(3) or "").lower()
    is_match = m.group(4).lower().startswith("process") and ("search" in words or "match" in words)
    return n, is_match


def resolve_allocation(spec: Mapping[str, Any], caps: Capacities = Capacities(), now: float = 0.0
                       ) -> Allocation | str:
    """The one place job sizes are defaulted (2026-12-14: pack in parallel by default). Returns the Allocation a
    pending job would get, or a plain reason it can never start.

    Mac (`mac-cpu`, `mac-gpu`):
    - `timing_sensitive: true` or `exclusive: true`: the whole Mac, alone (exclusive=True).
    - cores: `cores` if given; else a process count parsed from `cpu_claim` ("4 cheap-search processes" -> 4);
      else the whole Mac, caps.mac_cores (mac-gpu: 1). The top job in file order takes every core it can use and
      finishes sooner (2026-12-14); others run beside it only in the cores it leaves free and, by
      conservative backfill, only if they don't delay a job ahead of them. Give `cores` to jobs that can't use the
      whole Mac (single-threaded, a fixed process count, I/O bound).
    - match_procs: `match_procs` if given; else the parsed count when the claim names search/match processes; else 0.
    - mem_gb: `mem_gb` if given, else 3 GB.
    local-light: one light slot at light_cores_each cores. mac-npu / mac-gpu-side: one slot, no cores. Modal: one slot.
    Side, light and agent jobs also hold their mem_gb (side default 3 GB, light/agent 0.5 GB) against mac_mem_gb.
    """
    resource = job_resource(spec)
    jid = str(spec.get("id", ""))
    wall = _wall_s(spec)
    base = dict(job_id=jid, resource=resource, started_at=now, cap_end_at=None if math.isinf(wall) else now + wall)
    if resource in MAC_FAMILY:
        if is_timing(spec):
            return Allocation(cores=caps.mac_cores, mem_gb=caps.mac_mem_gb, match_procs=caps.match_procs,
                              exclusive=True, **base)
        parsed = parse_cpu_claim(spec.get("cpu_claim"))
        try:
            if spec.get("cores") is not None:
                cores = float(spec["cores"])
            elif parsed:
                cores = float(parsed[0])
            else:
                cores = DEFAULT_GPU_CORES if resource == MAC_GPU else float(caps.mac_cores)
            if spec.get("match_procs") is not None:
                procs = int(spec["match_procs"])
            else:
                procs = parsed[0] if parsed and parsed[1] else 0
            mem = float(spec["mem_gb"]) if spec.get("mem_gb") is not None else DEFAULT_MEM_GB
        except (TypeError, ValueError):
            return "has a cores, mem_gb or match_procs value that isn't a number"
        too_big = []
        if cores > caps.mac_cores:
            too_big.append(f"{_num(cores)} cores (the Mac has {_num(caps.mac_cores)})")
        if mem > caps.mac_mem_gb:
            too_big.append(f"{_num(mem)} GB (jobs get {_num(caps.mac_mem_gb)} GB)")
        if procs > caps.match_procs:
            too_big.append(f"{procs} match processes (at most {caps.match_procs})")
        if too_big:
            return "asks for more than the Mac has: " + ", ".join(too_big)
        return Allocation(cores=cores, mem_gb=mem, match_procs=procs, **base)
    def side_mem(default: float) -> float:
        try:
            return float(spec["mem_gb"]) if spec.get("mem_gb") is not None else default
        except (TypeError, ValueError):
            return default
    if resource == LOCAL_LIGHT:
        return Allocation(cores=caps.light_cores_each, slots=1, mem_gb=side_mem(LIGHT_MEM_GB), **base)
    if resource == AGENT:
        return Allocation(cores=caps.agent_cores_each, slots=1, mem_gb=side_mem(LIGHT_MEM_GB), **base)
    if resource in SIDE:
        mem = side_mem(DEFAULT_MEM_GB)
        if mem > caps.mac_mem_gb:
            return f"asks for more than the Mac has: {_num(mem)} GB (jobs get {_num(caps.mac_mem_gb)} GB)"
        return Allocation(slots=1, mem_gb=mem, **base)
    if resource in MODAL:
        return Allocation(slots=1, **base)
    return f"has an unknown resource '{resource}'"


PEAK_STEP_GB = 0.25       # the scheduler records a new observed_peak_gb only when it rises by this much


def peak_shortfall(spec: Mapping[str, Any], alloc: "Allocation") -> str | None:
    """Why a pending local job must not start: it books less memory (mem_gb) than the memory guard has seen it use
    (`observed_peak_gb`, written by the scheduler from memguard samples and by `exp_queue.py peaks --apply`).
    17 Dec: 191-confirm-mac, 181 and 201-s2 were all booked below what they used and killed by the guard. Timing /
    exclusive jobs hold the whole Mac and are never refused. Raise mem_gb (about 10% over the peak), or change the
    job so it uses less and `--unset observed_peak_gb`."""
    if alloc.exclusive or alloc.resource not in LOCAL:
        return None
    try:
        peak = float(spec.get("observed_peak_gb") or 0)
    except (TypeError, ValueError):
        return None
    if peak <= 0 or alloc.mem_gb >= peak:
        return None
    need = math.ceil(peak * 1.1 * 2) / 2
    when = f" at {spec['observed_peak_utc']}" if spec.get("observed_peak_utc") else ""
    return (f"books mem_gb {_num(alloc.mem_gb)} but the memory guard saw it use {_num(peak)} GB{when}; "
            f"set mem_gb >= {_num(need)} (or make it smaller and unset observed_peak_gb)")


def _gb(x: Any) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def _mac_demand(spec: Mapping[str, Any] | None, resource: str, caps: Capacities, whole: bool, cores: float,
                mem: float, procs: int) -> Demand:
    if whole:
        d: Demand = {"mac": _WHOLE}
    else:
        d = {"mac": 1, "cores": cores, "mem": mem, "procs": procs}
    if resource == MAC_GPU:
        d["gside"] = caps.gpu_side_slots     # the GPU is exclusive: no GPU side job beside a GPU job
    if is_timing(spec):
        d.update(mac=_WHOLE, light=caps.light_slots, npu=caps.npu_slots, gside=caps.gpu_side_slots)
    return d


def beside_timing(spec: Mapping[str, Any] | None, alloc: Allocation) -> bool:
    """`beside_timing: true` on a local-light job of at most TINY_MEM_GB: a program that only watches a cloud machine
    (a call or two a minute, as the scheduler itself does for Kaggle). It may run beside timing jobs and holds no light
    slot, so a watch of many hours doesn't hold back every job that needs the whole Mac. Never for work done here."""
    return bool(spec) and spec.get("beside_timing") is True and alloc.resource == LOCAL_LIGHT and alloc.mem_gb <= TINY_MEM_GB


def _demand_of(alloc: Allocation, spec: Mapping[str, Any] | None, caps: Capacities) -> Demand:
    r = alloc.resource
    if r in MAC_FAMILY:
        return _mac_demand(spec, r, caps, alloc.exclusive, alloc.cores, alloc.mem_gb, alloc.match_procs)
    # Side, light and agent jobs share the Mac's memory: their mem_gb counts against mac_mem_gb like any Mac job's
    # (2026-12-15 panic post-mortem: a mac-gpu-side distill declared 6 GB, used 11 GB, and none of it was counted).
    mem = {"mem": alloc.mem_gb} if alloc.mem_gb > 0 else {}
    if r == LOCAL_LIGHT:
        if beside_timing(spec, alloc):
            return mem
        n = max(1, alloc.slots)
        return {"light": n, "cores": caps.light_cores_each * n, **mem}
    if r == AGENT:
        n = max(1, alloc.slots)
        return {"agent": n, "cores": caps.agent_cores_each * n, **mem}
    if r == MAC_NPU:
        return {"npu": max(1, alloc.slots), **mem}
    if r == MAC_GPU_SIDE:
        return {"gside": max(1, alloc.slots), **mem}
    if r in MODAL:
        return {"modal": max(1, alloc.slots)}
    return {}


def straggler_release(alloc: Allocation, spec: Mapping[str, Any] | None, now: float) -> tuple[float, int, int]:
    """(cores, match processes, processes) a shrinking job hands back: (peak - live) x cores_per_proc, only once the
    peak was observed (at least the declared process count, when declared) and live has stayed below it for the
    debounce. Never more than the job holds."""
    if not spec or not spec.get("shrinks") or alloc.exclusive:
        return 0.0, 0, 0
    try:
        cpp = float(spec.get("cores_per_proc") or 0)
    except (TypeError, ValueError):
        return 0.0, 0, 0
    live, peak, since = alloc.live_procs, alloc.peak_procs, alloc.procs_low_since
    if cpp <= 0 or live is None or peak is None or since is None or live >= peak:
        return 0.0, 0, 0
    declared = spec.get("procs", spec.get("match_procs"))
    if declared and peak < int(declared):
        return 0.0, 0, 0                      # still ramping up: the peak hasn't been reached yet
    if now - since < STRAGGLER_DEBOUNCE_S:
        return 0.0, 0, 0
    gone = peak - max(live, 0)
    cores = min(gone * cpp, alloc.cores)
    procs = min(gone, alloc.match_procs)
    return cores, procs, gone


def _held(alloc: Allocation, spec: Mapping[str, Any] | None, caps: Capacities, now: float) -> Demand:
    """What a running (ours or foreign) local/Modal allocation holds now. A Mac allocation with no cores and no memory
    (a foreign job that declared nothing, or a whole-Mac LOCKS.tsv claim) holds the whole Mac (live safety)."""
    if alloc.memory_only:
        return {"mem": alloc.mem_gb}
    if alloc.resource in MAC_FAMILY:
        if alloc.exclusive or (alloc.cores <= 0 and alloc.mem_gb <= 0):
            return _mac_demand(spec, alloc.resource, caps, True, 0, 0, 0)
        cores, procs, _ = straggler_release(alloc, spec, now)
        return _mac_demand(spec, alloc.resource, caps, False, alloc.cores - cores, alloc.mem_gb,
                           alloc.match_procs - procs)
    return _demand_of(alloc, spec, caps)


class _Timeline:
    """Intervals [start, end) holding demand vectors, against a fixed capacity."""

    def __init__(self, cap: Demand, now: float):
        self.cap = cap
        self.now = now
        self.items: list[tuple[float, float, Demand, str, str]] = []   # start, end, demand, job id, kind

    def add(self, start: float, end: float, d: Demand, jid: str, kind: str) -> None:
        if d:
            self.items.append((start, end, d, jid, kind))

    def free_at(self, t: float) -> Demand:
        free = dict(self.cap)
        for s, e, d, _, _ in self.items:
            if s <= t < e:
                for k, v in d.items():
                    free[k] = free.get(k, 0) - v
        return free

    def holders_at(self, t: float, dims: Iterable[str]) -> list[tuple[str, str]]:
        dims = set(dims)
        out = []
        for s, e, d, jid, kind in self.items:
            if s <= t < e and dims & {k for k, v in d.items() if v}:
                if (jid, kind) not in out:
                    out.append((jid, kind))
        return out

    @staticmethod
    def short(free: Demand, d: Demand) -> list[str]:
        return [k for k, v in d.items() if v > 0 and free.get(k, 0) + 1e-9 < v]

    def fits(self, t: float, dur: float, d: Demand) -> tuple[bool, float]:
        """Does d fit at every point of [t, t+dur)? Returns (ok, first time it fails)."""
        end = t + dur
        points = [t] + sorted(s for s, _, _, _, _ in self.items if t < s < end)
        for p in points:
            if self.short(self.free_at(p), d):
                return False, p
        return True, t

    def earliest(self, d: Demand, dur: float) -> float:
        cands = sorted({self.now} | {e for _, e, _, _, _ in self.items if self.now < e < math.inf})
        for t in cands:
            if self.fits(t, dur, d)[0]:
                return t
        return math.inf


def _merged(j: JobView) -> dict[str, Any]:
    d = dict(j.spec)
    d.update(j.runtime)
    d["id"] = j.id
    return d


def _dep_reason(job: dict[str, Any], by_id: Mapping[str, dict[str, Any]]) -> str | None:
    for dep_id in job.get("depends_on", []) or []:
        dep = by_id.get(dep_id)
        if dep is None:
            return f"depends on {dep_id}, which isn't in the queue"
        st = dep.get("status", "pending")
        if st in ("failed", "skipped", "disabled"):
            return f"depends on {dep_id}, which is {st}; this job will be skipped"
        if st != "done":
            return f"waiting for {dep_id} to finish (it is {st})"
        gr = dep.get("gate_result")
        if gr is not None and not gr.get("passed", True):
            return f"{dep_id} finished but its gate did not pass"
    return None


def _shard_count(spec: Mapping[str, Any]) -> int:
    try:
        return max(1, int((spec.get("kaggle") or {}).get("shards", 1)))
    except (TypeError, ValueError):
        return 1


def pushed_shards(shards_state: Any) -> set[int] | None:
    """Shard indices already handed out (any state other than pending), from the runtime field `shards_state`.
    Accepts {"<i>": state} or {"shards": {...}} or [{"index": i, "state": ...}] where state is a string or a dict with
    "state"/"status". None = no shard state recorded."""
    if shards_state is None:
        return None
    if isinstance(shards_state, Mapping) and isinstance(shards_state.get("shards"), (Mapping, list)):
        shards_state = shards_state["shards"]
    items: list[tuple[Any, Any]] = []
    if isinstance(shards_state, Mapping):
        items = list(shards_state.items())
    elif isinstance(shards_state, list):
        for n, e in enumerate(shards_state):
            if isinstance(e, Mapping):
                items.append((e.get("index", e.get("shard", n)), e))
            else:
                items.append((n, e))
    out = set()
    for k, v in items:
        st = v.get("state", v.get("status")) if isinstance(v, Mapping) else v
        if st in (None, "", "pending"):
            continue
        try:
            out.add(int(k))
        except (TypeError, ValueError):
            continue
    return out


def _vm_block(state: QueueState, spec: Mapping[str, Any]) -> str | None:
    """needs_no_vm: a big trainer that only fits while the Claude app's device VM (~4 GB) is gone or small
    (2026-12-20: 221's arms were shed twice each with the VM up). Fails closed when the VM isn't measured."""
    if not spec.get("needs_no_vm"):
        return None
    h = state.host
    cap = float(spec.get("no_vm_max_gb", h.no_vm_max_gb))
    if h.vm_gb is None:
        return "needs_no_vm: device VM not measured (memory guard off?); held"
    if h.vm_gb > cap:
        return f"needs_no_vm: waits for the device VM to stop ({h.vm_gb:.1f} GB > {cap:g} GB)"
    return None


def _host_block(state: QueueState) -> str | None:
    h = state.host
    if h.guard_block:
        return h.guard_block
    if h.mem_pressure in ("warn", "critical"):
        return f"memory pressure is '{h.mem_pressure}': no new Mac jobs until it is back to normal"
    if h.thermal in ("serious", "critical"):
        return f"the Mac is running hot (thermal '{h.thermal}'): no new Mac jobs until it cools"
    return None


TINY_MEM_GB = 0.5   # control-plane jobs (launchers, uploads, collectors) this small pass a warn-level memory hold


def _tiny_passes(state: QueueState, resource: str, spec: Mapping[str, Any]) -> bool:
    """A local-light job declaring <= TINY_MEM_GB may start under a warn-level hold (2026-12-15: the guard held the
    Colab launcher and upload jobs for an hour), never under critical pressure, a shed, a swap or disk limit or heat."""
    if resource != LOCAL_LIGHT:
        return False
    try:
        mem = float(spec.get("mem_gb")) if spec.get("mem_gb") is not None else LIGHT_MEM_GB
    except (TypeError, ValueError):
        return False
    if mem > TINY_MEM_GB:
        return False
    h = state.host
    if h.mem_pressure == "critical" or h.thermal in ("serious", "critical"):
        return False
    g = h.guard_block or ""
    if g and not g.startswith("memory guard (hold)"):
        return False                           # shed, or anything else the guard says
    if "swap used" in g or "free disk" in g:
        return False
    return True


def _side_block(state: QueueState) -> str | None:
    h = state.host
    if h.swapouts_rising:
        return "swap-outs are rising: side jobs wait (AGENTS.md side-job guard)"
    if h.cpu_speed_limited:
        return "the CPU speed is limited: side jobs wait (AGENTS.md side-job guard)"
    return None


def _holder_words(holders: list[tuple[str, str]], by_id: Mapping[str, dict[str, Any]]) -> str:
    words = []
    for jid, kind in holders:
        if kind == "reserved":
            words.append(f"booked for {jid}")
        else:
            spec = by_id.get(jid)
            tags = (["runs alone"] if spec and is_timing(spec) else []) + \
                (["another runner or lock"] if kind == "foreign" else [])
            words.append(f"{jid} ({'; '.join(tags)})" if tags else jid)
    return ", ".join(words) if words else "nothing known"


def gave_way(spec: Mapping[str, Any], now: float) -> bool:
    """A job with give_way_min that has been ready that long and not started keeps no booking: it starts when it fits."""
    try:
        since = calendar.timegm(time.strptime(spec["ready_since"], "%Y-%m-%dT%H:%M:%SZ"))
        return now - since >= float(spec["give_way_min"]) * 60
    except (KeyError, TypeError, ValueError):
        return False


def plan(state: QueueState, now: float) -> Plan:
    """Pure planner: given the queue state and the time (epoch seconds), return the jobs (or Kaggle shards) to start
    now, the reservations held for blocked jobs, and a plain-words note for every held job. No I/O, no clock reads,
    no randomness; job specs are read from `state` on every call.

    Rules (exp 171 §2.3-2.7 and §8; INTERFACES.md):
    - Pending jobs in file order; optional numeric `priority` (higher first) reorders only among ready jobs. Ready =
      pending, approved (or run_unapproved), passes `only`, deps done with passing gates, no `blocked` reasons, not
      draining.
    - Mac (`mac-cpu`, `mac-gpu`): jobs pack by default, sized by `resolve_allocation` (cores / cpu_claim process
      count / 2 cores; 3 GB) within Capacities.mac_cores / mac_mem_gb / match_procs. `timing_sensitive: true` (or
      `exclusive: true`) runs alone, and light and side jobs also wait for it. `mac-gpu` also holds the GPU.
    - `agent` (`kind: "code"`): agent_slots slots at agent_cores_each cores; with 0 slots (default) only noted.
    - `local-light`: light_slots slots at light_cores_each cores each (a cloud watcher with `beside_timing: true`
      holds neither and runs beside timing jobs); `mac-npu` / `mac-gpu-side`: one slot each, no CPU claim.
    - Kaggle: sessions shared by all Kaggle jobs, one shard per free session; running jobs' remaining shards first.
    - Modal: only when Capacities.modal_enabled, and only with approved_cost_usd >= cost_cap_usd.
    - Foreign allocations hold their resources (a foreign Mac allocation with no cores or memory = whole Mac).
    - Conservative backfill on wall caps; straggler release after the peak and STRAGGLER_DEBOUNCE_S.
    - No new Mac starts (any local resource) under memory pressure warn/critical or thermal serious/critical.
    """
    caps = state.capacities
    views = {j.id: j for j in state.jobs}
    by_id = {j.id: _merged(j) for j in state.jobs}
    notes: list[str] = []
    starts: list[Start] = []
    reservations: list[Reservation] = []
    tl = _Timeline(_capacity(caps), now)

    # --- what is held now -------------------------------------------------------------------------------------
    kaggle_held = {KAGGLE_CPU: 0, KAGGLE_GPU: 0}
    kaggle_holders: dict[str, list[str]] = {KAGGLE_CPU: [], KAGGLE_GPU: []}
    for alloc in tuple(state.running) + tuple(state.foreign):
        foreign = alloc.foreign or alloc in state.foreign
        spec = by_id.get(alloc.job_id)
        if alloc.resource in KAGGLE:
            n = alloc.slots
            # Unknown size: a foreign job, or one without a shard record, is assumed to hold one session per shard.
            # Our own job really holds 0 between shards; counting that as full blocked every Kaggle CPU start from
            # 20:52 UTC on 21 Dec 2026.
            if n <= 0 and (foreign or pushed_shards((spec or {}).get("shards_state")) is None):
                total = caps.kaggle_cpu_sessions if alloc.resource == KAGGLE_CPU else caps.kaggle_gpu_sessions
                n = min(_shard_count(spec or {}), total)
            kaggle_held[alloc.resource] += n
            kaggle_holders[alloc.resource].append(alloc.job_id)
            continue
        d = _held(alloc, spec, caps, now)
        cap_end = alloc.cap_end_at
        if cap_end is None and spec and alloc.started_at > 0 and not math.isinf(_wall_s(spec)):
            cap_end = alloc.started_at + _wall_s(spec)     # e.g. a foreign job: its own wall cap from its spec
        if cap_end is None:
            end = math.inf
        else:
            end = max(cap_end, now + OVERRUN_GRACE_S) if cap_end <= now else cap_end
        tl.add(-math.inf, end, d, alloc.job_id, "foreign" if foreign else "running")
        if not foreign:
            freed_cores, _, gone = straggler_release(alloc, spec, now)
            if freed_cores:
                notes.append(f"{alloc.job_id}: {gone} of its {alloc.peak_procs} worker processes have finished; "
                             f"{_num(freed_cores)} cores handed back for other jobs")

    if state.draining:
        notes.append("draining: no new jobs start; running jobs finish (Kaggle jobs already started still get "
                     "their remaining shards)")
    host_block = _host_block(state)
    side_block = _side_block(state)

    # --- which jobs are ready --------------------------------------------------------------------------------------
    ready: list[JobView] = []
    for j in state.jobs:
        job = by_id[j.id]
        st = j.status
        resource = job_resource(job)
        if st == "running" and resource in KAGGLE and job.get("attempt_id"):
            if state.only and not j.id.startswith(tuple(state.only)):
                continue
            pushed = pushed_shards(job.get("shards_state"))
            if pushed is not None and len(pushed) < _shard_count(job):
                ready.append(j)
            continue
        if st != "pending":
            continue
        if state.only and not j.id.startswith(tuple(state.only)):
            notes.append(f"{j.id}: left to another runner (this one only runs {', '.join(state.only)}*)")
            continue
        if not state.run_unapproved and not job.get("approved", False):
            notes.append(f"{j.id}: not approved yet")
            continue
        reason = _dep_reason(job, by_id)
        if reason:
            notes.append(f"{j.id}: {reason}")
            continue
        if j.blocked:
            notes.append(f"{j.id}: blocked: {'; '.join(j.blocked)}")
            continue
        if state.draining:
            notes.append(f"{j.id}: ready, but the queue is draining")
            continue
        ready.append(j)

    def prio(j: JobView) -> tuple[float, int]:
        p = j.spec.get("priority")
        try:
            return (-float(p) if p is not None else 0.0, j.order)
        except (TypeError, ValueError):
            return (0.0, j.order)

    ready.sort(key=prio)

    # --- hand out resources in priority order ---------------------------------------------------------------------
    booked: dict[str, str] = {}     # family -> job id holding that family's reservation
    for j in ready:
        job = by_id[j.id]
        spec = j.spec
        resource = job_resource(job)

        if resource in KAGGLE:
            total = caps.kaggle_cpu_sessions if resource == KAGGLE_CPU else caps.kaggle_gpu_sessions
            free = total - kaggle_held[resource]
            pushed = pushed_shards(job.get("shards_state")) if j.status == "running" else set()
            todo = [i for i in range(_shard_count(job)) if i not in (pushed or set())]
            n = max(0, min(free, len(todo)))
            kind = "CPU" if resource == KAGGLE_CPU else "GPU"
            if n:
                wall = _wall_s(spec)
                starts.append(Start(j.id, Allocation(
                    job_id=j.id, resource=resource, slots=n, started_at=now,
                    cap_end_at=None if math.isinf(wall) else now + wall), shards=tuple(todo[:n])))
                kaggle_held[resource] += n
                kaggle_holders[resource].append(j.id)
            if len(todo) > n:
                who = ", ".join(dict.fromkeys(kaggle_holders[resource])) or "nothing known"
                notes.append(f"{j.id}: {len(todo) - n} of {len(todo)} shards wait for a free Kaggle {kind} session "
                             f"(all {total} in use: {who})")
            continue

        if resource in MODAL:
            if not caps.modal_enabled or caps.modal_slots <= 0:
                notes.append(f"{j.id}: Modal is switched off in the queue for now; not started")
                continue
            cap_usd, ok_usd = spec.get("cost_cap_usd"), spec.get("approved_cost_usd")
            try:
                approved = cap_usd is not None and ok_usd is not None and float(ok_usd) >= float(cap_usd) > 0
            except (TypeError, ValueError):
                approved = False
            if not approved:
                notes.append(f"{j.id}: paid Modal job refused: needs a cost cap (cost_cap_usd, now {cap_usd}) and "
                             f"approval of at least that much (approved_cost_usd, now {ok_usd})")
                continue

        if resource == AGENT and caps.agent_slots <= 0:
            notes.append(f"{j.id}: code job: run by hand until phase 2")
            continue

        if resource in LOCAL:
            vm = _vm_block(state, spec)
            if vm:
                notes.append(f"{j.id}: {vm}")
                continue
            if host_block and not _tiny_passes(state, resource, spec):
                notes.append(f"{j.id}: {host_block}")
                continue
            if resource in SIDE and side_block:
                notes.append(f"{j.id}: {side_block}")
                continue

        alloc = resolve_allocation(dict(spec, id=j.id), caps, now)
        if isinstance(alloc, str):
            notes.append(f"{j.id}: {alloc}; it can never start as written")
            continue
        short = peak_shortfall(spec, alloc)
        if short:
            notes.append(f"{j.id}: {short}; held until then")
            continue
        idle = sum(a.mem_gb for a in state.foreign if a.memory_only)
        if idle and resource in MAC_FAMILY and alloc.exclusive:
            # a timing job's demand carries no memory figure, so what an idle server holds is checked here
            need = max(_gb(spec.get("mem_gb")), _gb(spec.get("observed_peak_gb")))
            if need and need + idle > caps.mac_mem_gb:
                notes.append(f"{j.id}: needs {_num(need)} GB beside the {idle:.1f} GB of an idle Battlesphere server, "
                             f"over the Mac's {_num(caps.mac_mem_gb)} GB; held until it is stopped")
                continue
        demand = _demand_of(alloc, spec, caps)
        dur = _wall_s(spec)
        ok, fail_t = tl.fits(now, dur, demand)
        if ok:
            starts.append(Start(j.id, alloc))
            tl.add(now, now + dur, demand, j.id, "started")
            continue

        # held: explain, and book the first held job of each family
        free_now = tl.free_at(now)
        short_now = tl.short(free_now, demand)
        if short_now:
            holders = tl.holders_at(now, short_now)
            if "mac" in short_now:
                what = ("the whole Mac" if demand.get("mac") == _WHOLE
                        else "a share of the Mac, but the whole Mac is taken")
            else:
                what = ", ".join(f"{_num(demand[k])} {_DIM_WORDS[k]} (free: {_num(max(free_now.get(k, 0), 0))})"
                                 for k in short_now)
            why = f"needs {what}; in use by {_holder_words(holders, by_id)}"
        else:
            holders = tl.holders_at(fail_t, tl.short(tl.free_at(fail_t), demand))
            cap = "no wall cap" if math.isinf(dur) else f"its wall cap ({_num(dur / 3600)} h)"
            why = (f"fits now, but with {cap} it would still hold resources at {_fmt_t(fail_t)}, when they are "
                   f"{_holder_words(holders, by_id)}")
        fam = _family(resource)
        if gave_way(job, now):          # the merged job: ready_since is a runtime field
            notes.append(f"{j.id}: {why}; not started in {_num(spec['give_way_min'])} min, so it holds no place: later jobs go ahead")
        elif fam not in booked:
            at = tl.earliest(demand, dur)
            booked[fam] = j.id
            if not math.isinf(at):
                tl.add(at, at + dur, demand, j.id, "reserved")
                reservations.append(Reservation(
                    job_id=j.id, resource=resource, at=at, cores=alloc.cores, mem_gb=alloc.mem_gb,
                    match_procs=alloc.match_procs, slots=alloc.slots))
            notes.append(f"{j.id}: {why}; next in line, booked to start by {_fmt_t(at)}")
        else:
            notes.append(f"{j.id}: {why}; queued behind {booked[fam]}")

    return Plan(starts=tuple(starts), reservations=tuple(reservations), notes=tuple(notes))
