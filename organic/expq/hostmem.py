"""Whole-Mac memory and disk guard (post-mortem of the 2026-12-15 03:11 UTC kernel panic).

What happened: the Mac froze and the watchdog rebooted it ("no checkins from watchdogd in
92 seconds", "LOW swap space"). The panic stackshot shows ~16 GB of queue jobs plus a 10 GB `train_distill.py --device
mps` smoke that a Claude session started by hand, outside the queue, 3 minutes earlier. The old guard could not see it:
  - it budgeted only the `mem_gb` that queued jobs *declare*, never what processes actually use;
  - it ignored processes the queue did not start;
  - it measured nothing that counts GPU memory: `ps` RSS showed 160 MB for a process whose footprint was 13 GB (11 GB
    of Metal/MPS buffers), and torch's default MPS limit is 1.7x the GPU working set (~20 GB on this Mac);
  - it only paused *new* starts on memory pressure; it never acted on running work, swap use or free disk.

This module measures what matters on macOS and decides what to do; the scheduler (scheduler.py) acts on it each tick:
  - per-process physical footprint (proc_pid_rusage ri_phys_footprint: includes compressed, swapped and GPU memory;
    what Activity Monitor's Memory column shows), for every process of this user;
  - swap used (sysctl vm.swapusage), memory pressure level, free space on the data volume.

Levels (thresholds in GuardConfig, overridable from QUEUE.json `defaults.memguard`):
  ok    -> nothing to do; processes the guard paused earlier are resumed once ok has held for `resume_after_s`.
  hold  -> no new Mac jobs (swap above hold level, low disk, or heavy processes over the memory budget).
  shed  -> free memory now, one action per `act_interval_s`, in this order:
           1. heavy processes the queue did not start (unregistered: a hand-run smoke, say), largest first:
              SIGSTOP first (stops growth, reversible), SIGTERM if still shedding `term_after_s` later, SIGKILL after
              `kill_after_s` more;
           2. then the newest running queue job on the Mac: killed and put back to pending (kill --requeue). A cloud
              watcher (planner.beside_timing) is passed over while it is small: killing it frees nothing and cuts off
              the cloud machine it watches.
           Battlesphere's server with a game live moves from 1 to after 2: it is paused only when no queue job is
           left and memory is still short, or at once if memory gets worse meanwhile; a cloud watcher is never stopped
           to spare it. `spare_live_game: false` in defaults.memguard turns this off; a server
           whose games can't be read is treated as in 1.
Only processes owned by this user and matching `ours` (python, our Go binaries, anything under the repo) are ever
touched; desktop apps never are. Every decision is logged and written to organic/runs/queue-v2/memguard.jsonl.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Callable, Iterable

GB = 1024 ** 3
SMALL_GB = 0.02             # smaller processes are left out of what a job uses


# ---------------------------------------------------------------------------------------------------------------------
# Probes
# ---------------------------------------------------------------------------------------------------------------------
class _RUsageV0(ctypes.Structure):
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in (
        "user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins", "wired_size", "resident_size",
        "phys_footprint", "proc_start_abstime", "proc_exit_abstime")]


_libproc = None


def _lib():
    global _libproc
    if _libproc is None:
        try:
            _libproc = ctypes.CDLL("/usr/lib/libproc.dylib" if sys.platform == "darwin"
                                   else (ctypes.util.find_library("proc") or "libproc.so"))
        except OSError:
            _libproc = False
    return _libproc or None


def footprint_bytes(pid: int) -> int | None:
    """Physical footprint of `pid` (macOS; includes GPU/MPS buffers, compressed and swapped pages), or None when it
    can't be read (another user's process, gone, not macOS)."""
    lib = _lib()
    if lib is None or sys.platform != "darwin":
        return None
    ri = _RUsageV0()
    try:
        if lib.proc_pid_rusage(int(pid), 0, ctypes.byref(ri)) != 0:
            return None
    except Exception:
        return None
    return int(ri.phys_footprint)


def parse_swapusage(text: str) -> tuple[float, float] | None:
    """`sysctl vm.swapusage` -> (total GB, used GB)."""
    def num(key: str) -> float | None:
        m = re.search(rf"{key}\s*=\s*([\d.]+)([KMG])", text)
        if not m:
            return None
        return float(m.group(1)) * {"K": 1 / 1024 ** 2, "M": 1 / 1024, "G": 1.0}[m.group(2)]
    total, used = num("total"), num("used")
    return None if total is None or used is None else (total, used)


def probe_swap() -> tuple[float, float] | None:
    try:
        out = subprocess.run(["sysctl", "vm.swapusage"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return None
    return parse_swapusage(out)


def parse_vm_stat_swapouts(text: str) -> float | None:
    """`vm_stat` -> total bytes swapped out since boot (Swapouts pages x page size), or None."""
    m = re.search(r"page size of (\d+) bytes", text)
    n = re.search(r"^Swapouts:\s+(\d+)", text, re.M)
    if not m or not n:
        return None
    return float(n.group(1)) * float(m.group(1))


def probe_swapouts() -> float | None:
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return None
    return parse_vm_stat_swapouts(out)


def probe_pressure() -> str:
    try:
        level = int(subprocess.run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], capture_output=True,
                                   text=True, timeout=5).stdout.strip())
    except Exception:
        return "normal"
    return "critical" if level >= 4 else "warn" if level >= 2 else "normal"


def probe_ram_gb() -> float:
    try:
        return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True,
                                  timeout=5).stdout.strip()) / GB
    except Exception:
        return 16.0


def probe_disk(path: Path | str) -> tuple[float, float]:
    """(free GB, free fraction) of the volume holding `path` (on macOS the repo lives on the data volume, which also
    holds the swap files: a full data volume is what made swap run out)."""
    u = shutil.disk_usage(str(path))
    return u.free / GB, (u.free / u.total if u.total else 1.0)


@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    pgid: int
    uid: int
    footprint_gb: float
    command: str
    registered: bool = False     # in a running queue job's process group
    job_id: str | None = None


PS_ARGS = ["ps", "-A", "-ww", "-o", "pid=,ppid=,pgid=,uid=,command="]


def parse_ps(text: str) -> list[tuple[int, int, int, int, str]]:
    rows = []
    for line in text.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 4 or not parts[0].isdigit():
            continue
        try:
            rows.append((int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3]), parts[4] if len(parts) > 4 else ""))
        except ValueError:
            continue
    return rows


def job_of(rows: Iterable[tuple[int, int, int, int, str]], job_pgids: dict[int, str]) -> dict[int, str]:
    """pid -> queue job id for every process in a running job's process tree: in the job's process group, or
    descended (via ppid) from a process that is, or from the job's own pid (the queue starts each job as its group
    leader, so pid == pgid). A child that calls setsid/setpgid (multiprocessing helpers, some trainers) leaves the
    job's group but is still the job's work; matching only the pgid would call it UNQUEUED and let the guard pause
    the queue's own job."""
    rows = list(rows)
    parent = {pid: ppid for pid, ppid, _g, _u, _c in rows}
    group = {pid: pgid for pid, _p, pgid, _u, _c in rows}
    memo: dict[int, str | None] = {}

    def find(pid: int) -> str | None:
        chain = []
        cur: int | None = pid
        found = None
        while cur is not None and cur > 1 and cur not in chain:
            if cur in memo:
                found = memo[cur]
                break
            chain.append(cur)
            job = job_pgids.get(group.get(cur, -1)) or job_pgids.get(cur)
            if job is not None:
                found = job
                break
            cur = parent.get(cur)
        for c in chain:
            memo[c] = found
        return found

    return {pid: job for pid in parent if (job := find(pid)) is not None}


