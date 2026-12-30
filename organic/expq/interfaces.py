"""Frozen contracts between the queue modules (exp 171, phase 0). Owned by the lead; builders code against these and
do not change them without the lead's agreement. Prose version with the job-field table: INTERFACES.md.

Two interfaces:

1. The planner is a pure function `planner.plan(state: QueueState, now: float) -> Plan`. No I/O, no clock reads, no
   randomness: the same state and time always give the same plan. The scheduler builds QueueState from QUEUE.json,
   LOCKS.tsv, adapter polls and host probes, then carries out the Plan.

2. Every executor implements `Adapter` (start / poll / collect / stop / adopt). Adapters never write QUEUE.json
   (LocalAdapter writes its own LOCKS.tsv rows, through locks.py only). They return runtime-field patches (keys in
   store.RUNTIME_FIELDS only) and the scheduler persists them with the store.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping

# ---------------------------------------------------------------------------------------------------------------------
# Resources
# ---------------------------------------------------------------------------------------------------------------------
# Resource names as they appear in a job's "resource" field. Unchanged from today; nothing is renamed.
MAC_CPU = "mac-cpu"            # Mac CPU job; packs by cores/mem when annotated, else takes the whole Mac
MAC_GPU = "mac-gpu"            # GPU job that also leans on the CPU: always exclusive
MAC_NPU = "mac-npu"            # side slot (Neural Engine), beside CPU jobs, no CPU lock claim
MAC_GPU_SIDE = "mac-gpu-side"  # side slot (GPU), beside CPU jobs, no CPU lock claim
LOCAL_LIGHT = "local-light"    # packing, uploads, write-ups, collects: own slots, ~0.5 core each
KAGGLE_CPU = "kaggle-cpu"
KAGGLE_GPU = "kaggle-gpu"
MODAL_CPU = "modal-cpu"
MODAL_GPU = "modal-gpu"
AGENT = "agent"                # `kind: "code"` jobs (an agent writes code): own slot, 1 Mac core, never timing

Resource = Literal["mac-cpu", "mac-gpu", "mac-npu", "mac-gpu-side", "local-light", "kaggle-cpu", "kaggle-gpu",
                   "modal-cpu", "modal-gpu", "agent"]


@dataclass(frozen=True)
class Capacities:
    """What the scheduler may hand out at once (exp 171 §2.3-2.7; 133's 4-match-process memory rule; exp 163)."""
    mac_cores: float = 10.0
    mac_mem_gb: float = 13.0         # of 16 GB, the rest for the OS and agents
    match_procs: int = 4             # play-out match processes across all Mac jobs
    light_slots: int = 2             # local-light jobs at once
    light_cores_each: float = 0.0    # control jobs (launchers, uploads): not counted against mac_cores (2026-12-15)
    npu_slots: int = 1               # mac-npu side jobs
    gpu_side_slots: int = 1          # mac-gpu-side side jobs
    kaggle_cpu_sessions: int = 5     # free Kaggle CPU sessions, shared by all Kaggle CPU jobs (exp 163)
    kaggle_gpu_sessions: int = 1
    modal_enabled: bool = False      # Modal adapter stays disabled until 135 settles (exp 171 §8)
    modal_starts_per_tick: int = 3   # Modal app creates per scheduler tick (16 Dec: 8 in one tick hit Modal's rate limit)
    modal_slots: int = 0
    agent_slots: int = 0             # `agent` (kind "code") jobs at once; 0 until phase 2 has an executor for them
    agent_cores_each: float = 1.0    # counted against mac_cores


@dataclass(frozen=True)
class HostState:
    """Host probes taken by the scheduler before planning (side-slot guard, 'no new starts under memory pressure')."""
    mem_pressure: Literal["normal", "warn", "critical"] = "normal"
    mem_pressure_warn_since: float | None = None   # epoch seconds when "warn" began, else None
    thermal: Literal["nominal", "fair", "serious", "critical"] = "nominal"
    swapouts_rising: bool = False
    cpu_speed_limited: bool = False
    guard_block: str | None = None   # hostmem.MemGuard: swap / disk / measured footprint say no new Mac jobs
    vm_gb: float | None = None       # device VM footprint (None: not measured); jobs with needs_no_vm wait on it
    no_vm_max_gb: float = 1.0        # ... until it is at most this (job field no_vm_max_gb overrides)


# ---------------------------------------------------------------------------------------------------------------------
# State given to the planner
# ---------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class JobView:
    """One job as the planner sees it. `spec` and `runtime` partition the job dict by store.RUNTIME_FIELDS.

    order: index in QUEUE.json (file order is the priority; optional spec 'priority' only reorders among ready jobs).
    est_wall_s: the scheduler's estimate of the job's run time if known (else None); backfill decisions use the wall
    cap ('wall_cap_h'), never this estimate (exp 171 §8).
    blocked: reasons from outside the planner's knowledge that stop this job starting now (LOCKS.tsv conflicts from a
    non-queue lock, stale build, owned by a live legacy runner, ...). Empty tuple = not blocked.
    """
    id: str
    order: int
    spec: Mapping[str, Any]
    runtime: Mapping[str, Any]
    est_wall_s: float | None = None
    blocked: tuple[str, ...] = ()

    @property
    def status(self) -> str:
        return str(self.runtime.get("status", "pending"))


@dataclass(frozen=True)
class Allocation:
    """Resources held by one running job (ours or foreign)."""
    job_id: str
    resource: str
    cores: float = 0.0
    mem_gb: float = 0.0
    match_procs: int = 0
    slots: int = 0                  # light / side / Kaggle sessions / Modal slots held
    exclusive: bool = False         # holds the whole Mac
    memory_only: bool = False       # holds its mem_gb and nothing else (an idle Battlesphere server)
    started_at: float = 0.0         # epoch seconds
    cap_end_at: float | None = None # started_at + wall cap: the latest it can hold the resources
    live_procs: int | None = None   # worker processes alive now (straggler release; None = unknown)
    peak_procs: int | None = None   # most worker processes seen; release only after the peak, with debounce
    foreign: bool = False           # running with no attempt_id, or a non-queue LOCKS.tsv claim: never touched
    procs_low_since: float | None = None  # epoch s since live_procs has stayed below peak_procs (straggler debounce;
                                          # set by the scheduler, None = not below peak). Added in phase 1 (planner).


@dataclass(frozen=True)
class QueueState:
    """Everything the planner needs; built fresh by the scheduler each tick."""
    jobs: tuple[JobView, ...]                 # every job in file order, any status
    capacities: Capacities
    running: tuple[Allocation, ...]           # our own running jobs (have an attempt_id)
    foreign: tuple[Allocation, ...]           # foreign running jobs and non-queue lock claims: count as busy
    host: HostState = HostState()
    run_unapproved: bool = False              # legacy filter: also consider approved=false jobs
    only: tuple[str, ...] = ()                # legacy filter: id prefixes; empty = all
    draining: bool = False                    # `drain`: plan no new starts


# ---------------------------------------------------------------------------------------------------------------------
# Planner output
# ---------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Start:
    """Start this job now with this allocation. For Kaggle jobs, `shards` lists the shard indices to push now (one
    per free session); later ticks hand out the rest."""
    job_id: str
    alloc: Allocation
    shards: tuple[int, ...] = ()


@dataclass(frozen=True)
class Reservation:
    """Conservative backfill: the first ready job that doesn't fit is promised these resources at `at` (epoch
    seconds, from running jobs' cap ends). A later job may start before it only if it fits now and either ends (by
    its wall cap) before `at` or leaves the reserved resources free."""
    job_id: str
    resource: str
    at: float
    cores: float = 0.0
    mem_gb: float = 0.0
    match_procs: int = 0
    slots: int = 0


@dataclass(frozen=True)
class Plan:
    starts: tuple[Start, ...] = ()
    reservations: tuple[Reservation, ...] = ()
    notes: tuple[str, ...] = ()               # human-readable reasons (why waiting, what was skipped), for --plan-only


# ---------------------------------------------------------------------------------------------------------------------
# Adapter protocol
# ---------------------------------------------------------------------------------------------------------------------
RuntimePatch = dict  # keys must be in store.RUNTIME_FIELDS; the scheduler rejects anything else
# Additive (local builder, phase 1): runtime keys LocalAdapter.start returns besides pid/pgid, for adoption after a
# restart (pid-reuse check by process start time; own LOCKS.tsv row by identity). store.RUNTIME_FIELDS must include them.
LOCAL_RUNTIME_FIELDS = frozenset({"proc_start", "lock_track", "lock_started_utc"})


@dataclass
class StartResult:
    ok: bool
    runtime: RuntimePatch = field(default_factory=dict)   # e.g. pid, pgid, shards_state ("pushing" written first)
    reason: str = ""                                      # why not ok (becomes fail_reason)


@dataclass
class PollResult:
    state: Literal["running", "exited", "lost"]
    runtime: RuntimePatch = field(default_factory=dict)   # e.g. cpu_s, shards_state
    live_procs: int | None = None
    last_activity: float | None = None                    # newest output mtime, for the stall watchdog
    note: str = ""


@dataclass
class CollectResult:
    """Called once after poll() says 'exited': fetch outputs, read the exit code. The scheduler then evaluates the
    gate (gates.evaluate_gate) and writes the terminal status."""
    rc: int
    reason: str                                           # "ok", "exit_<rc>", "wall_cap", "stalled", "cpu_cap", ...
    runtime: RuntimePatch = field(default_factory=dict)


@dataclass
class AdoptResult:
    """On scheduler start, for each running job with our attempt id: keep watching it, or mark it failed."""
    adopted: bool
    runtime: RuntimePatch = field(default_factory=dict)
    reason: str = ""                                      # e.g. "orphaned: <log tail>"


class Adapter(ABC):
    """Executor for one family of resources. All methods return quickly (no blocking waits on a job); slow I/O such as
    Kaggle pushes and downloads runs off the main loop inside the adapter. `job` is the job dict as in QUEUE.json
    (spec + runtime). Adapters never see or touch foreign jobs (running without attempt_id)."""

    name: str = ""
    resources: tuple[str, ...] = ()

    @abstractmethod
    def start(self, job: dict[str, Any], alloc: Allocation | dict[str, Any]) -> StartResult:
        """Launch the job (or the shards in the Start) within the allocation."""

    @abstractmethod
    def poll(self, job: dict[str, Any]) -> PollResult:
        """Report whether the job is still running, plus progress/accounting."""

    @abstractmethod
    def collect(self, job: dict[str, Any]) -> CollectResult:
        """After exit: gather outputs and the exit code."""

    @abstractmethod
    def stop(self, job: dict[str, Any], reason: str, leave_running: bool = False) -> None:
        """Stop the job (caps, guard, drain). leave_running=True detaches only (scheduler SIGTERM/SIGHUP)."""

    @abstractmethod
    def adopt(self, job: dict[str, Any]) -> AdoptResult:
        """Re-attach after a scheduler restart (pid/pgid + start time locally; shards_state / slug on Kaggle)."""
