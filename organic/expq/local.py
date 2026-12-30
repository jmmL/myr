"""Local (Mac) process execution: start a job's command in its own session, watch it, stop it (exp 137).

Today this holds the legacy serial runner's process loop, moved unchanged out of execute_job: wall cap, stall
watchdog, LOCKS.tsv heartbeat, SIGTERM/SIGINT handling. Phase 1 (local-executor builder) adds LocalAdapter
(interfaces.Adapter): rc wrapper writing the exit code to a file, pid/pgid + start-time identity, adoption after a
scheduler restart, CPU-cap enforcement over the process group, side-slot guard, and the foreign-job rule.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .gates import evaluate_gate
from .interfaces import Adapter, AdoptResult, Allocation, CollectResult, HostState, PollResult, StartResult
from .locks import LockHandle, claim_text
from .store import (ROOT, display_path, atomic_write, cascade_skips, file_lock, guard_test_path, in_test_mode, is_live_path,
                    is_foreign, resolve_path, utc_now)


def terminate_process_group(proc: subprocess.Popen, grace_s: float = 10.0) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.time() + grace_s
    while time.time() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.1)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def newest_mtime(paths: list[Path]) -> float | None:
    best: float | None = None
    for p in paths:
        if not p.exists():
            continue
        if p.is_file():
            m = p.stat().st_mtime
            best = m if best is None or m > best else best
        else:
            for dirpath, _, files in os.walk(p):
                for f in files:
                    try:
                        m = os.stat(os.path.join(dirpath, f)).st_mtime
                    except OSError:
                        continue
                    best = m if best is None or m > best else best
    return best


LOG_SUFFIXES = (".log", ".rc", ".proc.json", ".out", ".err")
OUTPUT_FLAGS = ("--out", "--out-dir", "--outdir", "--output", "--run", "--run-dir")


def newest_mtime_flat(d: Path, skip_suffixes: tuple[str, ...] = LOG_SUFFIXES) -> float | None:
    """Newest mtime among the files directly in d, ignoring other jobs' logs (*.log, *.rc, *.proc.json, ...)."""
    best: float | None = None
    try:
        entries = list(os.scandir(d))
    except OSError:
        return None
    for e in entries:
        if not e.name.endswith(skip_suffixes) and not e.name.startswith("."):
            try:
                if e.is_file():
                    m = e.stat().st_mtime
                    best = m if best is None or m > best else best
            except OSError:
                continue
    return best


def output_watch_paths(job: dict[str, Any], root: Path = ROOT) -> list[Path]:
    """Outputs the stall watchdog counts as activity besides the log (exp 171; 168-control was a false stall: it
    wrote games to a file beside its log while its log stayed silent). Declared `watch_paths` and `outputs`, plus
    the path after an output flag in the command (--out, --out-dir, --run, ...)."""
    paths = [resolve_path(x, root) for x in list(job.get("watch_paths") or []) + list(job.get("outputs") or [])]
    cmd = job.get("command") or []
    if isinstance(cmd, list):
        for i, a in enumerate(cmd):
            if isinstance(a, str) and a in OUTPUT_FLAGS and i + 1 < len(cmd) and isinstance(cmd[i + 1], str):
                paths.append(resolve_path(cmd[i + 1], root))
            elif isinstance(a, str) and a.split("=", 1)[0] in OUTPUT_FLAGS and "=" in a:
                paths.append(resolve_path(a.split("=", 1)[1], root))
    return paths


def build_command(job: dict[str, Any], root: Path = ROOT) -> list[str]:
    """The argv a local job runs: its command (a string runs under bash -c), wrapped in run_logged.sh when
    use_run_logged is set."""
    raw_cmd = job["command"]
    if isinstance(raw_cmd, str):
        cmd = ["bash", "-c", raw_cmd]
    else:
        cmd = [str(x) for x in raw_cmd]
    if job.get("use_run_logged", False):
        cmd = ["bash", str(root / "experiments" / "run_logged.sh"), job.get("exp_id", ""),
               job.get("stage", job["id"]), "--", *cmd]
    return cmd