def list_procs(min_gb: float, job_pgids: dict[int, str], uid: int | None = None,
               ps_text: str | None = None, footprint_fn: Callable[[int], int | None] = footprint_bytes) -> list[Proc]:
    """This user's processes with footprint >= min_gb, largest first, marked registered when they belong to a running
    queue job's process tree (job_of)."""
    uid = os.getuid() if uid is None else uid
    if ps_text is None:
        try:
            ps_text = subprocess.run(PS_ARGS, capture_output=True, text=True, timeout=20).stdout
        except Exception:
            return []
    rows = parse_ps(ps_text)
    jobs = job_of(rows, job_pgids)
    out = []
    for pid, ppid, pgid, puid, cmd in rows:
        if puid != uid:
            continue
        fp = footprint_fn(pid)
        if fp is None or fp / GB < min_gb:
            continue
        job = jobs.get(pid)
        out.append(Proc(pid, ppid, pgid, puid, fp / GB, cmd, registered=job is not None, job_id=job))
    out.sort(key=lambda p: -p.footprint_gb)
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Battlesphere's server: idle, the planner counts only its memory; with a game live, the guard stops queue jobs first
# ---------------------------------------------------------------------------------------------------------------------
BATTLESPHERE_BINS = ("play/bin/playaline", "play/bin/playaline-next")   # play/play-aline.sh, play/switch-arena.sh
BATTLESPHERE_PORT = 8081
BATTLESPHERE_IDLE_S = 600.0     # no table touched for this long: nobody is playing (play/restart-arena-when-idle.sh)


