"""Queue file store: load, save, locked read-modify-write, claim and per-attempt save (exp 137, 148, 171).

Every write to QUEUE.json goes through `mutate_queue` (lock QUEUE.json.lock, reload, change, atomic replace). No code
path saves a whole-file copy loaded earlier. The scheduler writes only RUNTIME_FIELDS; people and other sessions write
only spec fields (everything else). See INTERFACES.md.

Owner in phase 1: the store + CLI builder.
"""
from __future__ import annotations

import calendar
import contextlib
import dataclasses
import datetime as dt
import fcntl
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, TypeVar

from .interfaces import Capacities

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_QUEUE = ROOT / "experiments" / "QUEUE.json"
DEFAULT_LOCKS = ROOT / "experiments" / "LOCKS.tsv"
DEFAULT_AUDIT_LOCK = ROOT / "experiments" / ".audit.lock"
RUN_LOGGED = ROOT / "experiments" / "run_logged.sh"
AUDIT_PY = ROOT / "experiments" / "audit.py"

# Status strings stay exactly as today (exp 171 §8); detail goes in fail_reason / skip_reason.
STATUSES = ("pending", "running", "done", "failed", "skipped", "disabled")
TERMINAL_STATUSES = {"done", "failed", "skipped", "disabled"}

# Field ownership (exp 171 §2.2). The scheduler writes only RUNTIME_FIELDS; everything else in a job is spec, written
# by people and other sessions (under the lock). A save patches only its own fields on the current file.
RUNTIME_FIELDS = frozenset({
    "status", "attempt_id", "pid", "pgid", "started_utc", "finished_utc", "wall_s", "cpu_s", "exit_code",
    "gate_result", "fail_reason", "skip_reason", "handoff_s", "shards_state",
    # LocalAdapter identity for adoption after a restart (interfaces.LOCAL_RUNTIME_FIELDS)
    "proc_start", "lock_track", "lock_started_utc",
    "ready_since",       # a job with give_way_min: since when it has been approved with its dependencies done
})
# Attempt ids claimed by the legacy serial path (execute_job: bare `exp_queue.py`, hand_chain.py) start with this.
# The packing scheduler treats such a running job as foreign (it can't adopt it: no pid is recorded).
LEGACY_ATTEMPT_PREFIX = "legacy-"
# The subset today's save_job copies (Codex's 3c5f2b8). Kept separate so the legacy path stays byte-identical.
LEGACY_RUNTIME_FIELDS = frozenset({
    "status", "attempt_id", "started_utc", "finished_utc", "wall_s", "handoff_s", "exit_code", "gate_result",
    "fail_reason", "skip_reason",
})
# Spec fields that only explicit approval may set; a generic `edit` must refuse them (exp 171 §8).
PROTECTED_SPEC_FIELDS = frozenset({"approved_cost_usd", "retry_no_machine"})
NO_MACHINE = 75          # a Colab controller's exit code when it ended only because no machine was free
MAX_NO_MACHINE = 5
# Runtime fields cleared by --reset.
RESET_FIELDS = ("attempt_id", "started_utc", "finished_utc", "wall_s", "exit_code", "gate_result", "fail_reason",
                "skip_reason", "handoff_s")

# ---------------------------------------------------------------------------------------------------------------------
# Test-mode guard (exp 171 §3): with QUEUE_TEST=1, nothing may write into the live checkout's experiments/ folder.
# ---------------------------------------------------------------------------------------------------------------------
LIVE_ROOT = Path(os.environ.get("QUEUE_LIVE_ROOT", str(Path.home() / "Projects/mtg-rl")))


class LivePathError(RuntimeError):
    """Raised in test mode (QUEUE_TEST=1) when a queue, locks, audit-lock or root path points at the live checkout."""


def in_test_mode() -> bool:
    return os.environ.get("QUEUE_TEST", "") not in ("", "0")


def _real(p: Path | str) -> Path:
    return Path(os.path.realpath(os.path.expanduser(str(p))))


def is_live_path(p: Path | str) -> bool:
    """True if p is the live checkout's root or lies inside its experiments/ folder (symlinks resolved)."""
    live = _real(LIVE_ROOT)
    rp = _real(p)
    exp = live / "experiments"
    return rp == live or rp == exp or exp in rp.parents