def run_local_process(
    job: dict[str, Any],
    log_path: Path,
    watch_paths: list[Path],
    t_start: float,
    poll_s: float,
    wall_cap_h: float,
    stall_min: float,
    heartbeat_s: float,
    lock_handle: LockHandle | None,
    root: Path = ROOT,
) -> tuple[int, str]:
    """Run one local job to the end in the foreground (the legacy serial runner's loop). Returns (rc, reason):
    reason is "ok", "exit_<rc>", "wall_cap" (rc 124), "stalled" (rc 125) or "interrupted" (rc 130)."""
    rc = 1
    reason = "unknown"
    interrupted = False
    cmd = build_command(job, root)

    env = os.environ.copy()
    env.setdefault("GOCACHE", os.path.abspath(root / GO_CACHE))
    env.update(job_queue_env(job))
    for k, v in job.get("env", {}).items():
        env[str(k)] = str(v)

    cwd = str(resolve_path(job["cwd"], root)) if job.get("cwd") else str(root)
    with log_path.open("a") as lf:
        lf.write(f"\n=== [{utc_now()}] queue.py start {job['id']}: {' '.join(cmd)} ===\n")
        lf.flush()
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdout=lf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        last_hb = t_start
        last_activity = t_start
        wall_cap_s = wall_cap_h * 3600.0
        stall_s = stall_min * 60.0

        def _handle_sig(signum, _frame):
            nonlocal interrupted
            interrupted = True
            terminate_process_group(proc, grace_s=5.0)

        old_term = signal.signal(signal.SIGTERM, _handle_sig)
        old_int = signal.signal(signal.SIGINT, _handle_sig)
        try:
            while True:
                code = proc.poll()
                if code is not None:
                    rc = code
                    reason = "ok" if rc == 0 else f"exit_{rc}"
                    break
                now = time.time()
                if interrupted:
                    rc = 130
                    reason = "interrupted"
                    break
                if wall_cap_s > 0 and (now - t_start) >= wall_cap_s:
                    lf.write(f"\n=== [{utc_now()}] queue.py wall_cap ({wall_cap_h} h) reached ===\n")
                    lf.flush()
                    terminate_process_group(proc)
                    rc = 124
                    reason = "wall_cap"
                    break
                mt = newest_mtime(watch_paths)
                if mt is not None and mt > last_activity:
                    last_activity = mt
                if stall_s > 0 and (now - last_activity) >= stall_s:
                    lf.write(f"\n=== [{utc_now()}] queue.py stall watchdog ({stall_min} min idle) ===\n")
                    lf.flush()
                    terminate_process_group(proc)
                    rc = 125
                    reason = "stalled"
                    break
                if lock_handle and (now - last_hb) >= heartbeat_s:
                    lock_handle.heartbeat(f"running {round((now - t_start) / 60, 1)}m")
                    last_hb = now
                time.sleep(poll_s)
        finally:
            signal.signal(signal.SIGTERM, old_term)
            signal.signal(signal.SIGINT, old_int)
    return rc, reason


# =====================================================================================================================
# Packing scheduler (exp 171): LocalAdapter, host sampling and the side-job guard, needs-writeup flagging
# =====================================================================================================================
MAC_CPU_RESOURCES = frozenset({"mac-cpu", "mac-gpu"})
SIDE_RESOURCES = frozenset({"mac-npu", "mac-gpu-side"})
LIGHT_RESOURCES = frozenset({"local-light"})

# Runtime fields the LocalAdapter adds beyond pid/pgid. They must be in store.RUNTIME_FIELDS (see
# interfaces.LOCAL_RUNTIME_FIELDS); the sidecar file next to the log holds them too, so adoption works either way.
from .interfaces import LOCAL_RUNTIME_FIELDS  # noqa: E402,F401  (must be in store.RUNTIME_FIELDS)

# Exit codes the queue reports for a job it stopped (legacy: 124 wall cap, 125 stall, 130 interrupted).
STOP_RC = {"wall_cap": 124, "stalled": 125, "cpu_cap": 126, "side_guard": 127, "interrupted": 130, "killed": 137}

# The wrapper runs the job's command in the foreground and writes "<rc> <attempt_id>" to the rc file next to the log,
# so the exit code of an adopted job is known after a scheduler restart. It traps TERM/INT so that when the process
# group is signalled it outlives the command long enough to record its exit code (SIGKILL leaves no rc file).
RC_WRAPPER = (
    'rcf=$1; att=$2; shift 2\n'
    "trap 'stopping=1' TERM INT\n"
    '"$@"\n'
    'rc=$?\n'
    'printf "%s %s\\n" "$rc" "$att" > "$rcf.tmp" && mv -f "$rcf.tmp" "$rcf"\n'
    'exit "$rc"\n'
)


# ---------------------------------------------------------------------------------------------------------------------
# Process table (macOS / BSD ps; stdlib only)
# ---------------------------------------------------------------------------------------------------------------------
@dataclass
class ProcRow:
    pid: int
    ppid: int
    pgid: int
    stat: str
    cpu_s: float
    lstart: str
    command: str

    @property
    def zombie(self) -> bool:
        return self.stat.startswith("Z")


def parse_cpu_time(text: str) -> float:
    """ps 'time' column: [dd-][hh:]mm:ss[.cc] (macOS prints total minutes, e.g. '188:12.83')."""
    text = text.strip()
    days = 0
    if "-" in text:
        d, text = text.split("-", 1)
        days = int(d)
    parts = text.split(":")
    secs = 0.0
    for part in parts:
        secs = secs * 60 + float(part)
    return days * 86400 + secs


PS_ARGS = ["ps", "-A", "-o", "pid=,ppid=,pgid=,stat=,time=,lstart=,command="]


def parse_ps(text: str) -> list[ProcRow]:
    rows = []
    for line in text.splitlines():
        parts = line.split(None, 10)
        if len(parts) < 10 or not parts[0].isdigit():
            continue
        try:
            rows.append(ProcRow(pid=int(parts[0]), ppid=int(parts[1]), pgid=int(parts[2]), stat=parts[3],
                                cpu_s=parse_cpu_time(parts[4]), lstart=" ".join(parts[5:10]),
                                command=parts[10] if len(parts) > 10 else ""))
        except ValueError:
            continue
    return rows


def run_ps() -> str:
    return subprocess.run(PS_ARGS, capture_output=True, text=True, timeout=20).stdout


def proc_start_time(pid: int, ps_fn: Callable[[], str] | None = None) -> str | None:
    """Start time (ps lstart) of a live, non-zombie pid, else None. With pid + start time a reused pid is told apart."""
    if ps_fn is None:
        out = subprocess.run(["ps", "-o", "pid=,ppid=,pgid=,stat=,time=,lstart=,command=", "-p", str(int(pid))],
                             capture_output=True, text=True, timeout=10).stdout
    else:
        out = ps_fn()
    for r in parse_ps(out):
        if r.pid == pid:
            return None if r.zombie else r.lstart
    return None