def battlesphere_state(command: str, root: Path | str, now: float) -> str | None:
    """None unless `command` (a ps command line) is Battlesphere's server: this repo's own binary on its port. Else
    "live" or "idle", from when a table's event file was last written, or "unknown" when that can't be read (the
    planner and the guard then treat it as any other unregistered process)."""
    roots = {str(root), os.path.realpath(root)}
    if not any(command.startswith(f"{r}/{b} ") for r in roots for b in BATTLESPHERE_BINS):
        return None
    addr = re.findall(r" -addr (\S+)", command)
    if not addr or not addr[-1].endswith(f":{BATTLESPHERE_PORT}"):
        return None
    data = re.findall(r" -dir (.*?)(?= -|$)", command)     # a repeated flag: the last one counts, as in Go
    if not data or not os.path.isabs(data[-1]):
        return "unknown"
    newest = 0.0
    try:
        with os.scandir(data[-1]) as tables:
            for table in tables:
                if not (table.name.startswith("g") and table.is_dir()):
                    continue
                try:
                    with os.scandir(table.path) as files:
                        for f in files:
                            if f.name.endswith(".events"):
                                newest = max(newest, f.stat().st_mtime)
                except FileNotFoundError:
                    continue        # deleted while being read
    except OSError:
        return "unknown"
    return "live" if now - newest < BATTLESPHERE_IDLE_S else "idle"


# ---------------------------------------------------------------------------------------------------------------------
# Policy (pure)
# ---------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class GuardConfig:
    enabled: bool = True
    heavy_min_gb: float = 1.0          # processes at least this big are counted and listed
    act_min_gb: float = 1.5            # unregistered processes at least this big may be paused / stopped
    mem_budget_gb: float = 11.0        # heavy footprint (ours + unregistered) above this: hold
    shed_mem_frac: float = 0.85        # heavy footprint above this share of RAM: shed
    shed_mem_frac_warn: float | None = None  # ... the share used instead while memory pressure is not normal (None: the
                                       # same). 2026-12-20: a lone 2,000-game train_a4 needs ~14 GB; QUEUE allows 0.91
                                       # under normal pressure and keeps 0.85 under warn
    hold_swap_gb: float = 6.0          # swap used above this: hold (backstop only: swap used is sticky; 2026-12-15
                                       # moved the hold to real pressure: warn, or the swap-out rate below)
    hold_swapout_mb_s: float = 50.0    # swap writes faster than this over the last swapout_window_s: hold
    swapout_window_s: float = 60.0
    shed_swap_gb: float = 6.0          # swap used above this: shed
    shed_swap_warn_gb: float = 4.0     # ... or above this while memory pressure is warn
    hold_disk_gb: float = 20.0         # free disk below this (or below hold_disk_frac): hold (20 Dec; was 30)
    hold_disk_frac: float = 0.085      # 0.12 of 228 GB is 27 GB, which would bind above the GB line
    shed_disk_gb: float = 10.0         # free disk below this: shed (swap can't grow, outputs can't be written)
    act_interval_s: float = 30.0       # at most one shedding action per this many seconds
    term_after_s: float = 60.0         # a paused unregistered process still shedding this long later gets SIGTERM
    kill_after_s: float = 30.0         # ... and SIGKILL this long after SIGTERM
    spare_live_game: bool = True       # shedding with a Battlesphere game live: queue jobs go before its server
    game_wait_s: float = 90.0          # ... whose server also waits this long at most for a killed job to exit
    worse_gb: float = 0.5              # ... and not at all once swap or heavy use has grown by this, or pressure risen
    resume_after_s: float = 120.0      # ok this long -> resume paused processes
    sample_every_s: float = 15.0
    log_every_s: float = 300.0         # memguard.jsonl sample even when nothing changes
    log_max_bytes: int = 5 * 1024 * 1024
    ours: str = r"(python|Python|/mtg-rl/|organic/|gorge|dirac|playaline|djudge|\.test\b)"
    vm: str = r"Virtualization\.framework|com\.apple\.Virtualization"   # the Claude app's device VM (needs_no_vm jobs)
    no_vm_max_gb: float = 1.0          # needs_no_vm jobs start only while that VM's footprint is at most this
    never: str = r"(exp_queue\.py|supervise\.sh|/Applications/|\.app/Contents/|^/System/|^/usr/libexec/|\.xpc/|Virtualization)"  # system / app processes (the Claude app's VM) are never touched

    @classmethod
    def from_dict(cls, d: dict | None) -> "GuardConfig":
        if not d:
            return cls()
        known = {f.name: f.type for f in fields(cls)}
        return replace(cls(), **{k: v for k, v in d.items() if k in known})

    @classmethod
    def from_queue(cls, queue_path: Path | str) -> "GuardConfig":
        """The settings the scheduler runs with: QUEUE.json `defaults.memguard` over the defaults above."""
        try:
            d = json.loads(Path(queue_path).read_text())["defaults"]["memguard"]
        except (OSError, ValueError, KeyError, TypeError):
            d = None
        return cls.from_dict(d)