def guard_test_path(p: Path | str, what: str = "path") -> None:
    """In test mode, refuse a path that resolves into the live checkout (no-op otherwise)."""
    if in_test_mode() and is_live_path(p):
        raise LivePathError(f"QUEUE_TEST=1 refuses live {what}: {p} (resolves into {LIVE_ROOT})")


# ---------------------------------------------------------------------------------------------------------------------
# Basic helpers
# ---------------------------------------------------------------------------------------------------------------------
def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_path(p: str | Path, root: Path = ROOT) -> Path:
    path = Path(os.path.expanduser(str(p)))
    return path if path.is_absolute() else (root / path)


def display_path(p: str | Path, root: Path = ROOT) -> str:
    """Path as written into repo files (LOCKS.tsv): repo-relative under root, else ~/... under home, else as is.
    Keeps home paths out of committed files (AGENTS.md §3)."""
    path = Path(os.path.expanduser(str(p)))
    if not path.is_absolute():
        return str(p)
    for base, prefix in ((Path(root), ""), (Path.home(), "~/")):
        try:
            return prefix + str(path.relative_to(base))
        except ValueError:
            pass
    return str(path)


def atomic_write(path: Path, text: str) -> None:
    guard_test_path(path, "write target")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


@contextlib.contextmanager
def file_lock(lock_path: Path):
    guard_test_path(lock_path, "lock file")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