# ---------------------------------------------------------------------------------------------------------------------
# Host probes (memory pressure, swap-outs, thermal) and the side-job guard
# ---------------------------------------------------------------------------------------------------------------------
def probe_memory_pressure() -> str:
    """kern.memorystatus_vm_pressure_level: 1 normal, 2 warn, 4 critical (what `memory_pressure` reports)."""
    try:
        out = subprocess.run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], capture_output=True, text=True,
                             timeout=5).stdout.strip()
        level = int(out)
    except Exception:
        return "normal"
    return "critical" if level >= 4 else "warn" if level >= 2 else "normal"


def probe_swapouts() -> int | None:
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return None
    m = re.search(r"Swapouts:\s+(\d+)", out)
    return int(m.group(1)) if m else None


def parse_pmset_therm(text: str) -> tuple[str, bool]:
    """`pmset -g therm` -> (thermal state, cpu speed limited). Levels are IOPM thermal warning levels (0 normal; we
    map 1-4 fair, 5-9 serious, 10+ critical); 'CPU_Speed_Limit' below 100 means the CPU is being throttled."""
    level = 0
    m = re.search(r"[Tt]hermal [Ww]arning [Ll]evel\s*=\s*(\d+)", text)
    if m:
        level = int(m.group(1))
    limited = False
    m = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", text)
    if m and int(m.group(1)) < 100:
        limited = True
    state = "critical" if level >= 10 else "serious" if level >= 5 else "fair" if level >= 1 else "nominal"
    return state, limited


def probe_thermal() -> tuple[str, bool]:
    try:
        out = subprocess.run(["pmset", "-g", "therm"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return "nominal", False
    return parse_pmset_therm(out)


SIDE_GUARD_WARN_S = 300.0   # memory pressure "warn" for this long stops side jobs (AGENTS.md: no sustained warn)


class HostSampler:
    """Samples the host at most every `min_interval_s` and keeps the state the planner and the side guard need.
    Probes are injectable for tests."""

    def __init__(self, pressure_fn: Callable[[], str] = probe_memory_pressure,
                 swapouts_fn: Callable[[], int | None] = probe_swapouts,
                 thermal_fn: Callable[[], tuple[str, bool]] = probe_thermal,
                 min_interval_s: float = 15.0):
        self.pressure_fn = pressure_fn
        self.swapouts_fn = swapouts_fn
        self.thermal_fn = thermal_fn
        self.min_interval_s = min_interval_s
        self.last_t: float | None = None
        self.state = HostState()
        self._swapouts: int | None = None

    def sample(self, now: float | None = None, force: bool = False) -> HostState:
        now = time.time() if now is None else now
        if not force and self.last_t is not None and now - self.last_t < self.min_interval_s:
            return self.state
        pressure = self.pressure_fn()
        swap = self.swapouts_fn()
        thermal, limited = self.thermal_fn()
        rising = swap is not None and self._swapouts is not None and swap > self._swapouts
        if swap is not None:
            self._swapouts = swap
        warn_since = None
        if pressure in ("warn", "critical"):
            warn_since = self.state.mem_pressure_warn_since if self.state.mem_pressure_warn_since is not None else now
        self.state = HostState(mem_pressure=pressure, mem_pressure_warn_since=warn_since, thermal=thermal,
                               swapouts_rising=rising, cpu_speed_limited=limited)
        self.last_t = now
        return self.state


def side_guard_reason(host: HostState, now: float, warn_s: float = SIDE_GUARD_WARN_S) -> str | None:
    """Why side jobs (mac-npu, mac-gpu-side) must stop now, or None (AGENTS.md guard; exp 171 §2.4)."""
    if host.swapouts_rising:
        return "swap-outs growing"
    if host.mem_pressure == "critical":
        return "memory pressure critical"
    if host.mem_pressure_warn_since is not None and now - host.mem_pressure_warn_since >= warn_s:
        return f"memory pressure warn for {round((now - host.mem_pressure_warn_since) / 60, 1)} min"
    if host.thermal in ("serious", "critical"):
        return f"thermal {host.thermal}"
    return None


# ---------------------------------------------------------------------------------------------------------------------
# Terminal patch (today's execute_job logic: accept_cap_exit, gate)
# ---------------------------------------------------------------------------------------------------------------------
def finish_patch(job: dict[str, Any], rc: int, reason: str, log_path: Path | None, root: Path = ROOT) -> dict[str, Any]:
    """Runtime patch for a finished attempt, as today's execute_job computes it: rc 0 (or a wall-cap exit with
    accept_cap_exit) -> gate evaluated (done; a failing gate keeps done with fail_reason, gate error -> failed);
    anything else -> failed with fail_reason = reason. Keys absent from the outcome are set to None (removed)."""
    patch: dict[str, Any] = {"exit_code": rc, "finished_utc": utc_now(), "gate_result": None, "fail_reason": None}
    cap_ok = reason == "wall_cap" and job.get("accept_cap_exit", False)
    if rc == 0 or cap_ok:
        if job.get("gate"):
            try:
                gr = evaluate_gate(job["gate"], log_path=log_path, root=root)
                patch["gate_result"] = gr
                patch["status"] = "done"
                if not gr["passed"]:
                    patch["fail_reason"] = f"gate failed: {gr['observed']} {gr['op']} {gr['threshold']}"
            except Exception as exc:
                patch["status"] = "failed"
                patch["fail_reason"] = f"gate error: {exc}"
        else:
            patch["status"] = "done"
    else:
        patch["status"] = "failed"
        patch["fail_reason"] = reason
    return patch


def log_tail(path: Path, lines: int = 5, max_chars: int = 400) -> str:
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 8192))
            text = fh.read().decode("utf-8", "replace")
    except OSError:
        return "(no log)"
    tail = " | ".join(ln.strip() for ln in text.splitlines()[-lines:] if ln.strip())
    return tail[-max_chars:] or "(empty log)"