@dataclass(frozen=True)
class Snapshot:
    t: float
    ram_gb: float
    pressure: str                      # normal / warn / critical
    swap_used_gb: float | None
    disk_free_gb: float
    disk_free_frac: float
    procs: tuple[Proc, ...] = ()       # heavy processes of this user, largest first
    swapout_mb_s: float | None = None  # swap writes over the last window (None: not measured yet)
    job_gb: dict[str, float] = field(default_factory=dict)   # job id -> all its processes together, small ones included

    @property
    def heavy_gb(self) -> float:
        return sum(p.footprint_gb for p in self.procs)

    @property
    def unregistered(self) -> tuple[Proc, ...]:
        return tuple(p for p in self.procs if not p.registered)


@dataclass(frozen=True)
class Verdict:
    level: str                         # ok / hold / shed
    reasons: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        return "; ".join(self.reasons) or "ok"


def assess(s: Snapshot, cfg: GuardConfig) -> Verdict:
    shed, hold = [], []
    swap = s.swap_used_gb
    if s.pressure == "critical":
        shed.append("memory pressure critical")
    if swap is not None and swap >= cfg.shed_swap_gb:
        shed.append(f"swap used {swap:.1f} GB >= {cfg.shed_swap_gb:g}")
    elif swap is not None and s.pressure == "warn" and swap >= cfg.shed_swap_warn_gb:
        shed.append(f"swap used {swap:.1f} GB with memory pressure warn")
    if s.disk_free_gb < cfg.shed_disk_gb:
        shed.append(f"free disk {s.disk_free_gb:.1f} GB < {cfg.shed_disk_gb:g}")
    frac = cfg.shed_mem_frac if s.pressure == "normal" or cfg.shed_mem_frac_warn is None \
        else min(cfg.shed_mem_frac, cfg.shed_mem_frac_warn)
    if s.heavy_gb >= frac * s.ram_gb:
        shed.append(f"heavy processes use {s.heavy_gb:.1f} GB >= {frac:.0%} of {s.ram_gb:.0f} GB RAM")
    if shed:
        return Verdict("shed", tuple(shed))
    if s.pressure == "warn":
        hold.append("memory pressure warn")
    if swap is not None and swap >= cfg.hold_swap_gb:
        hold.append(f"swap used {swap:.1f} GB >= {cfg.hold_swap_gb:g}")
    if s.swapout_mb_s is not None and s.swapout_mb_s >= cfg.hold_swapout_mb_s:
        hold.append(f"swapping out {s.swapout_mb_s:.0f} MB/s >= {cfg.hold_swapout_mb_s:g}")
    if s.disk_free_gb < cfg.hold_disk_gb or s.disk_free_frac < cfg.hold_disk_frac:
        hold.append(f"free disk {s.disk_free_gb:.1f} GB ({s.disk_free_frac:.0%}) below {cfg.hold_disk_gb:g} GB / "
                    f"{cfg.hold_disk_frac:.0%}")
    if s.heavy_gb > cfg.mem_budget_gb:
        hold.append(f"heavy processes use {s.heavy_gb:.1f} GB > budget {cfg.mem_budget_gb:g} GB")
    return Verdict("hold", tuple(hold)) if hold else Verdict("ok")


@dataclass
class Paused:
    pid: int
    command: str
    footprint_gb: float
    stopped_at: float
    term_at: float | None = None


@dataclass(frozen=True)
class Action:
    kind: str                          # stop / term / kill / resume / kill_job
    pid: int | None = None
    job_id: str | None = None
    attempt: str | None = None         # kill_job: the run killed
    why: str = ""
    command: str = ""
    footprint_gb: float = 0.0


@dataclass
class GuardState:
    paused: dict[int, Paused] = field(default_factory=dict)
    last_action_t: float | None = None
    ok_since: float | None = None
    # runs already killed, as (job id, attempt id): skipped while they die, but a requeued job's NEW run is policed
    # again (16 Dec: a per-job set let 181-profile's restart grow to 41.8 GB untouched)
    killed_runs: set = field(default_factory=set)
    job_killed_t: float | None = None  # when the latest of those was killed
    low_marks: tuple | None = None     # lowest memory_marks() of this run of job stops (cleared at ok)


def actionable(p: Proc, cfg: GuardConfig, protect: Iterable[int] = ()) -> bool:
    return (not p.registered and p.footprint_gb >= cfg.act_min_gb and p.pid not in set(protect)
            and re.search(cfg.ours, p.command) is not None and re.search(cfg.never, p.command) is None)