@contextlib.contextmanager
def upgrade_gate(root: Path):
    """False while tools/upgrade is working: no Mac job may start then. Held (shared) while a job is claimed, so the two
    cannot cross. It is a flock, so it goes when the upgrade and its children exit, however they end."""
    path = root / "experiments/.upgrade.lock"
    try:
        fh = path.open("a")
    except OSError:
        yield True
        return
    with fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def load_queue(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or "jobs" not in data:
        raise ValueError(f"Invalid queue file {path}: expected top-level object with 'jobs'")
    return data


def archive_path(path: Path) -> Path:
    return path.with_name(f"{path.stem}.archive.json")


def archived_jobs(path: Path) -> list[dict[str, Any]]:
    p = archive_path(path)
    return load_queue(p)["jobs"] if p.exists() else []


def save_archive(path: Path, jobs: list[dict[str, Any]]) -> None:
    """Save historical records while the live queue lock is held."""
    save_queue(archive_path(path), {"version": 1, "jobs": jobs})


def load_history(path: Path) -> dict[str, Any]:
    """Read archived and live jobs; live wins if an archive transaction was interrupted."""
    data = load_queue(path)
    live = {j["id"] for j in data["jobs"]}
    data["jobs"] = [j for j in archived_jobs(path) if j["id"] not in live] + data["jobs"]
    return data


def restore_dependencies(path: Path, data: dict[str, Any], ids: list[str]) -> int:
    """Bring archived ancestors into the live queue while its lock is held.

    Archive copies remain as backups; live records take precedence in history.
    """
    live = {j["id"] for j in data["jobs"]}
    archive = {j["id"]: j for j in archived_jobs(path)}
    restored = set()
    def visit(jid):
        if jid in live or jid in restored or jid not in archive:
            return
        restored.add(jid)
        for dependency in archive[jid].get("depends_on", []):
            visit(dependency)
    for jid in ids:
        visit(jid)
    data["jobs"] = [j for jid, j in archive.items() if jid in restored] + data["jobs"]
    return len(restored)


def save_queue(path: Path, data: dict[str, Any]) -> None:
    atomic_write(path, json.dumps(data, indent=2) + "\n")


T = TypeVar("T")


def mutate_queue(path: Path, change: Callable[[dict[str, Any]], T]) -> T:
    """Run a short read-modify-write transaction across queue processes."""
    with file_lock(path.with_name(path.name + ".lock")):
        data = load_queue(path)
        result = change(data)
        save_queue(path, data)
        return result


# ---------------------------------------------------------------------------------------------------------------------
# Dependency state (pure functions on the job list; used by claim/save and by the planner)
# ---------------------------------------------------------------------------------------------------------------------
def cascade_skips(jobs: list[dict[str, Any]]) -> list[str]:
    """Mark pending jobs whose dependencies failed or were skipped as 'skipped'."""
    by_id = {j["id"]: j for j in jobs}
    skipped_now: list[str] = []
    changed = True
    while changed:
        changed = False
        for j in jobs:
            if j.get("status", "pending") != "pending":
                continue
            for dep_id in j.get("depends_on", []):
                dep = by_id.get(dep_id)
                if dep is None:
                    j["status"] = "skipped"
                    j["skip_reason"] = f"unknown dependency '{dep_id}'"
                    skipped_now.append(j["id"])
                    changed = True
                    break
                ds = dep.get("status", "pending")
                if ds in ("failed", "skipped", "disabled"):
                    j["status"] = "skipped"
                    j["skip_reason"] = f"upstream '{dep_id}' {ds}"
                    skipped_now.append(j["id"])
                    changed = True
                    break
                if ds == "done" and dep.get("gate_result") and not dep["gate_result"].get("passed", True):
                    j["status"] = "skipped"
                    j["skip_reason"] = f"upstream gate failed on '{dep_id}'"
                    skipped_now.append(j["id"])
                    changed = True
                    break
    return skipped_now


def deps_satisfied(job: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> bool:
    for dep_id in job.get("depends_on", []):
        dep = by_id.get(dep_id)
        if dep is None or dep.get("status") != "done":
            return False
        gr = dep.get("gate_result")
        if gr is not None and not gr.get("passed", True):
            return False
    return True


def is_foreign(job: dict[str, Any]) -> bool:
    """A running job with no attempt_id, or with an attempt id claimed by the legacy serial path (LEGACY_ATTEMPT_PREFIX:
    bare exp_queue.py, hand_chain.py importing execute_job), belongs to another runner: never adopted, failed or
    restarted, and its resources count as busy (exp 171 §8 blocker 1)."""
    att = job.get("attempt_id")
    return job.get("status") == "running" and (not att or str(att).startswith(LEGACY_ATTEMPT_PREFIX))


# ---------------------------------------------------------------------------------------------------------------------
# Claim and save (Codex's attempt ids, 3c5f2b8)
# ---------------------------------------------------------------------------------------------------------------------
def new_attempt_id(legacy: bool = False) -> str:
    return (f"{LEGACY_ATTEMPT_PREFIX}{os.getpid()}-" if legacy else "") + uuid.uuid4().hex


def claim_job(path: Path, snapshot: dict[str, Any], run_unapproved: bool = False,
              legacy: bool = False) -> dict[str, Any] | None:
    """Only the runner that claims this attempt may launch it. legacy=True (the serial execute_job path) tags the
    attempt id so the packing scheduler sees the job as foreign."""
    def change(data):
        jobs = {j["id"]: j for j in data["jobs"]}
        current = jobs.get(snapshot["id"])
        if current != snapshot or current.get("status", "pending") != "pending":
            return None
        if not run_unapproved and not current.get("approved", False):
            return None
        if not deps_satisfied(current, jobs):
            return None
        current.update(status="running", attempt_id=new_attempt_id(legacy), started_utc=utc_now())
        current.pop("fail_reason", None)
        current.pop("skip_reason", None)
        return dict(current)

    return mutate_queue(path, change)


def save_job(path: Path, job: dict[str, Any]) -> list[str]:
    """Publish the current attempt's outcome while preserving concurrent edits."""
    runtime_keys = LEGACY_RUNTIME_FIELDS

    def change(data):
        current = next((j for j in data["jobs"] if j["id"] == job["id"]), None)
        if current is None:
            print(f"[queue] WARNING: save_job dropped the result of {job['id']} (status {job.get('status')!r}): "
                  f"the job is no longer in {path}", file=sys.stderr, flush=True)
            return []
        attempt = job.get("attempt_id")
        if attempt != current.get("attempt_id") or (attempt and current.get("status") != "running"):
            print(f"[queue] WARNING: save_job dropped the result of {job['id']} (status {job.get('status')!r}, "
                  f"attempt {attempt}): the file now has attempt {current.get('attempt_id')} with status "
                  f"{current.get('status')!r}, so another runner or a reset owns this job", file=sys.stderr,
                  flush=True)
            return []
        for k in runtime_keys:
            if k in job:
                current[k] = job[k]
            else:
                current.pop(k, None)
        return cascade_skips(data["jobs"])

    return mutate_queue(path, change)


# ---------------------------------------------------------------------------------------------------------------------
# Field-owned writers (exp 171 §2.2). Every function takes the queue lock through mutate_queue and touches only its own
# fields of the file as it is now.
# ---------------------------------------------------------------------------------------------------------------------
DEFAULT_PIDFILE = ROOT / "experiments" / ".queue-runner.pid"
ACTIVE_STATUSES = frozenset({"running", "running-external"})


def _find(data: dict[str, Any], job_id: str) -> dict[str, Any] | None:
    return next((j for j in data["jobs"] if j.get("id") == job_id), None)


def patch_runtime(path: Path, job_id: str, attempt_id: str, fields: dict[str, Any]) -> bool:
    """Scheduler-only write: set (or, for value None, remove) runtime fields of job_id if its attempt_id still matches
    and it is still running. Raises ValueError for any key outside RUNTIME_FIELDS. On mismatch writes nothing, logs a
    WARNING to stderr and returns False. Runs cascade_skips when the patch sets a terminal status."""
    bad = sorted(set(fields) - RUNTIME_FIELDS)
    if bad:
        raise ValueError(f"patch_runtime: not runtime fields: {bad}")
    if "attempt_id" in fields and fields["attempt_id"] != attempt_id:
        raise ValueError("patch_runtime: cannot change attempt_id (claim_job owns it)")
    if not attempt_id:
        raise ValueError("patch_runtime: attempt_id required (jobs without one are foreign)")

    def change(data):
        cur = _find(data, job_id)
        if cur is None:
            print(f"[queue] WARNING: patch_runtime dropped {sorted(fields)} for {job_id}: the job is no longer in "
                  f"{path}", file=sys.stderr, flush=True)
            return False
        if cur.get("attempt_id") != attempt_id or cur.get("status") != "running":
            print(f"[queue] WARNING: patch_runtime dropped {sorted(fields)} for {job_id} (attempt {attempt_id}): the "
                  f"file now has attempt {cur.get('attempt_id')} with status {cur.get('status')!r}, so another "
                  f"runner or a reset owns this job", file=sys.stderr, flush=True)
            return False
        for k, v in fields.items():
            if v is None:
                cur.pop(k, None)
            else:
                cur[k] = v
        if fields.get("status") in TERMINAL_STATUSES:
            cascade_skips(data["jobs"])
        return True

    return mutate_queue(path, change)


def _check_spec_keys(keys, what: str, allow_protected: bool = False) -> None:
    rt = sorted(set(keys) & RUNTIME_FIELDS)
    if rt:
        raise ValueError(f"{what}: refusing runtime fields {rt} (the scheduler owns them)")
    prot = sorted(set(keys) & PROTECTED_SPEC_FIELDS)
    if prot and not allow_protected:
        raise ValueError(f"{what}: refusing protected fields {prot}; set them with an explicit approval "
                         f"(--approve-cost USD, --retry-no-machine N)")


def add_job(path: Path, job: dict[str, Any], after: str | None = None, approve_cost_usd: float | None = None) -> None:
    """Append a job (spec fields only; runtime fields other than status='pending' refused), or insert it right after
    job `after`. Refuses a duplicate id. approved_cost_usd only via the explicit approve_cost_usd argument."""
    job = dict(job)
    if not job.get("id"):
        raise ValueError("add_job: job needs an id")
    status = job.pop("status", "pending")
    if status != "pending":
        raise ValueError(f"add_job: new job {job['id']} must have status pending, got {status!r}")
    _check_spec_keys(job, "add_job")
    if approve_cost_usd is not None:
        job["approved_cost_usd"] = float(approve_cost_usd)
    job["status"], job["added_utc"] = "pending", utc_now()

    def change(data):
        if _find(data, job["id"]) is not None or any(j["id"] == job["id"] for j in archived_jobs(path)):
            raise ValueError(f"add_job: duplicate id {job['id']}")
        restore_dependencies(path, data, list(job.get("depends_on", [])) + ([after] if after else []))
        if after is None:
            data["jobs"].append(job)
            return
        for k, j in enumerate(data["jobs"]):
            if j.get("id") == after:
                data["jobs"].insert(k + 1, job)
                return
        raise ValueError(f"add_job: unknown --after job {after}")

    mutate_queue(path, change)


def add_jobs(path: Path, jobs: list[dict[str, Any]], after: str | None = None) -> None:
    """Add checked jobs in one transaction: all of them or, on any clash, none (autopilot.py)."""
    def change(data):
        have = {j["id"] for j in data["jobs"]} | {j["id"] for j in archived_jobs(path)}
        clash = [j["id"] for j in jobs if j["id"] in have]
        if clash:
            raise ValueError(f"already in the queue: {', '.join(clash)}")
        restore_dependencies(path, data, [d for j in jobs for d in j.get("depends_on", [])] + ([after] if after else []))
        at = len(data["jobs"])
        if after is not None:
            at = next((k + 1 for k, j in enumerate(data["jobs"]) if j["id"] == after), None)
            if at is None:
                raise ValueError(f"no job {after} to place them after")
        data["jobs"][at:at] = [{**j, "status": "pending", "added_utc": utc_now()} for j in jobs]
    mutate_queue(path, change)


def resume_attempt(path: Path, job_id: str, attempt_id: str, why: str, count: str = "auto_restarts", killed: bool = False) -> bool:
    """Put our own ended attempt back to pending in one step, so nothing behind it is skipped in between.
    killed: it was stopped with --requeue (or by the memory guard), which no count of restarts limits."""
    def change(data):
        cur = _find(data, job_id)
        if cur is None or cur.get("attempt_id") != attempt_id or cur.get("status") != "running" or bool(cur.get("kill_requested")) != killed:
            return False
        _clear_runtime(cur)
        cur["status"] = "pending"
        if not killed:
            cur[count] = int(cur.get(count) or 0) + 1
        cur["last_restart"] = f"{utc_now()} {why}"[:200]
        if cur.get("approved") and data.get("experiments"):
            from . import budget
            over = budget.over(data, archived_jobs(path), cur)
            if over:                        # one more run would go beyond the hours its experiment was given
                cur["approved"], cur["needs_approval"] = False, [*(cur.get("needs_approval") or []), over]
        return True
    return mutate_queue(path, change)


def retry_job(path: Path, job_id: str, refuse: Any = None) -> list[str]:
    """Reset a failed job, and every job that was skipped only because of it. Returns the ids put back to pending.
    refuse(data, ids): looks at the queue as it would be; a reason it returns is raised, and nothing changes."""
    def change(data):
        cur = _find(data, job_id)
        if cur is None or cur.get("status") not in ("failed", "skipped"):
            raise ValueError(f"{job_id} is {cur.get('status') if cur else 'not in the queue'}, not failed")
        if cur.get("replaced_by"):
            raise ValueError(f"{job_id} was replaced by {cur['replaced_by']}")
        back = [job_id]
        for jid in back:
            job = _find(data, jid)
            _clear_runtime(job)
            job["status"] = "pending"
            back += [j["id"] for j in data["jobs"] if j.get("status") == "skipped" and j["id"] not in back
                     and str(j.get("skip_reason", "")).startswith((f"upstream '{jid}'", f"upstream gate failed on '{jid}'"))]
        cascade_skips(data["jobs"])        # one of them may wait on another job that failed too
        back = [i for i in back if _find(data, i)["status"] == "pending"]
        why = refuse(data, back) if refuse else None
        if why:
            raise ValueError(why)
        return back
    return mutate_queue(path, change)


def edit_job(path: Path, job_id: str, changes: dict[str, Any], unset: tuple[str, ...] = (),
             approve_cost_usd: float | None = None) -> None:
    """Change spec fields of one job. Refuses RUNTIME_FIELDS, 'id' and PROTECTED_SPEC_FIELDS (approved_cost_usd is set
    only through approve_cost_usd, the explicit approval path)."""
    _check_spec_keys(list(changes) + list(unset), "edit_job")
    if "id" in changes or "id" in unset:
        raise ValueError("edit_job: cannot change a job's id")
    if "approved_cost_usd" in changes:
        raise ValueError("edit_job: approved_cost_usd needs approve_cost_usd=")

    def change(data):
        cur = _find(data, job_id)
        if cur is None:
            raise ValueError(f"edit_job: unknown job {job_id}")
        restore_dependencies(path, data, list(changes.get("depends_on", [])))
        cur.update(changes)
        if "approved" in changes or "approved" in unset:
            drop_allowance(cur)
            cur.pop("held_by_hand", None)
            if not changes.get("approved"):
                cur["held_by_hand"] = True         # its experiment's budget must not approve it again
        for k in unset:
            cur.pop(k, None)
        if approve_cost_usd is not None:
            cur["approved_cost_usd"] = float(approve_cost_usd)

    mutate_queue(path, change)


def move_job(path: Path, job_id: str, after: str | None = None, before: str | None = None) -> None:
    """Move a job in file order (the priority): right after job `after`, right before job `before`, or to the front
    when neither is given."""
    if after is not None and before is not None:
        raise ValueError("move_job: give after or before, not both")
    if job_id in (after, before):
        raise ValueError("move_job: cannot move a job relative to itself")

    def change(data):
        jobs = data["jobs"]
        cur = _find(data, job_id)
        if cur is None:
            raise ValueError(f"move_job: unknown job {job_id}")
        anchor = after if after is not None else before
        if anchor is not None and _find(data, anchor) is None:
            raise ValueError(f"move_job: unknown anchor job {anchor}")
        jobs.remove(cur)
        if anchor is None:
            jobs.insert(0, cur)
            return
        k = next(i for i, j in enumerate(jobs) if j.get("id") == anchor)
        jobs.insert(k + 1 if after is not None else k, cur)

    mutate_queue(path, change)


def approve_job(path: Path, job_id: str, cost_usd: float | None = None, retry_no_machine: int = 0,
                when: dict[str, Any] | None = None) -> bool:
    """One approval, checked and written in one step. approved=true (spec), or with `when` the conditions on which the
    scheduler sets it later. cost_usd also sets approved_cost_usd: the explicit approval of a paid job.
    retry_no_machine: how often the job may start again after finding no machine; every approval says it anew, so an
    approval without it takes an earlier allowance away. The job's unit cap is its controller's own and isn't touched."""
    if not 0 <= retry_no_machine <= MAX_NO_MACHINE:
        raise ValueError(f"--retry-no-machine must be 0 to {MAX_NO_MACHINE}")

    def change(data):
        cur = _find(data, job_id)
        if cur is None:
            return False
        if retry_no_machine and "colab" not in (cur.get("uses") or []):
            raise ValueError(f"--retry-no-machine is for Colab jobs; {job_id} doesn't use Colab")
        drop_allowance(cur)
        cur.pop("held_by_hand", None)
        if retry_no_machine:
            cur["retry_no_machine"] = retry_no_machine
        if when is None:
            cur["approved"] = True
            cur.pop("approve_when", None)      # used up: left behind, it would approve the job again after a hold
        else:
            cur["approve_when"], cur["approved"] = when, False
            cur.pop("approval_void", None)
        if cost_usd is not None:
            cur["approved_cost_usd"] = float(cost_usd)
        return True
    return mutate_queue(path, change)


def drop_allowance(job: dict[str, Any]) -> None:
    """The retry allowance goes with the approval it came with."""
    job.pop("retry_no_machine", None)
    job.pop("no_machine_tries", None)


def live_capacities(defaults: dict[str, Any], now: float) -> dict[str, Any]:
    """defaults.capacities with the temporary limits of defaults.capacities_until ({key: {"value", "until"}}) over them
    until their end time. An entry whose end time can't be read stays on."""
    over = dict(defaults.get("capacities") or {})
    temp = defaults.get("capacities_until")
    for key, entry in (temp.items() if isinstance(temp, dict) else ()):
        if not isinstance(entry, dict) or "value" not in entry:
            continue
        try:
            if now >= calendar.timegm(time.strptime(entry.get("until"), "%Y-%m-%dT%H:%M:%SZ")):
                continue
        except (TypeError, ValueError):
            pass
        over[key] = entry["value"]
    return over


def set_capacity(path: Path, key: str, value: Any, until: str = "") -> None:
    """Override one capacity. With `until`, for that long only: the permanent value stays and comes back. Without, set the
    permanent value and drop any temporary one. value None removes both."""
    kinds = {f.name: type(f.default) for f in dataclasses.fields(Capacities)}
    if key not in kinds:
        raise ValueError(f"unknown capacity {key}")
    kind = kinds[key]
    fits = isinstance(value, bool) if kind is bool else (
        not isinstance(value, bool) and isinstance(value, int if kind is int else (int, float)) and 0 <= value <= 1000)
    if value is not None and not fits:
        raise ValueError(f"{key} takes {'true or false' if kind is bool else 'a whole number' if kind is int else 'a number'}"
                         f"{'' if kind is bool else ' from 0 to 1000'}, not {value!r}")
    if until:
        time.strptime(until, "%Y-%m-%dT%H:%M:%SZ")

    def change(data):
        defaults = data.setdefault("defaults", {})
        caps, temp = defaults.setdefault("capacities", {}), defaults.setdefault("capacities_until", {})
        temp.pop(key, None)
        if value is not None and until:
            temp[key] = {"value": value, "until": until}
        else:
            caps.pop(key, None)
            if value is not None:
                caps[key] = value
        if not temp:
            defaults.pop("capacities_until")
    mutate_queue(path, change)


def run_hours(job: dict[str, Any]) -> float:
    """Hours the job's last run took: a Mac job's time, all sessions as booked for a Kaggle job that sent any. 0 if it never ran."""
    try:
        if job.get("kaggle"):
            sent = any((s or {}).get("state", "pending") != "pending" for s in (job.get("shards_state") or {}).values())
            return max(1, int(job["kaggle"].get("shards", 1))) * float(job["kaggle"].get("hours") or job["wall_cap_h"]) if sent else 0.0
        if job.get("wall_s") is not None:
            return float(job["wall_s"]) / 3600
        start = dt.datetime.strptime(job["started_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        took = (dt.datetime.now(dt.timezone.utc) - start).total_seconds() / 3600
        return max(0.0, min(took, float(job.get("wall_cap_h") or took)))        # the Mac may have been off since
    except (KeyError, TypeError, ValueError, AttributeError):
        return 0.0


def _clear_runtime(job: dict[str, Any]) -> None:
    used = run_hours(job)
    if used:                                # a budget counts every run, not only the last (budget.py)
        job["hours_before"] = round(float(job.get("hours_before") or 0) + used, 3)
    for k in RUNTIME_FIELDS - {"status"}:
        job.pop(k, None)
    job.pop("kill_requested", None)
    job.pop("requeue_after_kill", None)


def kill_job(path: Path, job_id: str, reason: str = "", requeue: bool = False) -> str:
    """Ask the scheduler to stop a running job (exp 171, coordinator 2026-12-14: owners stop their own jobs). Sets
    the spec field kill_requested; the scheduler's next poll stops the job's whole process group (SIGTERM, then
    SIGKILL after the grace) and records it failed with fail_reason "killed" (rc 137). Kaggle jobs: no further shards
    are pushed; there is no cancel call, so the job stays running until the kernels already there end (stop them by
    hand on kaggle.com, or they run out their hours). Returns 'Kill requested', 'Unknown job' or 'Not running'."""
    def change(data):
        cur = _find(data, job_id)
        if cur is None:
            return "Unknown job"
        if cur.get("status") != "running" or is_foreign(cur):
            return "Not running"
        cur["kill_requested"] = f"{utc_now()} {reason}".strip()
        if requeue:   # back to pending as it ends, before the scheduler plans again (no gap for a later job)
            cur["requeue_after_kill"] = True
        return "Kill requested"
    return mutate_queue(path, change)


def reset_job(path: Path, job_id: str) -> str:
    """Back to pending with every runtime field cleared. Returns 'Reset', 'Unknown job' or 'Cannot reset an active
    job' (running, running-external, or a foreign running job)."""
    def change(data):
        restore_dependencies(path, data, [job_id])
        cur = _find(data, job_id)
        if cur is None:
            return "Unknown job"
        if cur.get("status") in ACTIVE_STATUSES:
            return "Cannot reset an active job"
        if cur.get("replaced_by"):
            return f"Cannot reset (replaced by {cur['replaced_by']})"
        cur["status"] = "pending"
        _clear_runtime(cur)
        return "Reset"
    return mutate_queue(path, change)


def disable_job(path: Path, job_id: str, reason: str = "") -> str:
    """status=disabled (skip_reason holds the reason), runtime fields cleared, dependants cascade-skipped. Refuses
    active jobs. Returns 'Disabled', 'Unknown job' or 'Cannot disable an active job'."""
    def change(data):
        cur = _find(data, job_id)
        if cur is None:
            return "Unknown job"
        if cur.get("status") in ACTIVE_STATUSES:
            return "Cannot disable an active job"
        _clear_runtime(cur)
        cur["status"] = "disabled"
        cur["skip_reason"] = reason or "disabled"
        cascade_skips(data["jobs"])
        return "Disabled"
    return mutate_queue(path, change)


# ---------------------------------------------------------------------------------------------------------------------
# Scheduler control file (drain / stop), written under the queue lock next to the queue file
# ---------------------------------------------------------------------------------------------------------------------
def control_path(queue_path: Path) -> Path:
    return queue_path.with_name(".queue-control.json")


def pidfile_path(queue_path: Path) -> Path:
    return queue_path.with_name(".queue-runner.pid")


def _queue_lock(queue_path: Path) -> Path:
    return queue_path.with_name(queue_path.name + ".lock")


def write_control(queue_path: Path, command: str, leave_running: bool = False) -> None:
    if command not in ("drain", "stop"):
        raise ValueError(f"control command must be drain or stop, got {command!r}")
    with file_lock(_queue_lock(queue_path)):
        atomic_write(control_path(queue_path), json.dumps(
            {"command": command, "leave_running": bool(leave_running), "requested_utc": utc_now(),
             "requested_by_pid": os.getpid()}, indent=2) + "\n")


def read_control(queue_path: Path) -> dict[str, Any] | None:
    """The pending control request, or None. The scheduler polls this each tick."""
    with file_lock(_queue_lock(queue_path)):
        try:
            return json.loads(control_path(queue_path).read_text())
        except (OSError, ValueError):
            return None


def clear_control(queue_path: Path) -> None:
    with file_lock(_queue_lock(queue_path)):
        try:
            control_path(queue_path).unlink()
        except FileNotFoundError:
            pass


class RunnerPidLock:
    """Single-scheduler guard: flock on experiments/.queue-runner.pid holding our pid. Legacy invocations that run
    jobs take it too; --status / --approve / --reset / add / edit do not need it.

        with RunnerPidLock(DEFAULT_PIDFILE):   # raises RuntimeError naming the holder's pid if taken
            ...
    """

    def __init__(self, path: Path = DEFAULT_PIDFILE):
        self.path = Path(path)
        self._fh = None

    @staticmethod
    def holder_pid(path: Path) -> int | None:
        try:
            txt = Path(path).read_text().strip()
            return int(txt) if txt else None
        except (OSError, ValueError):
            return None

    @staticmethod
    def is_held(path: Path) -> bool:
        """True if another process holds the lock now (probe; takes and drops it if free)."""
        try:
            with RunnerPidLock(path):
                return False
        except RuntimeError:
            return True

    def __enter__(self) -> "RunnerPidLock":
        guard_test_path(self.path, "pid file")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.seek(0)
            holder = fh.read().strip() or "unknown"
            fh.close()
            raise RuntimeError(f"another queue runner holds {self.path} (pid {holder}); refusing to start a second")
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()}\n")
        fh.flush()
        self._fh = fh
        return self

    def __exit__(self, *exc: Any) -> None:
        fh, self._fh = self._fh, None
        if fh is None:
            return
        try:
            fh.seek(0)
            fh.truncate()
            fh.flush()
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
            fh.close()