def _parse_utc(stamp: str | None) -> float | None:
    if not stamp:
        return None
    try:
        return dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return None


def _alloc_get(alloc: Allocation | dict[str, Any] | None, key: str, default: Any = None) -> Any:
    if alloc is None:
        return default
    if isinstance(alloc, dict):
        return alloc.get(key, default)
    return getattr(alloc, key, default)


# ---------------------------------------------------------------------------------------------------------------------
# LocalAdapter
# ---------------------------------------------------------------------------------------------------------------------
@dataclass
class _Proc:
    job_id: str
    attempt_id: str
    resource: str
    pid: int
    pgid: int
    proc_start: str | None
    t_start: float
    log_path: Path
    rc_path: Path
    state_path: Path
    watch_paths: list[Path]
    wall_cap_s: float
    stall_s: float
    cpu_cap_s: float
    heartbeat_s: float
    stall_cpu_cores: float = 0.1       # CPU use of the process group counts as activity at >= this many cores
    proc_match: str | None = None
    popen: subprocess.Popen | None = None
    lock: LockHandle | None = None
    last_activity: float = 0.0
    last_hb: float = 0.0
    cpu_by_pid: dict = field(default_factory=dict)
    live_procs: int | None = None
    peak_procs: int = 0
    exit_rc: int | None = None
    stop_reason: str | None = None
    term_sent_at: float | None = None
    killed: bool = False
    lost: bool = False
    cpu_seen: float | None = None      # CPU-s of the group at cpu_seen_t (stall watchdog's CPU liveness)
    cpu_seen_t: float = 0.0

    @property
    def cpu_s(self) -> float:
        return round(sum(self.cpu_by_pid.values()), 2)



GO_CACHE = "queue-src/.go-build"      # Go's build cache for every job on the Mac, inside the project folder; autopilot.sweep keeps it small


def job_queue_env(job, alloc=None) -> dict:
    """Marks a process as started by the queue (organic/heavy_guard.py lets heavy scripts run only then, 2026-12-15)
    and tells it its memory budget: QUEUE_JOB_MEM_GB caps torch's MPS pool (unset: no cap from the queue)."""
    env = {"QUEUE_JOB_ID": str(job.get("id", "")), "QUEUE_JOB_ATTEMPT": str(job.get("attempt_id", ""))}
    mem = _alloc_get(alloc, "mem_gb", None) or job.get("mem_gb")
    try:
        if mem is not None and float(mem) > 0:
            env["QUEUE_JOB_MEM_GB"] = f"{float(mem):g}"
    except (TypeError, ValueError):
        pass
    return env


def job_cores_env(job, alloc=None, mac_cores: int = 10) -> dict:
    """CORES for the job's processes (exp 178, organic/cores.py): the job's `cores` field, else a process count in
    `cpu_claim` (the same parse as planner.resolve_allocation). Never for
    timing-sensitive / exclusive jobs (they keep their baseline thread defaults). Without a stated budget the
    planner's allocation is used (2 cores by default), so packed jobs' threads add up to the Mac's cores.
    Rounded down, at least 1. A job's own env CORES wins (applied after this). Only Mac resources. `mac_cores` is unused."""
    from .planner import parse_cpu_claim
    resource = job.get("resource", "mac-cpu")
    if resource not in MAC_CPU_RESOURCES and resource not in ("mac-gpu", "mac-gpu-side", "mac-npu", "local-light"):
        return {}
    if job.get("timing_sensitive") is True or job.get("exclusive") is True or bool(_alloc_get(alloc, "exclusive", False)):
        return {}
    cores = job.get("cores")
    if cores is None:
        parsed = parse_cpu_claim(job.get("cpu_claim"))
        cores = parsed[0] if parsed else None
    if cores is None:   # coordinator 2026-12-14: every packed job honours the cores the planner gave it
        cores = _alloc_get(alloc, "cores", None)
    try:
        return {} if cores is None else {"CORES": str(max(1, int(float(cores))))}
    except (TypeError, ValueError):
        return {}