def decide(s: Snapshot, v: Verdict, cfg: GuardConfig, st: GuardState, running_newest_first: list[str],
           protect: Iterable[int] = (), alive: Callable[[int], bool] | None = None,
           attempts: dict[str, str] | None = None, watchers: Iterable[str] = (),
           spare: Iterable[int] = ()) -> list[Action]:
    """What to do now. Mutates `st` only for bookkeeping that doesn't depend on the action succeeding (ok_since).
    attempts: job id -> its running attempt id (a run already killed is skipped; a new run of that job is not).
    watchers: jobs that only watch a cloud machine; never killed unless one of their processes is heavy itself.
    spare: unregistered pids (a Battlesphere server with a game live) paused only once no queue job is left to kill,
    or at once if memory gets worse after the first of those kills. No watcher is killed ahead of them."""
    alive = alive or _alive
    acts: list[Action] = []
    now = s.t
    # forget paused processes that are gone
    for pid in [p for p in st.paused if not alive(p)]:
        st.paused.pop(pid, None)
    then = st.low_marks         # before this sample
    if v.level == "ok":
        st.low_marks = None
    elif then is not None:
        st.low_marks = _lower(then, memory_marks(s))
    if v.level == "ok":
        st.ok_since = now if st.ok_since is None else st.ok_since
        if now - st.ok_since >= cfg.resume_after_s:
            for p in list(st.paused.values()):
                if p.term_at is None:
                    acts.append(Action("resume", pid=p.pid, why=f"ok for {now - st.ok_since:.0f} s",
                                       command=p.command, footprint_gb=p.footprint_gb))
        return acts
    st.ok_since = None
    if v.level != "shed":
        return acts
    # escalate already-paused processes on their own clocks (not rate limited: they free memory, nothing else does)
    for p in list(st.paused.values()):
        if p.term_at is None and now - p.stopped_at >= cfg.term_after_s:
            acts.append(Action("term", pid=p.pid, why=f"still shedding {now - p.stopped_at:.0f} s after pause: "
                               + v.text, command=p.command, footprint_gb=p.footprint_gb))
        elif p.term_at is not None and now - p.term_at >= cfg.kill_after_s:
            acts.append(Action("kill", pid=p.pid, why="did not exit after SIGTERM", command=p.command,
                               footprint_gb=p.footprint_gb))
    if acts:
        return acts
    spare = set(spare)
    targets = [p for p in s.procs if p.pid not in st.paused and actionable(p, cfg, protect)]

    def stop(p: Proc, what: str) -> list[Action]:
        return [Action("stop", pid=p.pid, why=f"{what}; {v.text}", command=p.command, footprint_gb=p.footprint_gb)]

    # not rate limited: waiting for stopped jobs must never make the guard slower while memory is still going
    # the marks count only while a stopped job may still be exiting: after that they belong to an old episode
    waiting = st.job_killed_t is not None and now - st.job_killed_t < cfg.game_wait_s
    if targets and waiting and then is not None and all(p.pid in spare for p in targets) and _worse(then, s, cfg):
        return stop(targets[0], "Battlesphere with a game live, but memory got worse since queue jobs were stopped")
    if st.last_action_t is not None and now - st.last_action_t < cfg.act_interval_s:
        return acts
    for p in targets:
        if p.pid not in spare:
            return stop(p, "unregistered heavy process (not started by the queue)")
    attempts = attempts or {}
    for jid in running_newest_first:
        if (jid, attempts.get(jid)) in st.killed_runs:
            continue
        fp = sum(p.footprint_gb for p in s.procs if p.job_id == jid)
        if jid in watchers and (not fp or targets):    # never a watcher to spare a game: it may be a paid run
            continue
        if st.low_marks is None or not waiting:
            st.low_marks = memory_marks(s)
        first = " (before Battlesphere: a game is live)" if targets else ""
        return [Action("kill_job", job_id=jid, attempt=attempts.get(jid), why=f"newest queue job{first}; {v.text}",
                       footprint_gb=fp)]
    # a killed job still "running" hasn't given its memory back yet: the kill is only a request until the next tick
    dying = any((jid, attempts.get(jid)) in st.killed_runs for jid in running_newest_first) \
        and waiting
    if targets and not dying:     # only spared ones are left, and memory is still short
        return stop(targets[0], "Battlesphere with a game live, and no queue job left to stop")
    return acts


def memory_marks(s: Snapshot) -> tuple[int, float | None, float]:
    """(pressure rank, swap used GB or None when unreadable, heavy GB)."""
    return {"warn": 1, "critical": 2}.get(s.pressure, 0), s.swap_used_gb, s.heavy_gb


