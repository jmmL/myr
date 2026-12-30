"""Exp 253: after a Mac job that built an engine library finishes, queue a speed check of that library.

Called by the scheduler when a job ends `done` (scheduler._finish). A job "built a library" when
  - its spec names it: `builds_lib: "organic/liborganic-252.dylib"` (or a list), or
  - an `organic/liborganic-*.dylib` file was written while it ran (mtime inside [started_utc, now]).
A library already checked at the same mtime is skipped (another job built it), and so is one the queue moved into place for
a submitted job (at_commit.BUILT): that job names it itself. Set `speedcheck: false` on a job to opt out; jobs of experiment 253 itself never trigger one.

The check job (`speed-<job id>`, organic/speed_check.py) goes right after the build job in file order, so it runs
before later work, alone on the Mac (timing-sensitive), ~3-4 min. Nothing waits on it: dependants of the build keep
their own `depends_on`. A failed check is a `job-failed` event plus a `speed-regression` event (speed_check.py).
Never raises: a hook failure is printed and sent as a `speed-check-hook-failed` event, and the scheduler goes on.
A library named in `builds_lib` that isn't there still gets its check, which then fails ("no library"). A build job that
runs again under the same id gets a second check (`speed-<job id>-2`).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Callable

from .at_commit import built
from .store import add_job, archived_jobs, load_queue

EXP_ID = "2026-12-20_253_post-build-speed-check"
LOCAL_RESOURCES = ("mac-cpu", "mac-gpu", "local-light", "mac-npu", "mac-gpu-side")


def _epoch(stamp: str | None) -> float | None:
    if not stamp:
        return None
    try:
        return dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return None


def built_libs(job: dict[str, Any], root: Path, now: float) -> list[str]:
    """Repo-relative paths of the engine libraries this finished job built, oldest first."""
    if job.get("speedcheck") is False or job.get("exp_id") == EXP_ID:
        return []
    if job.get("resource", "mac-cpu") not in LOCAL_RESOURCES:
        return []
    named = job.get("builds_lib")
    if named:
        return [named] if isinstance(named, str) else list(named)
    start = _epoch(job.get("started_utc"))
    if start is None:
        return []
    found, submitted = [], built(root)
    for p in (root / "organic").glob("liborganic-*.dylib"):
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if str(p.relative_to(root)) not in submitted and p.is_file() and not p.is_symlink() and start - 1 <= m <= now + 1:
            found.append((m, str(p.relative_to(root))))
    return [n for _, n in sorted(found)]


def check_job(build: dict[str, Any], lib: str, multi: bool = False, mtime: float | None = None) -> dict[str, Any]:
    jid = f"speed-{build['id']}" + (f"-{Path(lib).stem.replace('liborganic-', '')}" if multi else "")
    return {
        "id": jid, "exp_id": EXP_ID, "stage": "check", "approved": True,
        "resource": "mac-cpu", "cores": 8, "mem_gb": 8, "timing_sensitive": True,
        "wall_cap_h": 0.4, "cpu_cap_h": 2.5, "acquire_lock": False, "use_run_logged": False,
        "depends_on": [build["id"]], "speedcheck": False, "lib_mtime": mtime,
        "command": ["bash", "organic/run_253.sh", "check", lib],
        "log_path": f"organic/runs/253-speed-check/queue_{jid}.log",
        "description": f"253 (auto, after {build['id']}): speed check of {lib} against the last passing library "
                       "(raw self-play games/s, a8 ms per searched move, learner rows/s; fails at >= 5% slower). "
                       "Added by organic/expq/speedhook.py.",
    }


def after_finish(queue: Path, job: dict[str, Any], root: Path, now: float, out: Callable[[str], None] = print,
                 event: Callable[..., None] | None = None) -> list[str]:
    """Add a speed check for each library the finished job built. Returns the ids added."""
    added = []
    try:
        libs = built_libs(job, root, now)
        if not libs:
            return []
        jobs = load_queue(queue)["jobs"] + archived_jobs(queue)
        have = {j.get("id") for j in jobs}
        # a library file already queued for a check at this mtime was another job's build (a job started in the
        # same second as the build finished sees it too: started_utc has whole seconds)
        seen = {(j["command"][-1], j.get("lib_mtime")) for j in jobs
                if j.get("exp_id") == EXP_ID and j.get("lib_mtime") is not None and j.get("command")}
        multi = len(libs) > 1
        for lib in libs:
            mtime = (root / lib).stat().st_mtime if (root / lib).is_file() else None
            if mtime is not None and (lib, mtime) in seen:
                continue
            spec = check_job(job, lib, multi, mtime)
            base_id, k = spec["id"], 1
            while spec["id"] in have:   # this build job ran before: its new library needs its own check
                k += 1
                spec["id"] = f"{base_id}-{k}"
                spec["log_path"] = f"organic/runs/253-speed-check/queue_{spec['id']}.log"
            have.add(spec["id"])
            add_job(queue, spec, after=job["id"])
            added.append(spec["id"])
            out(f"{job['id']}: built {lib}; queued speed check {spec['id']} (exp 253)")
    except Exception as exc:  # never let the hook stop the scheduler
        out(f"{job.get('id')}: speed-check hook failed: {exc}")
        if event is not None:
            event("speed-check-hook-failed", job, reason=f"{type(exc).__name__}: {exc}")
    return added