class LocalAdapter(Adapter):
    """Non-blocking local execution for the packing scheduler (exp 171). Several jobs at once; the scheduler polls.

    Each job runs in its own session under RC_WRAPPER (exit code -> `<log>.rc`), wrapped in run_logged.sh when
    use_run_logged is set. Identity: pid == pgid plus the leader's start time (ps lstart), persisted in the runtime
    patch and in a sidecar `<log>.proc.json`. Caps: wall (`wall_cap_h`), stall (`stall_min` over the log and
    `watch_paths`), CPU (`cpu_cap_h`, summed over the process group). Side jobs stop with `side_guard` when the host
    guard trips. One LOCKS.tsv row per job that takes a lock (Mac CPU jobs, or any job with a `track`), found again by
    identity (track + started_utc)."""

    name = "local"
    resources = ("mac-cpu", "mac-gpu", "mac-npu", "mac-gpu-side", "local-light")

    def __init__(self, root: Path = ROOT, locks_path: Path | None = None, audit_lock: Path | None = None,
                 defaults: dict[str, Any] | None = None, host_sampler: HostSampler | None = None,
                 mac_cores: float = 10.0, kill_grace_s: float = 10.0, ps_cache_s: float = 0.5,
                 ps_fn: Callable[[], str] = run_ps, clock: Callable[[], float] = time.time):
        self.root = Path(root)
        self.locks_path = Path(locks_path) if locks_path else self.root / "experiments" / "LOCKS.tsv"
        self.audit_lock = Path(audit_lock) if audit_lock else self.root / "experiments" / ".audit.lock"
        self.defaults = dict(defaults or {})
        self.host = host_sampler if host_sampler is not None else HostSampler()
        self.mac_cores = mac_cores
        self.kill_grace_s = kill_grace_s
        self.ps_cache_s = ps_cache_s
        self.ps_fn = ps_fn
        self.clock = clock
        self._procs: dict[str, _Proc] = {}
        self._ps_rows: list[ProcRow] = []
        self._ps_t = -1e18

    # ---- settings -----------------------------------------------------------------------------------------------
    def _setting(self, job: dict[str, Any], key: str, default: Any) -> Any:
        if key in job:
            return job[key]
        return self.defaults.get(key, default)

    def own_lock_ids(self) -> set[tuple[str, str]]:
        return {p.lock.identity for p in self._procs.values() if p.lock is not None}

    def tracked(self) -> list[str]:
        return list(self._procs)

    def procs(self, job: dict[str, Any]) -> tuple[int | None, int]:
        """(live, peak) worker-process counts of a tracked job, for straggler release."""
        p = self._procs.get(job["id"])
        return (None, 0) if p is None else (p.live_procs, p.peak_procs)

    def host_state(self, now: float | None = None) -> HostState:
        return self.host.sample(self.clock() if now is None else now)

    # ---- process table ------------------------------------------------------------------------------------------
    def _table(self, force: bool = False) -> list[ProcRow]:
        now = time.monotonic()
        if force or now - self._ps_t >= self.ps_cache_s:
            try:
                self._ps_rows = parse_ps(self.ps_fn())
            except Exception:
                self._ps_rows = []
            self._ps_t = now
        return self._ps_rows

    def _leader_alive(self, p: _Proc, force: bool = False) -> bool:
        """Leader (the wrapper) alive, not a zombie, and the same process we started (start time matches)."""
        if p.popen is not None:
            return p.popen.poll() is None
        for r in self._table(force):
            if r.pid == p.pid:
                return not r.zombie and (p.proc_start is None or r.lstart == p.proc_start)
        return False

    def _group(self, p: _Proc) -> list[ProcRow]:
        return [r for r in self._table() if r.pgid == p.pgid and not r.zombie]

    @staticmethod
    def _count_workers(rows: list[ProcRow], leader: int, proc_match: str | None) -> int:
        if proc_match:
            rx = re.compile(proc_match)
            return sum(1 for r in rows if r.pid != leader and rx.search(r.command))
        kids: dict[int, list[int]] = {}
        for r in rows:
            kids.setdefault(r.ppid, []).append(r.pid)
        # Walk down the wrapper chain (wrapper -> run_logged -> command ...) while there is exactly one child; the
        # first process with several children has that many workers; a leaf is one worker.
        cur = leader
        seen = set()
        while cur not in seen:
            seen.add(cur)
            ch = kids.get(cur, [])
            if len(ch) == 1:
                cur = ch[0]
                continue
            return len(ch) if ch else (1 if any(r.pid == cur for r in rows) else 0)
        return 0

    def _signal(self, p: _Proc, sig: int) -> bool:
        """Signal the job's process group only if it is still the group we started (never anyone else's)."""
        if p.popen is not None:
            if p.popen.poll() is not None:
                # Leader gone; members may linger in the group (a pgid isn't reused while members exist).
                if not any(r.pgid == p.pgid and not r.zombie for r in self._table(force=True)):
                    return False
        elif not self._leader_alive(p, force=True):
            return False
        try:
            os.killpg(p.pgid, sig)
            return True
        except (ProcessLookupError, PermissionError):
            return False

    def _log(self, p: _Proc, text: str) -> None:
        try:
            with p.log_path.open("a") as lf:
                lf.write(f"\n=== [{utc_now()}] queue.py {text} ===\n")
        except OSError:
            pass

    def _write_sidecar(self, p: _Proc) -> None:
        data = {"job_id": p.job_id, "attempt_id": p.attempt_id, "pid": p.pid, "pgid": p.pgid,
                "proc_start": p.proc_start, "t_start": p.t_start, "rc_path": str(p.rc_path),
                "peak_procs": p.peak_procs,
                "lock_track": p.lock.track if p.lock else None,
                "lock_started_utc": p.lock.started_utc if p.lock else None}
        try:
            atomic_write(p.state_path, json.dumps(data) + "\n")
        except OSError:
            pass

    def _paths(self, job: dict[str, Any]) -> tuple[Path, Path, Path]:
        log_path = resolve_path(job.get("log_path", f"organic/runs/queue/{job['id']}.log"), self.root)
        return log_path, log_path.with_name(log_path.name + ".rc"), log_path.with_name(log_path.name + ".proc.json")

    def _make_proc(self, job: dict[str, Any], pid: int, pgid: int, proc_start: str | None, t_start: float,
                   popen: subprocess.Popen | None, lock: LockHandle | None) -> _Proc:
        log_path, rc_path, state_path = self._paths(job)
        watch = [log_path] + output_watch_paths(job, self.root)
        p = _Proc(job_id=job["id"], attempt_id=str(job.get("attempt_id", "")),
                  resource=job.get("resource", "mac-cpu"), pid=pid, pgid=pgid, proc_start=proc_start,
                  t_start=t_start, log_path=log_path, rc_path=rc_path, state_path=state_path, watch_paths=watch,
                  wall_cap_s=float(self._setting(job, "wall_cap_h", 8.0)) * 3600.0,
                  stall_s=float(self._setting(job, "stall_min", 30)) * 60.0,
                  cpu_cap_s=float(self._setting(job, "cpu_cap_h", 0) or 0) * 3600.0,
                  heartbeat_s=float(self._setting(job, "heartbeat_s", 1800)),
                  stall_cpu_cores=float(self._setting(job, "stall_cpu_cores", 0.1) or 0),
                  proc_match=job.get("proc_match"), popen=popen, lock=lock)
        p.last_activity = t_start
        p.last_hb = self.clock()
        return p

    def _read_rc(self, rc_path: Path, attempt_id: str) -> int | None:
        try:
            parts = rc_path.read_text().split()
        except OSError:
            return None
        if len(parts) >= 2 and parts[1] == attempt_id and re.fullmatch(r"-?\d+", parts[0]):
            return int(parts[0])
        return None

    # ---- Adapter API --------------------------------------------------------------------------------------------
    def start(self, job: dict[str, Any], alloc: Allocation | dict[str, Any] | None = None) -> StartResult:
        if is_foreign(job) or not job.get("attempt_id"):
            return StartResult(False, reason="not claimed: start needs the attempt_id from store.claim_job")
        if in_test_mode() and is_live_path(self.root):
            return StartResult(False, reason=f"QUEUE_TEST=1 refuses to run jobs in the live root {self.root}")
        if job["id"] in self._procs:
            return StartResult(False, reason="already running under this adapter")
        resource = job.get("resource", "mac-cpu")
        log_path, rc_path, state_path = self._paths(job)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        for stale in (rc_path, state_path):
            try:
                stale.unlink()
            except FileNotFoundError:
                pass

        # LOCKS.tsv row: Mac CPU jobs, or any job with a track (today's rule for exclusive jobs, now per job).
        lock: LockHandle | None = None
        mac_cpu = resource in MAC_CPU_RESOURCES
        if job.get("acquire_lock", mac_cpu or bool(job.get("track"))):
            # Jobs pack in parallel by default (2026-12-14): only a timing-sensitive job (`timing_sensitive`,
            # synonym `exclusive: true`) or an exclusive allocation claims the whole Mac; others claim their cores
            # (the planner's resolve_allocation sets alloc.cores; fall back to the job's `cores`, else 1).
            whole = (bool(_alloc_get(alloc, "exclusive", False)) or bool(job.get("timing_sensitive"))
                     or job.get("exclusive") is True)
            cores = _alloc_get(alloc, "cores", 0.0) or job.get("cores") or 1.0
            default_claim = claim_text(resource, None if whole else float(cores), self.mac_cores) if mac_cpu else "none"
            lock = LockHandle(
                locks_path=self.locks_path, audit_lock=self.audit_lock,
                track=job.get("track", f"queue-{job['id']}"), owner=job.get("owner", self.defaults.get("owner", "queue")),
                exp_id=job.get("exp_id") or job["id"], queued_exps="-",
                scope_paths=job.get("scope_paths", display_path(log_path.parent, self.root)),
                cpu_claim=job.get("cpu_claim", default_claim),
                notes=f"queue job {job['id']} attempt {str(job['attempt_id'])[:8]}: {job.get('description', '')}".strip())
            conflicts = lock.acquire(exclusive=mac_cpu, own_ids=self.own_lock_ids(), mac_cpu=mac_cpu)
            if conflicts:
                return StartResult(False, reason="lock conflict: " + "; ".join(conflicts))

        cmd = build_command(job, self.root)
        env = os.environ.copy()
        env.setdefault("GOCACHE", os.path.abspath(self.root / GO_CACHE))
        env.update(job_cores_env(job, alloc, self.mac_cores))
        env.update(job_queue_env(job, alloc))
        for k, v in job.get("env", {}).items():
            env[str(k)] = str(v)
        cwd = str(resolve_path(job["cwd"], self.root)) if job.get("cwd") else str(self.root)
        argv = ["bash", "-c", RC_WRAPPER, "queue-rc", str(rc_path), str(job["attempt_id"]), *cmd]
        t_start = self.clock()
        try:
            p = self._make_proc(job, 0, 0, None, t_start, None, lock)      # a bad setting must fail here, not with the job running
            with log_path.open("a") as lf:
                lf.write(f"\n=== [{utc_now()}] queue.py start {job['id']}: {' '.join(cmd)} ===\n")
                lf.flush()
                popen = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=lf,
                                         stderr=subprocess.STDOUT, start_new_session=True)
        except Exception as exc:
            if lock:
                lock.release(f"start failed: {exc}")
            return StartResult(False, reason=f"start failed: {exc}")
        proc_start = proc_start_time(popen.pid)
        p.pid = p.pgid = popen.pid
        p.proc_start, p.popen = proc_start, popen
        self._procs[job["id"]] = p
        self._write_sidecar(p)
        runtime: dict[str, Any] = {"pid": popen.pid, "pgid": popen.pid, "proc_start": proc_start}
        if lock:
            runtime.update(lock_track=lock.track, lock_started_utc=lock.started_utc)
        return StartResult(True, runtime=runtime)

    def _begin_stop(self, p: _Proc, reason: str, text: str) -> None:
        if p.stop_reason is None:
            p.stop_reason = reason
            self._log(p, text)
        if p.term_sent_at is None:
            self._signal(p, signal.SIGTERM)
            p.term_sent_at = self.clock()

    def poll(self, job: dict[str, Any]) -> PollResult:
        p = self._procs.get(job["id"])
        if p is None or p.attempt_id != str(job.get("attempt_id", "")):
            return PollResult("lost", note="not started or adopted by this adapter")
        now = self.clock()
        if p.exit_rc is None and not p.lost:
            if p.popen is not None:
                code = p.popen.poll()
                if code is not None:
                    p.exit_rc = code
            elif not self._leader_alive(p, force=True):
                rc = self._read_rc(p.rc_path, p.attempt_id)
                if rc is not None:
                    p.exit_rc = rc
                elif p.stop_reason is not None:
                    p.exit_rc = STOP_RC.get(p.stop_reason, 1)
                else:
                    p.lost = True
        if p.exit_rc is not None or p.lost:
            return PollResult("lost" if p.lost else "exited", runtime={"cpu_s": p.cpu_s}, live_procs=0,
                              last_activity=p.last_activity, note=p.stop_reason or "")

        # Still running: accounting over the process group.
        rows = self._group(p)
        for r in rows:
            prev = p.cpu_by_pid.get(r.pid, 0.0)
            p.cpu_by_pid[r.pid] = max(prev, r.cpu_s)
        live = self._count_workers(rows, p.pid, p.proc_match)
        p.live_procs = live
        if live > p.peak_procs:
            p.peak_procs = live
            self._write_sidecar(p)
        mt = max([m for m in (newest_mtime(p.watch_paths), newest_mtime_flat(p.log_path.parent)) if m is not None],
                 default=None)
        if mt is not None and mt > p.last_activity:
            p.last_activity = mt
        # CPU liveness (16 Dec: 167-s0raw and 176-main were killed as stalled while using 1.3 and 7.7 cores, their
        # progress going to files the watchdog did not watch). A group burning >= stall_cpu_cores is working; a
        # deadlock (no CPU) still trips the watchdog, a busy loop is left to the wall and CPU caps.
        if p.stall_cpu_cores > 0:
            cpu = p.cpu_s
            if p.cpu_seen is None:
                p.cpu_seen, p.cpu_seen_t = cpu, now
            elif now - p.cpu_seen_t >= min(60.0, p.stall_s / 4):
                if cpu - p.cpu_seen >= p.stall_cpu_cores * (now - p.cpu_seen_t):
                    p.last_activity = max(p.last_activity, now)
                p.cpu_seen, p.cpu_seen_t = cpu, now

        if p.stop_reason is None:
            elapsed = now - p.t_start
            if p.wall_cap_s > 0 and elapsed >= p.wall_cap_s:
                self._begin_stop(p, "wall_cap", f"wall_cap ({round(p.wall_cap_s / 3600, 4)} h) reached")
            elif p.stall_s > 0 and now - p.last_activity >= p.stall_s:
                self._begin_stop(p, "stalled", f"stall watchdog ({round(p.stall_s / 60, 2)} min idle)")
            elif p.cpu_cap_s > 0 and p.cpu_s >= p.cpu_cap_s:
                self._begin_stop(p, "cpu_cap", f"cpu_cap ({round(p.cpu_cap_s / 3600, 4)} CPU-h) reached: "
                                               f"{p.cpu_s} CPU-s over the process group")
            elif p.resource in SIDE_RESOURCES:
                why = side_guard_reason(self.host.sample(now), now)
                if why:
                    self._begin_stop(p, "side_guard", f"side_guard: {why}")
        elif p.term_sent_at is not None and not p.killed and now - p.term_sent_at >= self.kill_grace_s:
            self._signal(p, signal.SIGKILL)
            p.killed = True

        if p.lock and p.stop_reason is None and now - p.last_hb >= p.heartbeat_s:
            p.lock.heartbeat(f"running {round((now - p.t_start) / 60, 1)}m")
            p.last_hb = now
        return PollResult("running", runtime={"cpu_s": p.cpu_s}, live_procs=live, last_activity=p.last_activity,
                          note=f"stopping: {p.stop_reason}" if p.stop_reason else "")

    def collect(self, job: dict[str, Any]) -> CollectResult:
        p = self._procs.get(job["id"])
        if p is None or p.attempt_id != str(job.get("attempt_id", "")):
            raise KeyError(f"collect: {job['id']} is not tracked by this adapter")
        if p.popen is not None and p.exit_rc is None:
            p.exit_rc = p.popen.poll()
        if p.stop_reason is not None:
            rc, reason = STOP_RC.get(p.stop_reason, 1), p.stop_reason
        elif p.exit_rc is not None:
            rc = p.exit_rc
            reason = "ok" if rc == 0 else f"exit_{rc}"
        else:
            rc, reason = 1, f"orphaned: {log_tail(p.log_path)}"
        patch = finish_patch(job, rc, reason, p.log_path, self.root)
        patch["wall_s"] = round(self.clock() - p.t_start, 2)
        patch["cpu_s"] = p.cpu_s
        if p.lock:
            summary = f"queue {job['id']} -> {patch['status']} (rc={rc}, {patch['wall_s']}s, {reason})"
            p.lock.release(summary)
        try:
            p.state_path.unlink()
        except FileNotFoundError:
            pass
        del self._procs[job["id"]]
        return CollectResult(rc=rc, reason=reason, runtime=patch)

    def stop(self, job: dict[str, Any], reason: str, leave_running: bool = False) -> None:
        p = self._procs.get(job["id"])
        if p is None or p.attempt_id != str(job.get("attempt_id", "")):
            return
        if leave_running:
            # Detach only (scheduler SIGTERM/SIGHUP): the job keeps running and keeps its lock row; a restarted
            # scheduler adopts it.
            del self._procs[job["id"]]
            return
        self._begin_stop(p, reason, f"stop requested: {reason}")

    def adopt(self, job: dict[str, Any]) -> AdoptResult:
        if is_foreign(job) or not job.get("attempt_id"):
            return AdoptResult(False, reason="foreign job (no attempt_id): never adopted")
        attempt = str(job["attempt_id"])
        log_path, rc_path, state_path = self._paths(job)
        side: dict[str, Any] = {}
        try:
            side = json.loads(state_path.read_text())
            if side.get("attempt_id") != attempt:
                side = {}
        except (OSError, ValueError):
            side = {}

        def pick(key: str) -> Any:
            return job.get(key) if job.get(key) not in (None, "") else side.get(key)

        pid, pgid, proc_start = pick("pid"), pick("pgid"), pick("proc_start")
        lock_track, lock_started = pick("lock_track"), pick("lock_started_utc")
        t_start = side.get("t_start") or _parse_utc(job.get("started_utc")) or self.clock()
        lock = (LockHandle.attach(self.locks_path, self.audit_lock, lock_track, lock_started)
                if lock_track and lock_started else None)

        alive = False
        if pid:
            start = proc_start_time(int(pid), self.ps_fn if self.ps_fn is not run_ps else None)
            alive = start is not None and proc_start is not None and start == proc_start
        if alive:
            p = self._make_proc(job, int(pid), int(pgid or pid), proc_start, float(t_start), None, lock)
            p.peak_procs = int(side.get("peak_procs") or 0)
            p.last_activity = max(float(t_start), newest_mtime(p.watch_paths) or 0.0)
            self._procs[job["id"]] = p
            return AdoptResult(True, reason="running: re-attached by pid + start time")
        rc = self._read_rc(rc_path, attempt)
        if rc is not None:
            p = self._make_proc(job, int(pid or 0), int(pgid or pid or 0), proc_start, float(t_start), None, lock)
            p.exit_rc = rc
            self._procs[job["id"]] = p
            return AdoptResult(True, reason=f"exited while the scheduler was down (rc {rc})")
        reason = f"orphaned: {log_tail(log_path)}"
        if lock:
            lock.release(f"queue {job['id']} -> failed ({reason[:120]})")
        return AdoptResult(False, runtime={"status": "failed", "fail_reason": reason, "finished_utc": utc_now(),
                                           "exit_code": None}, reason=reason)