def _lower(a: tuple, b: tuple) -> tuple:
    return tuple(min((v for v in pair if v is not None), default=None) for pair in zip(a, b))


def _worse(then: tuple, s: Snapshot, cfg: GuardConfig) -> bool:
    rank, swap, heavy = memory_marks(s)
    swapped = swap is not None and then[1] is not None and swap - then[1] >= cfg.worse_gb
    return rank > then[0] or swapped or heavy - then[2] >= cfg.worse_gb


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


# ---------------------------------------------------------------------------------------------------------------------
# The guard the scheduler runs
# ---------------------------------------------------------------------------------------------------------------------
class MemGuard:
    """Samples the host and carries out decide()'s actions. Probes, signals and the job killer are injectable."""

    def __init__(self, root: Path, log_path: Path | None = None, cfg: GuardConfig | None = None,
                 out: Callable[[str], None] = print, kill_job: Callable[[str, str], None] | None = None,
                 event: Callable[[dict], None] | None = None,
                 swap_fn: Callable[[], tuple[float, float] | None] = probe_swap,
                 pressure_fn: Callable[[], str] = probe_pressure,
                 swapouts_fn: Callable[[], float | None] = probe_swapouts,
                 disk_fn: Callable[[Path], tuple[float, float]] = probe_disk,
                 procs_fn: Callable[[float, dict[int, str]], list[Proc]] | None = None,
                 ram_gb: float | None = None, signal_fn: Callable[[int, int], None] = os.kill,
                 alive_fn: Callable[[int], bool] = _alive, clock: Callable[[], float] = time.time):
        self.root = Path(root)
        self.log_path = log_path
        self.cfg = cfg or GuardConfig()
        self.out, self.kill_job, self.event = out, kill_job, event
        self.swap_fn, self.pressure_fn, self.disk_fn = swap_fn, pressure_fn, disk_fn
        self.swapouts_fn = swapouts_fn
        self._swapouts: list[tuple[float, float]] = []   # (time, bytes swapped out since boot) over the window
        self.procs_fn = procs_fn or (lambda min_gb, pg: list_procs(min_gb, pg))
        self.ram_gb = ram_gb if ram_gb is not None else probe_ram_gb()
        self.signal_fn, self.alive_fn, self.clock = signal_fn, alive_fn, clock
        self.st = GuardState()
        self.snapshot: Snapshot | None = None
        self.verdict = Verdict("ok")
        self._last_sample: float | None = None
        self._last_log: float | None = None
        self._last_text: str | None = None
        self.protect = {os.getpid(), os.getppid()}

    def sample(self, job_pgids: dict[int, str], force: bool = False) -> Snapshot:
        now = self.clock()
        if not force and self.snapshot is not None and self._last_sample is not None \
                and now - self._last_sample < self.cfg.sample_every_s:
            return self.snapshot
        sw = self.swap_fn()
        free, frac = self.disk_fn(self.root)
        procs = self.procs_fn(min(SMALL_GB, self.cfg.heavy_min_gb), job_pgids)
        job_gb: dict[str, float] = {}
        for p in procs:
            if p.job_id:
                job_gb[p.job_id] = job_gb.get(p.job_id, 0.0) + p.footprint_gb
        self.snapshot = Snapshot(t=now, ram_gb=self.ram_gb, pressure=self.pressure_fn(),
                                 swap_used_gb=None if sw is None else sw[1], disk_free_gb=free, disk_free_frac=frac,
                                 procs=tuple(p for p in procs if p.footprint_gb >= self.cfg.heavy_min_gb), job_gb=job_gb,
                                 swapout_mb_s=self._swapout_rate(now))
        self.verdict = assess(self.snapshot, self.cfg)
        self._last_sample = now
        return self.snapshot

    def _swapout_rate(self, now: float) -> float | None:
        """MB/s swapped out between the oldest sample in the window and now (needs at least a quarter window)."""
        cur = self.swapouts_fn()
        if cur is None:
            return None
        self._swapouts = [(t, b) for t, b in self._swapouts if now - t <= self.cfg.swapout_window_s and b <= cur]
        self._swapouts.append((now, cur))
        t0, b0 = self._swapouts[0]
        if now - t0 < self.cfg.swapout_window_s / 4:
            return None
        return (cur - b0) / (now - t0) / 1e6

    def hold_reason(self) -> str | None:
        """Why no new Mac job may start now (None: go ahead)."""
        if not self.cfg.enabled or self.verdict.level == "ok":
            return None
        return f"memory guard ({self.verdict.level}): {self.verdict.text}"

    def vm_gb(self) -> float | None:
        """Footprint of the device VM (0.0 when absent; None when not measured). needs_no_vm jobs wait on it."""
        if not self.cfg.enabled or self.snapshot is None:
            return None
        return round(sum(p.footprint_gb for p in self.snapshot.procs if re.search(self.cfg.vm, p.command)), 2)

    def unregistered_gb(self) -> list[tuple[int, float, str]]:
        """Unregistered heavy processes of ours (pid, GB, command) for the planner to budget around. System and app
        processes that only share our user (the Claude app's ~4 GB Virtualization VM) are the Mac's baseline: the
        guard's heavy total still counts them, but the planner doesn't reserve them forever (2026-12-15: the VM held
        every new Mac job, light ones included, until running jobs ended)."""
        if self.snapshot is None:
            return []
        return [(p.pid, p.footprint_gb, p.command) for p in self.snapshot.unregistered
                if re.search(self.cfg.ours, p.command) is not None]

    def step(self, job_pgids: dict[int, str], running_newest_first: list[str],
             attempts: dict[str, str] | None = None, watchers: Iterable[str] = ()) -> list[Action]:
        """Sample, assess, act. Returns the actions carried out."""
        if not self.cfg.enabled:
            return []
        s = self.sample(job_pgids)
        spare = self._live_games(s)

        def choose(spared: set[int]) -> list[Action]:
            return decide(s, self.verdict, self.cfg, self.st, running_newest_first, self.protect, self.alive_fn,
                          attempts, watchers, spare=spared)
        done = []
        for a in choose(spare):
            if self._do(a, s.t):
                done.append(a)
            elif a.kind == "kill_job" and spare:    # can't stop the job (a full disk, say): don't spare the server
                done += [b for b in choose(set()) if b.kind == "stop" and self._do(b, s.t)]
        if self.verdict.text != self._last_text:
            self.out(f"memguard: {self.verdict.level}: {self.verdict.text} | {self._summary(s)}")
            self._last_text = self.verdict.text
        if done or self._last_log is None or s.t - self._last_log >= self.cfg.log_every_s \
                or self.verdict.level != "ok":
            self._write({"utc": _utc(s.t), "level": self.verdict.level, "reasons": list(self.verdict.reasons),
                         **self._numbers(s), "actions": [a.__dict__ for a in done]})
            self._last_log = s.t
        return done

    # ---- internals ----------------------------------------------------------------------------------------------
    def _live_games(self, s: Snapshot) -> set[int]:
        """Pids of Battlesphere servers known to have a game live (spare_live_game); looked at only when shedding.
        Anything that goes wrong means none: the guard then acts as it would without the setting."""
        if not self.cfg.spare_live_game or self.verdict.level != "shed":
            return set()
        try:
            return {p.pid for p in s.unregistered
                    if battlesphere_state(p.command, self.root, self.clock()) == "live"}
        except Exception as exc:
            self.out(f"memguard: live-game check failed: {exc}")
            return set()

    def _do(self, a: Action, now: float) -> bool:
        what = f"pid {a.pid} ({a.footprint_gb:.1f} GB: {a.command[:160]})" if a.pid else f"job {a.job_id}"
        try:
            if a.kind == "stop":
                self.signal_fn(a.pid, signal.SIGSTOP)
                self.st.paused[a.pid] = Paused(a.pid, a.command, a.footprint_gb, stopped_at=now)
            elif a.kind == "term":
                self.signal_fn(a.pid, signal.SIGCONT)
                self.signal_fn(a.pid, signal.SIGTERM)
                if a.pid in self.st.paused:
                    self.st.paused[a.pid].term_at = now
            elif a.kind == "kill":
                self.signal_fn(a.pid, signal.SIGKILL)
                self.st.paused.pop(a.pid, None)
            elif a.kind == "resume":
                self.signal_fn(a.pid, signal.SIGCONT)
                self.st.paused.pop(a.pid, None)
            elif a.kind == "kill_job":
                if self.kill_job is None:
                    return False
                self.kill_job(a.job_id, f"memguard: {a.why}")
                self.st.killed_runs.add((a.job_id, a.attempt))
                self.st.job_killed_t = now
        except ProcessLookupError:
            self.st.paused.pop(a.pid or -1, None)
            return False
        except Exception as exc:
            self.out(f"memguard: {a.kind} {what} failed: {exc}")
            return False
        if a.kind in ("stop", "kill_job"):
            self.st.last_action_t = now
        verb = {"stop": "PAUSED (SIGSTOP)", "term": "STOPPING (SIGTERM)", "kill": "KILLED (SIGKILL)",
                "resume": "RESUMED (SIGCONT)", "kill_job": "KILLED"}[a.kind]
        self.out(f"memguard: {verb} {what}: {a.why}")
        if self.event is not None:
            try:
                self.event({"event": "memguard", "action": a.kind, "pid": a.pid, "job": a.job_id,
                            "footprint_gb": round(a.footprint_gb, 2), "command": a.command[:300], "why": a.why,
                            "utc": _utc(now)})
            except Exception:
                pass
        return True

    def _numbers(self, s: Snapshot) -> dict:
        return {"pressure": s.pressure, "swap_used_gb": None if s.swap_used_gb is None else round(s.swap_used_gb, 2),
                "swapout_mb_s": None if s.swapout_mb_s is None else round(s.swapout_mb_s, 1),
                "disk_free_gb": round(s.disk_free_gb, 1), "heavy_gb": round(s.heavy_gb, 2),
                "procs": [{"pid": p.pid, "gb": round(p.footprint_gb, 2), "job": p.job_id, "cmd": p.command[:200]}
                          for p in s.procs[:12]],
                "paused": sorted(self.st.paused)}

    def _summary(self, s: Snapshot) -> str:
        sw = "?" if s.swap_used_gb is None else f"{s.swap_used_gb:.1f}"
        top = ", ".join(f"{p.pid} {p.footprint_gb:.1f}G{'' if p.registered else ' UNQUEUED'}" for p in s.procs[:5])
        so = "" if s.swapout_mb_s is None else f" (out {s.swapout_mb_s:.0f} MB/s)"
        return (f"pressure {s.pressure}, swap {sw} GB{so}, disk free {s.disk_free_gb:.0f} GB, heavy {s.heavy_gb:.1f} GB"
                + (f" [{top}]" if top else ""))

    def _write(self, rec: dict) -> None:
        if self.log_path is None:
            return
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            if self.log_path.exists() and self.log_path.stat().st_size > self.cfg.log_max_bytes:
                self.log_path.replace(self.log_path.with_suffix(self.log_path.suffix + ".1"))   # keep one old file
            with self.log_path.open("a") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass


def log_peaks(path: Path | str) -> dict[str, tuple[float, str]]:
    """job id -> (largest summed footprint in GB, utc of that sample) over a memguard.jsonl log. Counts only the
    processes the log lists (heavy ones, >= heavy_min_gb each, top 12), so a job of many small workers reads low."""
    out: dict[str, tuple[float, str]] = {}
    try:
        fh = open(path)
    except OSError:
        return out
    with fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            per: dict[str, float] = {}
            for p in rec.get("procs") or []:
                if p.get("job"):
                    per[p["job"]] = per.get(p["job"], 0.0) + float(p.get("gb") or 0)
            for jid, gb in per.items():
                if gb > out.get(jid, (0.0, ""))[0]:
                    out[jid] = (round(gb, 2), str(rec.get("utc", "")))
    return out


def _utc(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def running_job_pgids(queue_path: Path | str) -> dict[int, str]:
    """pgid -> job id for running local (non-Kaggle, non-Modal) jobs in QUEUE.json, as the scheduler passes them.
    The read-only CLI used to pass {} and so flagged every queue job's process as UNQUEUED ("would pause")."""
    try:
        data = json.loads(Path(queue_path).read_text())
    except (OSError, ValueError):
        return {}
    jobs = data.get("jobs", []) if isinstance(data, dict) else data
    out = {}
    for j in jobs:
        res = "agent" if j.get("kind") == "code" else str(j.get("resource", "mac-cpu"))
        if j.get("status") != "running" or not j.get("pgid") or res.startswith(("kaggle", "modal")):
            continue
        try:
            out[int(j["pgid"])] = j["id"]
        except (TypeError, ValueError):
            pass
    return out


def main(argv: list[str] | None = None) -> int:
    """`python3 organic/expq/hostmem.py`: print what the guard sees now (read-only).
    `... --disk-check`: for job scripts; exit 1 if free disk is under the queue's hold line (hold_disk_gb)."""
    argv = sys.argv[1:] if argv is None else argv
    root = Path(__file__).resolve().parents[2]
    cfg = GuardConfig.from_queue(root / "experiments" / "QUEUE.json")
    if "--disk-check" in argv:
        free = probe_disk(root)[0]
        if free < cfg.hold_disk_gb:
            print(f"only {free:.1f} GB free, the queue's line is {cfg.hold_disk_gb:g} GB", file=sys.stderr)
            return 1
        return 0
    g = MemGuard(root=root, cfg=cfg)
    s = g.sample(running_job_pgids(root / "experiments" / "QUEUE.json"), force=True)
    print(f"level: {g.verdict.level}: {g.verdict.text}")
    print(g._summary(s))
    for p in s.procs:
        mark = "" if p.registered else ("  <- would pause" if actionable(p, cfg) else "  (not ours: never touched)")
        print(f"  {p.pid:>7} {p.footprint_gb:6.2f} GB  {p.command[:110]}{mark}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