# ---------------------------------------------------------------------------------------------------------------------
# needs-writeup when an experiment's last queue job finishes (replaces run_logged.sh's two-stage check, exp 171 §8)
# ---------------------------------------------------------------------------------------------------------------------
def group_alive(pgid: object) -> bool:
    """Is any process of this group left? Yes if it can't be told."""
    try:
        os.killpg(int(pgid), 0)
    except (ProcessLookupError, TypeError, ValueError):
        return False
    except OSError:
        return True
    return True


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def maybe_flag_writeup(exp_id: str, jobs: Iterable[dict[str, Any]], root: Path = ROOT) -> bool:
    """Call after recording a terminal job of exp_id. If no job of exp_id is still pending or running (pending jobs
    that will be skipped because an upstream job failed don't count, as in run_logged.sh) and no run_logged.sh arm
    of it is alive (experiments/.arms/EXP.<pid>), set its INDEX row from `running` to `needs-writeup` and note it in
    the report's Auto run log, under experiments/.audit.lock as audit.py does. Returns True if it set the status.
    In test mode the store's guard refuses the live checkout."""
    if not exp_id:
        return False
    js = [dict(j) for j in jobs]
    cascade_skips(js)
    if any(j.get("exp_id") == exp_id and j.get("status", "pending") in ("pending", "running", "running-external") for j in js):
        return False
    exp_dir = Path(root) / "experiments"
    arms = exp_dir / ".arms"
    if arms.is_dir():
        for f in arms.glob(f"{exp_id}.*"):
            suffix = f.name.rsplit(".", 1)[-1]
            if suffix.isdigit() and _pid_alive(int(suffix)):
                return False
    index = exp_dir / "INDEX.tsv"
    guard_test_path(index, "INDEX.tsv")
    if not index.exists():
        return False
    with file_lock(exp_dir / ".audit.lock"):
        with index.open() as fh:
            rows = list(csv.reader(fh, delimiter="\t"))
        if not rows:
            return False
        header, body = rows[0], rows[1:]
        col = {h: i for i, h in enumerate(header)}
        if "exp_id" not in col or "status" not in col:
            return False
        for r in body:
            if len(r) > col["status"] and r[col["exp_id"]] == exp_id:
                if r[col["status"]] not in ("running", "queued"):
                    return False
                r[col["status"]] = "needs-writeup"
                atomic_write(index, "".join("\t".join(x) + "\n" for x in [header] + body))
                break
        else:
            return False
        report = exp_dir / f"{exp_id}.md"
        if report.exists():
            text = report.read_text()
            stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            if "## Auto run log" not in text:
                text = text.rstrip("\n") + "\n\n## Auto run log\n*Written by experiments/run_logged.sh; facts only.*\n\n"
            atomic_write(report, text.rstrip("\n") + f"\n- {stamp}: last queue job exited: INDEX status set to "
                                                     f"needs-writeup\n")
    return True
