"""Scheduler: runs jobs from the queue (exp 137 serial runner; exp 171 packing scheduler in phase 2).

Today: the legacy serial runner, moved unchanged: `execute_job` (lock, claim, run, gate, save, release) and
`run_serial` (the main loop of `exp_queue.py`). Phase 2 (lead) adds the packing loop: build interfaces.QueueState,
call planner.plan, carry out starts through the adapters, poll/collect, persist runtime patches via the store,
adopt on restart, and honour the foreign-job rule.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .gates import evaluate_gate
from .kaggle import run_kaggle_job
from .local import run_local_process
from .locks import LockHandle
from .planner import EXCLUSIVE_RESOURCES, select_next_job
from .store import ROOT, cascade_skips, claim_job, load_queue, upgrade_gate, mutate_queue, resolve_path, display_path, save_job, utc_now
from .store import drop_allowance, live_capacities, resume_attempt


def record_audit_note(exp_id: str, text: str, root: Path = ROOT) -> None:
    if not exp_id or not (root / "experiments" / "audit.py").exists():
        return
    try:
        subprocess.run(
            [sys.executable, str(root / "experiments" / "audit.py"), "note", exp_id, text],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception:
        pass



def execute_job(
    job: dict[str, Any],
    data: dict[str, Any],
    queue_path: Path,
    locks_path: Path,
    audit_lock: Path,
    poll_s: float,
    root: Path = ROOT,
    prev_finish_ts: float | None = None,
    run_unapproved: bool = False,
) -> tuple[bool, float]:
    """Execute one job with lock acquisition, watchdog, and post-run gate evaluation."""
    defaults = data.get("defaults", {})
    exp_id = job.get("exp_id", "")
    stage = job.get("stage", job["id"])
    resource = job.get("resource", "mac-cpu")
    exclusive = job.get("exclusive", resource in EXCLUSIVE_RESOURCES)
    owner = job.get("owner", defaults.get("owner", "queue"))
    heartbeat_s = float(job.get("heartbeat_s", defaults.get("heartbeat_s", 1800)))
    stall_min = float(job.get("stall_min", defaults.get("stall_min", 30)))
    wall_cap_h = float(job.get("wall_cap_h", 8.0))

    log_path = resolve_path(
        job.get("log_path", f"organic/runs/queue/{job['id']}.log"),
        root,
    )
    log_path.parent.mkdir(parents=True, exist_ok=True)
    watch_paths = [log_path] + [resolve_path(p, root) for p in job.get("watch_paths", [])]

    remaining = [j["exp_id"] for j in data["jobs"] if j.get("status") == "pending" and j["id"] != job["id"]]
    lock_handle: LockHandle | None = None
    if job.get("acquire_lock", exclusive or bool(job.get("track"))):
        lock_handle = LockHandle(
            locks_path=locks_path,
            audit_lock=audit_lock,
            track=job.get("track", f"queue-{job['id']}"),
            owner=owner,
            exp_id=exp_id or job["id"],
            queued_exps=";".join(remaining[:5]) or "-",
            scope_paths=job.get("scope_paths", display_path(log_path.parent, root)),
            cpu_claim=job.get("cpu_claim", "none" if not exclusive else f"{resource} (exp_queue.py)"),
            notes=f"queue job {job['id']}: {job.get('description', '')}".strip(),
        )
        conflicts = lock_handle.acquire(exclusive=exclusive)
        if conflicts:
            print(f"[queue] Lock conflict on {job['id']}: {conflicts}", flush=True)
            return False, time.time()

    try:
        with upgrade_gate(root) as free:
            on_mac = resource not in KAGGLE_RES and resource not in MODAL_RES
            claimed = claim_job(queue_path, job, run_unapproved, legacy=True) if free or not on_mac else False
        if claimed is False:
            if lock_handle:
                lock_handle.release("held while tools/upgrade runs")
            time.sleep(poll_s)
            return False, time.time()
    except Exception:
        if lock_handle:
            lock_handle.release("queue claim failed")
        raise
    if claimed is None:
        if lock_handle:
            lock_handle.release("queue job already claimed or changed")
        return False, time.time()
    job = claimed
    t_start = time.time()
    if prev_finish_ts is not None:
        job["handoff_s"] = round(t_start - prev_finish_ts, 3)

    rc = 1
    reason = "unknown"

    try:
        if "kaggle" in job:
            rc, reason = run_kaggle_job(job, log_path, poll_s=poll_s, root=root)
        else:
            rc, reason = run_local_process(
                job,
                log_path,
                watch_paths,
                t_start=t_start,
                poll_s=poll_s,
                wall_cap_h=wall_cap_h,
                stall_min=stall_min,
                heartbeat_s=heartbeat_s,
                lock_handle=lock_handle,
                root=root,
            )
    finally:
        t_end = time.time()
        wall_s = round(t_end - t_start, 2)
        job["finished_utc"] = utc_now()
        job["wall_s"] = wall_s
        job["exit_code"] = rc

        cap_ok = reason == "wall_cap" and job.get("accept_cap_exit", False)
        if rc == 0 or cap_ok:
            if "gate" in job and job["gate"]:
                try:
                    gr = evaluate_gate(job["gate"], log_path=log_path, root=root)
                    job["gate_result"] = gr
                    job["status"] = "done"
                    if not gr["passed"]:
                        job["fail_reason"] = f"gate failed: {gr['observed']} {gr['op']} {gr['threshold']}"
                except Exception as exc:
                    job["status"] = "failed"
                    job["fail_reason"] = f"gate error: {exc}"
            else:
                job["status"] = "done"
        else:
            job["status"] = "failed"
            job["fail_reason"] = reason

        skipped = save_job(queue_path, job)

        summary = f"queue {job['id']} -> {job['status']} (rc={rc}, {wall_s}s"
        if job.get("gate_result"):
            gr = job["gate_result"]
            summary += f", gate={'PASS' if gr['passed'] else 'FAIL'} {gr['observed']} {gr['op']} {gr['threshold']}"
        if skipped:
            summary += f", skipped={','.join(skipped)}"
        summary += ")"

        if lock_handle:
            lock_handle.release(summary)
        if job.get("record_audit_note", False) and exp_id:
            record_audit_note(exp_id, summary, root=root)
        print(f"[queue] {summary}", flush=True)

    return True, t_end



def run_serial(
    queue_path: Path,
    locks_path: Path,
    audit_lock: Path,
    root: Path,
    poll_s: float,
    run_unapproved: bool = False,
    only: tuple[str, ...] = (),
    once: bool = False,
    max_jobs: int = 0,
    no_wait: bool = False,
) -> int:
    """The legacy runner's main loop: one job at a time, in file order."""
    ran = 0
    prev_finish_ts: float | None = None
    while True:
        data = load_queue(queue_path)
        if cascade_skips(data["jobs"]):
            mutate_queue(queue_path, lambda latest: cascade_skips(latest["jobs"]))
            data = load_queue(queue_path)

        nxt, conflicts = select_next_job(data["jobs"], locks_path, run_unapproved=run_unapproved, only=only)
        if nxt is not None:
            did_run, prev_finish_ts = execute_job(
                nxt,
                data,
                queue_path=queue_path,
                locks_path=locks_path,
                audit_lock=audit_lock,
                poll_s=poll_s,
                root=root,
                prev_finish_ts=prev_finish_ts,
                run_unapproved=run_unapproved,
            )
            if did_run:
                ran += 1
                if once or (max_jobs > 0 and ran >= max_jobs):
                    return 0
            continue

        # No runnable job right now: either blocked on an active lock or nothing left to do.
        if conflicts and not no_wait:
            print(f"[queue] Waiting ({poll_s}s) for locks: {'; '.join(conflicts)}", flush=True)
            time.sleep(poll_s)
            continue

        if conflicts:
            print(f"[queue] Blocked by active locks (--no-wait set): {'; '.join(conflicts)}", flush=True)
        else:
            print(f"[queue] Idle: no approved pending jobs remaining (ran {ran}).", flush=True)
        return 0


# =====================================================================================================================
# Packing scheduler (exp 171 phase 2): `exp_queue.py run`
# =====================================================================================================================
import datetime as _dt  # noqa: E402
import json as _json  # noqa: E402
import math as _math  # noqa: E402
import signal as _signal  # noqa: E402
import uuid as _uuid  # noqa: E402
from typing import Callable, Iterable  # noqa: E402

from . import legacy as _legacy  # noqa: E402
from . import locks as _locks  # noqa: E402
from . import planner as _planner  # noqa: E402
from .interfaces import (KAGGLE_CPU, KAGGLE_GPU, Allocation, Capacities, JobView, Plan, QueueState,  # noqa: E402
                         Start)
from .kaggle import KaggleAdapter  # noqa: E402
from .local import HostSampler, LocalAdapter, finish_patch, group_alive, maybe_flag_writeup, run_ps  # noqa: E402
from .modal import ModalAdapter  # noqa: E402
from . import hostmem as _hostmem  # noqa: E402
from .autopilot import Autopilot  # noqa: E402
from .store import (RUNTIME_FIELDS, TERMINAL_STATUSES, clear_control, in_test_mode, is_foreign,  # noqa: E402
                    patch_runtime, read_control)
import csv  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
from .store import is_live_path  # noqa: E402

KAGGLE_RES = {KAGGLE_CPU, KAGGLE_GPU}
MODAL_RES = {"modal-cpu", "modal-gpu"}


def _parse_utc(stamp: Any) -> float | None:
    try:
        return _dt.datetime.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_dt.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def index_status(exp_id: str, root: Path) -> str | None:
    index = Path(root) / "experiments" / "INDEX.tsv"
    try:
        with index.open() as fh:
            rows = list(csv.reader(fh, delimiter="\t"))
    except OSError:
        return None
    if not rows or "exp_id" not in rows[0] or "status" not in rows[0]:
        return None
    ie, ist = rows[0].index("exp_id"), rows[0].index("status")
    for r in rows[1:]:
        if len(r) > max(ie, ist) and r[ie] == exp_id:
            return r[ist]
    return None


def cascade_skipped(jobs: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    js = [dict(j) for j in jobs]
    cascade_skips(js)
    return js


def split_job(job: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    spec = {k: v for k, v in job.items() if k not in RUNTIME_FIELDS}
    runtime = {k: v for k, v in job.items() if k in RUNTIME_FIELDS}
    return spec, runtime


def _default_legacy_ps(ps_fn: Callable[[], str]) -> Callable[[], str]:
    """The process table used to detect legacy runners. In test mode, QUEUE_TEST_PS names a file holding ps output
    to use instead (organic/conftest.py points it at an empty file), so tests never react to real runners on the
    machine. Without it, test mode reads the real table, which can only make the scheduler more careful."""
    path = os.environ.get("QUEUE_TEST_PS")
    if in_test_mode() and path:
        return lambda: Path(path).read_text() if Path(path).exists() else ""
    return ps_fn


def _log(msg: str) -> None:
    print(f"[queue {utc_now()}] {msg}", flush=True)


class Scheduler:
    """One packing scheduler over one queue file. Every collaborator is injectable for tests: adapters, the clock,
    the sleep, the process-table reader used for legacy-runner detection, and the capacities."""

    def __init__(self, queue: Path, locks: Path, audit_lock: Path, root: Path, poll_s: float = 15.0,
                 run_unapproved: bool = False, only: tuple[str, ...] = (), once: bool = False, max_jobs: int = 0,
                 no_wait: bool = False, until_empty: bool = False, plan_only: bool = False,
                 capacities: Capacities | None = None, local: LocalAdapter | None = None,
                 kaggle: KaggleAdapter | None = None, modal: ModalAdapter | None = None,
                 memguard: "_hostmem.MemGuard | None" = None,
                 ps_fn: Callable[[], str] = run_ps, legacy_ps_fn: Callable[[], str] | None = None,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, out: Callable[[str], None] = _log):
        self.queue, self.locks, self.audit_lock, self.root = Path(queue), Path(locks), Path(audit_lock), Path(root)
        self.poll_s = poll_s
        self.run_unapproved, self.only = run_unapproved, tuple(only)
        self.once, self.max_jobs, self.no_wait, self.until_empty = once, max_jobs, no_wait, until_empty
        self.plan_only = plan_only
        self.caps = capacities or Capacities()
        defaults = {}
        try:
            defaults = load_queue(self.queue).get("defaults", {})
        except Exception:
            pass
        host = None
        if in_test_mode() and os.environ.get("QUEUE_TEST_HOST") == "quiet":   # subprocess tests on a busy Mac
            host = HostSampler(pressure_fn=lambda: "normal", swapouts_fn=lambda: None,
                               thermal_fn=lambda: ("nominal", False), min_interval_s=0.0)
        self.local = local or LocalAdapter(root=self.root, locks_path=self.locks, audit_lock=self.audit_lock,
                                           defaults=defaults, mac_cores=self.caps.mac_cores, ps_fn=ps_fn,
                                           host_sampler=host)
        self._kaggle = kaggle
        self._modal = modal
        self._modal_from_caps = modal is None
        self.ps_fn, self.clock, self.sleep, self.out = ps_fn, clock, sleep, out
        self.legacy_ps_fn = legacy_ps_fn or _default_legacy_ps(ps_fn)
        self.active: dict[str, str] = {}          # job id -> attempt id we own and watch
        self.low_since: dict[str, float] = {}     # straggler debounce (procs_low_since), kept in memory
        self.killing: set[str] = set()            # jobs whose kill_requested we have acted on
        self.by_hand: dict[str, set] = {}         # killed Kaggle job -> parts we said are still running there
        self.kaggle.kill_asked = self._kill_asked
        self.lost_told: set[str] = set()          # killed Kaggle jobs whose unconfirmed parts we have named
        self.started = 0
        self.finished = 0
        self.draining = False
        self.signal_stop = False
        self.legacy = _legacy.LegacyRunners()
        self.auto = Autopilot(self.queue, self.root, clock=clock, out=self.out)   # off unless defaults.autopilot is set
        # Whole-Mac memory/disk guard (2026-12-15 panic post-mortem, organic/expq/hostmem.py). Off in test mode unless
        # a test passes its own guard; QUEUE.json defaults.memguard overrides its thresholds (re-read each tick).
        if memguard is None:
            cfg = _hostmem.GuardConfig.from_dict(defaults.get("memguard"))
            if in_test_mode():
                cfg = _hostmem.replace(cfg, enabled=False)
            memguard = _hostmem.MemGuard(
                root=self.root, cfg=cfg, out=self.out,
                log_path=None if in_test_mode() else self.root / "organic" / "runs" / "queue-v2" / "memguard.jsonl",
                kill_job=self._memguard_kill, event=self._memguard_event)
        self.memguard = memguard
        self._memguard_base = memguard.cfg

    # ---- memory guard -----------------------------------------------------------------------------------------------
    def _memguard_kill(self, job_id: str, why: str) -> None:
        """Back to pending after a memory kill. From its second one on, and at once if it costs something, it is held until
        it is approved again on the Mac (16 Dec: 181-profile was killed at 33 GB, requeued, and grew to 41.8 GB). Held, not
        disabled: the jobs behind it then wait instead of being skipped. The count, memguard_kills, survives a reset."""
        from .store import kill_job

        try:
            self._record_peaks(load_queue(self.queue)["jobs"])       # what it holds right now is what the alert has to name
        except Exception as exc:  # noqa: BLE001
            self.out(f"memguard: peak record failed: {exc}")
        held: list[tuple[dict, str]] = []
        short: list[dict] = []

        def count(data):
            for j in data.get("jobs", []):
                if j.get("id") == job_id:
                    j["memguard_kills"] = int(j.get("memguard_kills") or 0) + 1
                    n = j["memguard_kills"]
                    if n >= 2 or j.get("uses") or j.get("needs_approval"):      # what costs something runs again only after a new yes
                        j["approved"] = False
                        j.pop("approve_when", None)          # a condition that is already met would approve it again
                        j.pop("held_by_author", None)
                        drop_allowance(j)
                        seen = max(_planner._gb(j.get("used_gb")), _planner._gb(j.get("observed_peak_gb")))
                        note = ("the memory guard stopped it" + (f" {n} times" if n > 1 else "") + f" (books {j.get('mem_gb', 'no')} GB"
                                + (f", used {seen:g} GB" if seen else "") + ")")
                        j["needs_approval"] = [x for x in j.get("needs_approval") or [] if not x.startswith("the memory guard stopped it")] + [note]
                        held.append((dict(j), note))
                    elif _planner.peak_shortfall(j, _planner.Allocation(j["id"], _planner.job_resource(j), mem_gb=_planner._gb(j.get("mem_gb") or _planner.DEFAULT_MEM_GB))):
                        short.append(dict(j))          # approved still, but the planner won't start it as it is booked
                    return n
            return 0
        n = mutate_queue(self.queue, count)
        kill_job(self.queue, job_id, why, requeue=True)          # before the telling, so that no fault in that can keep it running
        for j, note in held:
            self.auto.event("held" if n >= 2 else "approval", j, f"{note}. It keeps its place and the jobs behind it wait. On the Mac: "
                            + ("give it the memory it needs (exp_queue.py edit ID mem_gb=N) or a smaller job, then approve it" if n >= 2 else "approve it again"))
            self.out(f"memguard: {job_id}: {note}: held until it is approved again")
        for j in short:
            self.auto.event("held", j, f"the memory guard stopped it: it books {j.get('mem_gb', 'no')} GB and used {j['observed_peak_gb']:g} GB. It waits, with "
                            "the jobs behind it, until someone on the Mac gives it the memory it needs (exp_queue.py edit ID mem_gb=N)")

    def _memguard_event(self, rec: dict) -> None:
        line = json.dumps(rec, sort_keys=True)
        try:
            path = self.root / "experiments" / "queue_events.jsonl"
            if in_test_mode() and is_live_path(path):
                return
            with path.open("a") as fh:
                fh.write(line + "\n")
        except Exception as exc:
            self.out(f"memguard event not written: {exc}")

    def _job_pgids(self, jobs: Iterable[dict[str, Any]]) -> dict[int, str]:
        """pgid -> job id for every running local job (ours or another scheduler's): their processes are registered."""
        out = {}
        for j in jobs:
            if j.get("status") == "running" and j.get("pgid") and _planner.job_resource(j) not in KAGGLE_RES \
                    and _planner.job_resource(j) not in MODAL_RES:
                try:
                    out[int(j["pgid"])] = j["id"]
                except (TypeError, ValueError):
                    pass
        return out

    def guard_step(self, jobs: list[dict[str, Any]]) -> None:
        over = (load_queue(self.queue).get("defaults") or {}).get("memguard")
        cfg = _hostmem.replace(self._memguard_base, **{k: v for k, v in (over or {}).items()
                                                        if k in {f.name for f in _hostmem.fields(_hostmem.GuardConfig)}})
        if in_test_mode() and not self._memguard_base.enabled:
            cfg = _hostmem.replace(cfg, enabled=False)
        self.memguard.cfg = cfg
        newest = sorted((j for j in jobs if j["id"] in self.active and j.get("status") == "running"
                         and _planner.job_resource(j) not in KAGGLE_RES and _planner.job_resource(j) not in MODAL_RES),
                        key=lambda j: j.get("started_utc") or "", reverse=True)
        try:
            self.memguard.step(self._job_pgids(jobs), [j["id"] for j in newest],
                               {j["id"]: self.active.get(j["id"]) or j.get("attempt_id") for j in newest},
                               watchers={j["id"] for j in newest if self._is_watcher(j)})
        except Exception as exc:   # the guard must never take the scheduler down
            self.out(f"memguard: step failed: {exc}")
        try:
            self._record_peaks(jobs)
        except Exception as exc:
            self.out(f"memguard: peak record failed: {exc}")

    def _is_watcher(self, job: dict[str, Any]) -> bool:
        alloc = _planner.resolve_allocation(job, self.caps)
        return isinstance(alloc, Allocation) and _planner.beside_timing(job, alloc)

    def _record_peaks(self, jobs: list[dict[str, Any]]) -> None:
        """Write each running local job's largest measured footprint (its heavy processes, >= heavy_min_gb each, summed)
        to the spec as observed_peak_gb / observed_peak_utc when it rises by PEAK_STEP_GB; reset keeps it. The planner
        then holds the job while mem_gb is below it (planner.peak_shortfall; 17 Dec: three under-booked Mac jobs were
        killed in one night). The first time a job goes over its booking this logs a memguard_over_booking event."""
        snap = self.memguard.snapshot
        if snap is None or not self.memguard.cfg.enabled:
            return
        used: dict[str, float] = {}
        for p in snap.procs:
            if p.job_id:
                used[p.job_id] = used.get(p.job_id, 0.0) + p.footprint_gb
        # used_gb counts the small processes too. It is what a later job's `mem_from` is checked against (submit.mem_short);
        # it holds nothing back itself.
        every = snap.job_gb

        def rises(j: dict[str, Any]) -> bool:
            try:
                return used.get(j["id"], 0) >= float(j.get("observed_peak_gb") or 0) + _planner.PEAK_STEP_GB or more(j)
            except (TypeError, ValueError):
                return True

        def more(j: dict[str, Any]) -> bool:
            gb = every.get(j.get("id"), 0.0)
            return gb > 0 and ("used_gb" not in j or gb >= _planner._gb(j["used_gb"]) + _planner.PEAK_STEP_GB)
        if not any((j.get("id") in used or j.get("id") in every) and j.get("status") == "running" and rises(j) for j in jobs):
            return   # nothing new: don't rewrite QUEUE.json every tick
        stamp = utc_now()
        over: list[tuple[str, float, float]] = []

        def change(data):
            n = 0
            for j in data.get("jobs", []):
                if j.get("status") == "running" and more(j):
                    j["used_gb"] = round(every[j["id"]], 2)
                    n += 1
                gb = used.get(j.get("id"))
                if gb is None or j.get("status") != "running":
                    continue
                try:
                    old = float(j.get("observed_peak_gb") or 0)
                    booked = float(j["mem_gb"]) if j.get("mem_gb") is not None else _planner.DEFAULT_MEM_GB
                except (TypeError, ValueError):
                    old, booked = 0.0, _planner.DEFAULT_MEM_GB
                if gb < old + _planner.PEAK_STEP_GB:
                    continue
                j["observed_peak_gb"], j["observed_peak_utc"] = round(gb, 2), stamp
                n += 1
                if gb > booked >= old:
                    over.append((j["id"], gb, booked))
            return n
        if mutate_queue(self.queue, change):
            for jid, gb, booked in over:
                self.out(f"memguard: {jid} uses {gb:.1f} GB, over its mem_gb {booked:g}")
                self._memguard_event({"utc": stamp, "event": "memguard_over_booking", "job": jid,
                                      "gb": round(gb, 2), "mem_gb": booked})

    # ---- adapters -----------------------------------------------------------------------------------------------
    @property
    def kaggle(self) -> KaggleAdapter:
        if self._kaggle is None:
            kw: dict[str, float] = {}
            if in_test_mode():   # subprocess tests: no 60 s status interval or 180 s stale grace
                for env, key in (("QUEUE_TEST_KAGGLE_STATUS_POLL_S", "status_poll_s"),
                                 ("QUEUE_TEST_KAGGLE_STALE_GRACE_S", "stale_grace_s")):
                    if os.environ.get(env):
                        kw[key] = float(os.environ[env])
            self._kaggle = KaggleAdapter(root=self.root, **kw)
        return self._kaggle

    @property
    def modal(self) -> ModalAdapter:
        if self._modal is None:
            self._modal = ModalAdapter(root=self.root)
        # exp 196: the switch is QUEUE.json defaults.capacities.modal_enabled (re-read every tick); a test that
        # injects its own adapter keeps its own setting. Starts still need approved_cost_usd >= cost_cap_usd.
        if self._modal_from_caps:
            self._modal.enabled = bool(self.caps.modal_enabled)
        return self._modal

    def adapter_for(self, job: dict[str, Any]):
        res = _planner.job_resource(job)
        if res in KAGGLE_RES or ("kaggle" in job and res not in MODAL_RES):
            return self.kaggle
        if res in MODAL_RES:
            return self.modal
        if res == "agent":
            return None
        return self.local

    # ---- persistence ----------------------------------------------------------------------------------------------
    def _patch(self, job_id: str, attempt: str, fields: dict[str, Any]) -> bool:
        fields = {k: v for k, v in (fields or {}).items() if k in RUNTIME_FIELDS and k != "attempt_id"}
        if not fields or self.plan_only:
            return True
        return patch_runtime(self.queue, job_id, attempt, fields)

    def _release_claim(self, job_id: str, attempt: str, note: str) -> None:
        """Undo a claim whose start was refused for a passing reason (e.g. a LOCKS.tsv conflict): back to pending."""
        def change(data):
            for j in data["jobs"]:
                if j.get("id") == job_id and j.get("attempt_id") == attempt and j.get("status") == "running":
                    j["status"] = "pending"
                    for k in ("attempt_id", "started_utc", "pid", "pgid", "proc_start", "lock_track",
                              "lock_started_utc", "shards_state"):
                        j.pop(k, None)
                    return True
            return False
        mutate_queue(self.queue, change)
        self.out(f"{job_id}: start deferred ({note}); back to pending")

    # ---- state ----------------------------------------------------------------------------------------------------
    def _own_pgids(self, jobs: Iterable[dict[str, Any]]) -> set[int]:
        return {int(j["pgid"]) for j in jobs if j.get("status") == "running" and j.get("pgid")
                and not is_foreign(j)}

    def detect_legacy(self, jobs: list[dict[str, Any]]) -> _legacy.LegacyRunners:
        """Fail closed: if the process table can't be read, keep the last known reservations and set ps_failed, so
        this tick starts nothing."""
        ids = [j["id"] for j in jobs]
        term = [j["id"] for j in jobs if j.get("status", "pending") in TERMINAL_STATUSES]
        lr = _legacy.detect(ids, term, ps_fn=self.legacy_ps_fn, own_pgids=self._own_pgids(jobs), root=self.root)
        if lr.ps_failed:
            prev = self.legacy
            kept = _legacy.LegacyRunners(reserved_ids=dict(prev.reserved_ids),
                                         reserved_prefixes=dict(prev.reserved_prefixes),
                                         bare_pids=list(prev.bare_pids), described=list(prev.described),
                                         ps_failed=lr.ps_failed)
            self.out(f"could not read the process table ({lr.ps_failed}): keeping the last legacy-runner "
                     f"reservations and starting nothing this tick")
            return kept
        return lr

    def build_state(self, jobs: list[dict[str, Any]], now: float) -> QueueState:
        own_ids = set(self.local.own_lock_ids()) | _locks.own_lock_ids(jobs)
        views, running, foreign = [], [], []
        for k, j in enumerate(jobs):
            spec, runtime = split_job(j)
            blocked: list[str] = []
            if j.get("status", "pending") == "pending":
                why = self.legacy.reason_for(j["id"])
                if why:
                    blocked.append(why)
                if j.get("run") and "submitted" in j and self.auto.closed():
                    blocked.append(self.auto.closed())
                few = self.auto.short_of_memory(j, jobs)
                if few:
                    blocked.append(few)
                res = _planner.job_resource(j)
                if res not in KAGGLE_RES and res not in MODAL_RES:
                    blocked += _locks.external_conflicts(self.locks, own_ids, mac_cpu=False,
                                                         scope_paths=j.get("scope_paths", ""))
            views.append(JobView(id=j["id"], order=k, spec=spec, runtime=runtime, blocked=tuple(blocked)))
            if j.get("status") != "running":
                continue
            res = _planner.job_resource(j)
            started_at = _parse_utc(j.get("started_utc")) or now
            if is_foreign(j):
                # sized from its spec like any job (cores / cpu_claim process count / defaults; timing or
                # exclusive = whole Mac); an unreadable size counts as the whole Mac
                fa = _planner.resolve_allocation(dict(spec, id=j["id"]), self.caps, started_at) \
                    if res not in KAGGLE_RES else None
                if isinstance(fa, Allocation):
                    foreign.append(Allocation(job_id=j["id"], resource=fa.resource, cores=fa.cores, mem_gb=fa.mem_gb,
                                              match_procs=fa.match_procs, slots=fa.slots, exclusive=fa.exclusive,
                                              started_at=started_at, cap_end_at=fa.cap_end_at, foreign=True))
                else:
                    foreign.append(Allocation(job_id=j["id"], resource=res, started_at=started_at, foreign=True))
                continue
            if res in KAGGLE_RES:
                slots = self.kaggle.sessions_in_use(j) if j["id"] in self.active else sum(
                    1 for e in (j.get("shards_state") or {}).values() if e.get("state") in ("pushing", "running"))
                running.append(Allocation(job_id=j["id"], resource=res, slots=slots, started_at=started_at))
                continue
            alloc = _planner.resolve_allocation(dict(spec, id=j["id"]), self.caps, started_at)
            if isinstance(alloc, str):
                alloc = Allocation(job_id=j["id"], resource=res, started_at=started_at)   # unknown size: whole Mac
            measured = self._measured_gb(j)
            if measured > alloc.mem_gb and alloc.resource in _planner.LOCAL:
                alloc = _hostmem.replace(alloc, mem_gb=measured)   # hold what it really uses, not what it declared
            live, peak = self.local.procs(j) if j["id"] in self.active else (None, 0)
            if live is not None and peak and live < peak:
                self.low_since.setdefault(j["id"], now)
            else:
                self.low_since.pop(j["id"], None)
            running.append(Allocation(
                job_id=alloc.job_id, resource=alloc.resource, cores=alloc.cores, mem_gb=alloc.mem_gb,
                match_procs=alloc.match_procs, slots=alloc.slots, exclusive=alloc.exclusive, started_at=started_at,
                cap_end_at=alloc.cap_end_at, live_procs=live, peak_procs=peak or None,
                procs_low_since=self.low_since.get(j["id"])))
        for d in _locks.external_cpu_claims(self.locks, own_ids):
            foreign.append(Allocation(job_id=f"lock:{d.get('track', '?')}", resource="mac-cpu", exclusive=True,
                                      started_at=_parse_utc(d.get("started_utc")) or now, foreign=True))
        no_new = self.draining or bool(self.legacy.bare_pids) or bool(self.legacy.ps_failed) or (self.max_jobs > 0 and self.started >= self.max_jobs) \
            or (self.once and self.started >= 1)
        host = self.local.host_state(now)
        if self.memguard.cfg.enabled:
            host = _hostmem.replace(host, guard_block=self.memguard.hold_reason(), vm_gb=self.memguard.vm_gb(),
                                    no_vm_max_gb=self.memguard.cfg.no_vm_max_gb)
            for pid, gb, cmd in self.memguard.unregistered_gb():
                if gb >= self.memguard.cfg.act_min_gb:
                    # Battlesphere with nobody playing only holds memory, so whole-Mac jobs may start beside it
                    game = _hostmem.battlesphere_state(cmd, self.root, now)
                    name = {"live": "battlesphere-game", "idle": "battlesphere-idle"}.get(game, "unqueued")
                    foreign.append(Allocation(job_id=f"{name}:{pid}", resource="mac-cpu", cores=1.0, mem_gb=gb,
                                              memory_only=game == "idle", started_at=now, foreign=True))
        return QueueState(jobs=tuple(views), capacities=self.caps, running=tuple(running), foreign=tuple(foreign),
                          host=host, run_unapproved=self.run_unapproved, only=self.only, draining=no_new)

    def _measured_gb(self, job: dict[str, Any]) -> float:
        snap = self.memguard.snapshot
        if snap is None or not self.memguard.cfg.enabled:
            return 0.0
        return sum(p.footprint_gb for p in snap.procs if p.job_id == job.get("id"))

    # ---- startup ----------------------------------------------------------------------------------------------------
    def adopt_all(self) -> None:
        data = load_queue(self.queue)
        self.auto.before(data)
        for j in data["jobs"]:
            if j.get("status") != "running" or is_foreign(j):
                continue
            if self.only and not j["id"].startswith(self.only):
                continue
            ad = self.adapter_for(j)
            if ad is None:
                continue
            r = ad.adopt(j)
            if r.adopted:
                self.active[j["id"]] = j["attempt_id"]
                self._patch(j["id"], j["attempt_id"], r.runtime)
                self.out(f"{j['id']}: adopted ({r.reason or 'ok'})")
            else:
                patch = dict(r.runtime)
                patch.setdefault("status", "failed")
                patch.setdefault("fail_reason", r.reason or "orphaned")
                patch.setdefault("finished_utc", utc_now())
                if patch["status"] == "failed" and ad is self.local and j.get("kill_requested") and j.get("requeue_after_kill") \
                        and not group_alive(j.get("pgid")) and resume_attempt(self.queue, j["id"], j["attempt_id"], str(j["kill_requested"]), killed=True):
                    self.out(f"{j['id']}: killed with --requeue while the scheduler was down: back to pending")
                    continue
                if patch["status"] == "failed" and self.auto.restart(j, j["attempt_id"], str(patch["fail_reason"])):
                    continue
                self._patch(j["id"], j["attempt_id"], patch)
                if self.auto.on:
                    self.emit_event("job-failed", j, reason=patch["fail_reason"])
                self.out(f"{j['id']}: not adopted -> failed ({patch['fail_reason'][:160]})")

    def adopt_legacy_kaggle(self, ids: Iterable[str]) -> list[str]:
        """Explicit cutover path: give a named running legacy Kaggle job (no attempt id) an attempt id under the lock,
        then KaggleAdapter.adopt it by slug (never pushes). Refused while a legacy runner still reserves it."""
        errors = []
        jobs = load_queue(self.queue)["jobs"]
        self.legacy = self.detect_legacy(jobs)
        for jid in ids:
            why = self.legacy.reason_for(jid)
            if why:
                errors.append(f"{jid}: {why}; stop that runner (between polls) first")
                continue
            attempt = _uuid.uuid4().hex

            def change(data, jid=jid, attempt=attempt):
                for j in data["jobs"]:
                    if j.get("id") != jid:
                        continue
                    if j.get("status") in TERMINAL_STATUSES or (j.get("status") == "running" and not is_foreign(j)):
                        # idempotent: a restarted scheduler (supervise.sh) passes the same flag again
                        return f"SKIP: already {'ours' if j.get('status') == 'running' else j.get('status')}"
                    if j.get("status") != "running":
                        return f"not a running legacy job (status {j.get('status')}, attempt {j.get('attempt_id')})"
                    if "kaggle" not in j or _planner.job_resource(j) not in KAGGLE_RES:
                        return "not a Kaggle job"
                    j["attempt_id"] = attempt
                    j.setdefault("started_utc", utc_now())
                    return None
                return "unknown job"
            err = mutate_queue(self.queue, change)
            if err and err.startswith("SKIP: "):
                self.out(f"{jid}: adopt-legacy-kaggle: nothing to do ({err[6:]})")
                continue
            if err:
                errors.append(f"{jid}: {err}")
                continue
            job = next(j for j in load_queue(self.queue)["jobs"] if j["id"] == jid)
            r = self.kaggle.adopt(job)
            if not r.adopted:
                errors.append(f"{jid}: KaggleAdapter refused: {r.reason}")
                continue
            self._patch(jid, attempt, r.runtime)
            self.active[jid] = attempt
            self.out(f"{jid}: legacy Kaggle job adopted by slug (attempt {attempt[:8]}); never re-pushed")
        return errors

    # ---- one tick ---------------------------------------------------------------------------------------------------
    def _finish(self, job: dict[str, Any], adapter, rc_reason: str = "") -> None:
        jid, attempt = job["id"], self.active.get(job["id"]) or job.get("attempt_id")
        c = adapter.collect(job)
        patch, verdict = dict(c.runtime), None
        if "status" not in patch:
            log_path = resolve_path(job.get("log_path", f"organic/runs/queue/{jid}.log"), self.root)
            patch.update(finish_patch(job, c.rc, c.reason, log_path, self.root))
            started = _parse_utc(job.get("started_utc"))
            if started is not None:
                patch.setdefault("wall_s", round(self.clock() - started, 2))
        patch, verdict = self.auto.ended(job, c.rc, c.reason, patch, _parse_utc(job.get("started_utc")) or self.clock())
        if job.get("kill_requested") and job.get("requeue_after_kill") and c.rc != 0 and not self.plan_only:
            # in one step: a moment as "failed" would skip every job behind it (25 Dec: 334-score took 308-box8m with it)
            restarted = resume_attempt(self.queue, jid, attempt, str(job["kill_requested"]), killed=True)
            if restarted:
                self.out(f"{jid}: killed with --requeue: back to pending")
        else:
            restarted = patch.get("status") == "failed" and self.auto.restart(job, attempt, c.reason)
        if not restarted:
            self._patch(jid, attempt, patch)
        self.active.pop(jid, None)
        self.low_since.pop(jid, None)
        self.killing.discard(jid)
        if restarted:
            return
        self.finished += 1
        try:
            from .sweep import note_end         # the next clean-up looks at what the job wrote
            note_end(self.root, job)
        except Exception as exc:
            self.out(f"{jid}: not noted for the clean-up: {exc}")
        if verdict:
            self.auto.verdict(job, verdict)
        summary = f"queue {jid} -> {patch.get('status')} (rc={c.rc}, {c.reason})"
        gr = patch.get("gate_result")
        if gr:
            summary += f", gate={'PASS' if gr['passed'] else 'FAIL'} {gr['observed']} {gr['op']} {gr['threshold']}"
        self.out(summary)
        exp = job.get("exp_id", "")
        if job.get("record_audit_note", False) and exp:
            record_audit_note(exp, summary, root=self.root)
        if patch.get("status") == "failed":
            self.emit_event("job-failed", job, reason=patch.get("fail_reason") or c.reason, rc=c.rc)
        elif patch.get("status") == "done" and not self.plan_only:
            from .speedhook import after_finish  # exp 253: a speed check after each engine library build
            after_finish(self.queue, job, self.root, self.clock(), out=self.out, event=self.emit_event)
        try:
            jobs_now = load_queue(self.queue)["jobs"]
            maybe_flag_writeup(exp, jobs_now, self.root)
            if exp and index_status(exp, self.root) == "needs-writeup" and not any(
                    j.get("exp_id") == exp and j.get("status", "pending") in ("pending", "running")
                    for j in cascade_skipped(jobs_now)):
                self.emit_event("needs-writeup", job)
                from .reporting import write_evidence_report
                write_evidence_report(exp, self.queue, self.root)
        except Exception as exc:  # never let a write-up flag stop the scheduler
            self.out(f"{jid}: needs-writeup check failed: {exc}")

    def emit_event(self, kind: str, job: dict[str, Any], **extra: Any) -> None:
        """Tell agents something needs them (exp 171, coordinator 2026-12-14): a job failed, or an experiment's last
        job finished and its INDEX row is needs-writeup. Appends one JSON line to experiments/queue_events.jsonl and,
        if QUEUE.json defaults.notify_cmd is set (a command list), runs it detached with the event in $QUEUE_EVENT.
        Never raises."""
        ev = {"utc": utc_now(), "event": kind, "job": job.get("id"), "exp_id": job.get("exp_id", ""),
              "log_path": job.get("log_path", ""), **extra}
        line = json.dumps(ev, sort_keys=True)
        self.out(f"event: {line}")
        self.auto.on_event(kind, job, extra)
        try:
            path = self.root / "experiments" / "queue_events.jsonl"
            if in_test_mode() and is_live_path(path):
                return
            with path.open("a") as fh:
                fh.write(line + "\n")
            cmd = (load_queue(self.queue).get("defaults") or {}).get("notify_cmd")
            if cmd and isinstance(cmd, list):
                env = dict(os.environ, QUEUE_EVENT=line)
                env.pop("CORES", None)
                logd = self.root / "organic" / "runs" / "queue-v2"
                logd.mkdir(parents=True, exist_ok=True)
                logf = (logd / "notify.log").open("a")
                subprocess.Popen([str(x) for x in cmd], cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                                 stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
        except Exception as exc:
            self.out(f"event {kind} for {job.get('id')}: notify failed: {exc}")

    def poll_running(self) -> None:
        jobs = {j["id"]: j for j in load_queue(self.queue)["jobs"]}
        for jid, attempt in list(self.active.items()):
            job = jobs.get(jid)
            if job is None or job.get("attempt_id") != attempt or job.get("status") != "running":
                self.out(f"{jid}: no longer ours in the queue file (reset or edited); detaching")
                ad = self.adapter_for(job or {"id": jid})
                if ad is not None and job is not None:
                    ad.stop(dict(job, attempt_id=attempt), "reset", leave_running=True)
                self.active.pop(jid, None)
                continue
            ad = self.adapter_for(job)
            if job.get("kill_requested") and jid not in self.killing and not (ad is self.local and ad.poll(job).state == "exited"):     # it may just have ended well
                self.killing.add(jid)
                self.out(f"{jid}: kill requested ({job['kill_requested']}): stopping")
                ad.stop(job, "killed")
            r = ad.poll(job)
            changed = {k: v for k, v in r.runtime.items() if job.get(k) != v}
            if changed:
                self._patch(jid, attempt, changed)
                job.update(changed)
            if ad is self.kaggle and job.get("kill_requested"):
                self._tell_by_hand(job)
            if r.state in ("exited", "lost"):
                self._finish(job, ad)

    def _kill_asked(self, job: dict[str, Any]) -> bool:
        """Read by a push thread just before it pushes: a kill this scheduler has not ticked over yet still counts."""
        return any(j["id"] == job["id"] and j.get("attempt_id") == job.get("attempt_id") and bool(j.get("kill_requested"))
                   for j in load_queue(self.queue)["jobs"])

    def _tell_by_hand(self, job: dict[str, Any]) -> None:
        """A killed Kaggle job: say which parts still run there (no cancel call works), which Kaggle gives no answer
        about, and when they have all ended."""
        jid, state = job["id"], list((job.get("shards_state") or {}).values())
        live = {e["slug"] for e in state if e.get("state") == "running"}
        unsure = {e["slug"] for e in state if e.get("state") == "pushing" and int(e.get("check_n") or 0) >= 3}
        told = self.by_hand.get(jid, set())
        if (live | unsure) - told:
            text = "killed."
            if live:
                text += f" Still running on Kaggle: {', '.join(sorted(live))}. Stop by hand on kaggle.com."
            if unsure:
                text += f" Can't tell whether these are running, look on kaggle.com: {', '.join(sorted(unsure))}."
            self.out(f"{jid}: {text}")
            self.emit_event("stop-by-hand", job, reason=text)
            self.by_hand[jid] = told | live | unsure
        if any(e.get("state") in ("running", "pushing") for e in state):
            return
        lost = sorted(e["slug"] for e in state if e.get("error") in ("wall_cap", "killed_unconfirmed"))
        if lost and jid not in self.lost_told:     # said even if nothing was named as running before
            self.lost_told.add(jid)
            text = f"Kaggle never confirmed what became of these, look on kaggle.com: {', '.join(lost)}"
        elif told and not lost:
            text = f"Kaggle says these have ended: {', '.join(sorted(told))}"
        else:
            return
        self.out(f"{jid}: {text}")
        self.emit_event("by-hand-done", job, reason=text)
        self.by_hand.pop(jid, None)

    def apply_plan(self, plan: Plan) -> int:
        n = 0
        modal_n, modal_cap = 0, max(1, int(getattr(self.caps, "modal_starts_per_tick", 3) or 3))
        for st in plan.starts:
            jobs = {j["id"]: j for j in load_queue(self.queue)["jobs"]}
            job = jobs.get(st.job_id)
            if job is None:
                continue
            ad = self.adapter_for(job)
            if ad is None:
                continue
            if _planner.job_resource(job) in MODAL_RES and job.get("status", "pending") == "pending":
                if modal_n >= modal_cap:   # spaced over ticks: Modal rate-limits app creates (16 Dec)
                    continue
                modal_n += 1
            if job.get("status", "pending") == "pending":
                on_mac = _planner.job_resource(job) not in KAGGLE_RES and _planner.job_resource(job) not in MODAL_RES
                with upgrade_gate(self.root) as free:
                    if on_mac and not free:
                        self.out(f"{st.job_id}: held while tools/upgrade runs")
                        continue
                    claimed = claim_job(self.queue, job, self.run_unapproved)
                if claimed is None:
                    self.out(f"{st.job_id}: claim refused (changed or taken meanwhile); next tick")
                    continue
                job = claimed
                self.started += 1
            elif job.get("attempt_id") != self.active.get(st.job_id):
                continue                                  # a running job that is not ours: never touched
            attempt = job["attempt_id"]
            try:                       # what it names may lie in the clean-up's bin
                from . import sweep as _sweep
                back = _sweep.put_back_for(self.root, job, self.out)
                if back:
                    self.out(f"{st.job_id}: took {', '.join(back[:3])} out of the clean-up's bin")
            except Exception as exc:
                self.out(f"{st.job_id}: the clean-up's bin couldn't be checked: {exc}")
            if ad is self.kaggle:
                res = ad.start(job, st.alloc, shards=st.shards)
            else:
                res = ad.start(job, st.alloc)
            if res.ok:
                self._patch(st.job_id, attempt, res.runtime)   # saved before the next poll (Kaggle "pushing")
                self.active[st.job_id] = attempt
                try:
                    from .reporting import mark_running
                    mark_running(job.get("exp_id"), self.root)
                except Exception as exc:
                    self.out(f"{st.job_id}: registry status update failed: {exc}")
                n += 1
                what = f"shards {list(st.shards)}" if st.shards else (
                    "alone" if st.alloc.exclusive else f"{st.alloc.cores:g} cores")
                self.out(f"{st.job_id}: started ({_planner.job_resource(job)}, {what})")
            elif res.reason.startswith("lock conflict"):
                self._release_claim(st.job_id, attempt, res.reason)
                self.started -= 1
            else:
                self._patch(st.job_id, attempt, {"status": "failed", "fail_reason": res.reason or "start failed",
                                                 "finished_utc": utc_now()})
                self.active.pop(st.job_id, None)
                self.out(f"{st.job_id}: start failed: {res.reason}")
                self.emit_event("job-failed", dict(job, id=st.job_id), reason=res.reason or "start failed")
        return n

    def note_ready(self, jobs: list[dict], now: float) -> None:
        """Since when each job with give_way_min has been ready to start (planner.gave_way counts from it)."""
        by_id = {j["id"]: j for j in jobs}

        def ready(j):
            return bool(j.get("approved")) and all(by_id.get(d, {}).get("status") == "done" for d in j.get("depends_on", []))
        stale = {j["id"]: ready(j) for j in jobs if j.get("give_way_min") is not None and j.get("status", "pending") == "pending"
                 and ready(j) != bool(j.get("ready_since"))}
        if not stale:
            return
        stamp = _dt.datetime.fromtimestamp(now, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def change(data):
            for j in data["jobs"]:
                if j["id"] in stale and j.get("status", "pending") == "pending":
                    if stale[j["id"]]:
                        j["ready_since"] = stamp
                    else:
                        j.pop("ready_since", None)
        mutate_queue(self.queue, change)

    def apply_capacity_overrides(self, data: dict) -> None:
        """QUEUE.json `defaults.capacities` overrides the Capacities defaults, re-read every tick (2026-12-14:
        leave headroom so timings stay sound and nothing swaps). Unknown keys are ignored with a note."""
        import dataclasses
        if not hasattr(self, "_base_caps"):
            self._base_caps = self.caps
        defaults = data.get("defaults") or {}
        over = live_capacities(defaults, self.clock() if defaults.get("capacities_until") else 0.0)
        known = {f.name for f in dataclasses.fields(self._base_caps)}
        good = {k: v for k, v in over.items() if k in known}
        for k in set(over) - known:
            print(f"[queue {utc_now()}] ignoring unknown capacity '{k}'", file=sys.stderr, flush=True)
        new = dataclasses.replace(self._base_caps, **good) if good else self._base_caps
        if new != self.caps:
            print(f"[queue {utc_now()}] capacities: {good or 'defaults'}", flush=True)
        self.caps = new

    SHARE_STEADY_S = 90.0

    def share_step(self, data: dict) -> None:
        """QUEUE.json `defaults.kaggle_share` = {"remote": "private"} shares Kaggle with the hourly cloud check
        (kshare.py): every shard is claimed in the shared record before its push, and the Kaggle part of the queue is
        published there. Absent (the default): nothing changes."""
        cfg = (data.get("defaults") or {}).get("kaggle_share")
        if cfg and not isinstance(cfg, dict):
            if cfg != getattr(self, "_bad_share", None):
                self.out(f"ignoring defaults.kaggle_share = {cfg!r}: it must be like {{\"remote\": \"private\"}}")
            self._bad_share, cfg = cfg, None
        if not cfg:
            if self._kaggle is not None:
                self._kaggle.share = None
            return
        if self.kaggle.share is None:
            from .kshare import BRANCH, Share
            self.kaggle.share = Share("mac", root=self.root, remote=cfg.get("remote", "private"),
                                      branch=cfg.get("branch", BRANCH), clock=self.clock,
                                      steady_s=self.SHARE_STEADY_S)
            self.out("sharing Kaggle with the cloud check")
        self.kaggle.share.beat()
        self.kaggle.share.maybe_publish(data, self.caps, self.out)

    def tick(self) -> Plan:
        now = self.clock()
        if not self.plan_only:
            data = load_queue(self.queue)
            self.auto.before(data)
            self.note_ready(load_queue(self.queue)["jobs"], now)
            self.share_step(data)          # before poll_running: a "pushing" shard kept over a restart needs a claim too
            if cascade_skips([dict(j) for j in data["jobs"]]):
                mutate_queue(self.queue, lambda latest: cascade_skips(latest["jobs"]))
            self.poll_running()
            self.guard_step(load_queue(self.queue)["jobs"])
        qdata = load_queue(self.queue)
        jobs = qdata["jobs"]
        self.apply_capacity_overrides(qdata)
        if self.plan_only:
            cascade_skips(jobs)
        self.legacy = self.detect_legacy(jobs)
        state = self.build_state(jobs, now)
        plan = _planner.plan(state, now)
        if self.plan_only:
            self.print_plan(plan, state, now)
        else:
            self.apply_plan(plan)
            self.housekeeping(plan, now)
            self.auto.after(plan, state.host.guard_block or "")
        return plan

    # ---- heartbeat and post-write-up cleanup (2026-12-15) -----------------------------------------------------------
    HEARTBEAT_S = 600.0

    def housekeeping(self, plan: Plan, now: float) -> None:
        """A log line every HEARTBEAT_S even when nothing changes (a quiet log looked like a hang on 2026-12-15),
        and the start of a clean-up (sweep.py, only inside the project folder: every 12
        hours and after a job that wrote a lot; a process of its own, so that it can't hold up a tick). Never raises."""
        try:
            if now - getattr(self, "_last_heartbeat", -1e18) >= self.HEARTBEAT_S:
                self._last_heartbeat = now
                nxt = []
                for r in plan.reservations[:3]:
                    at = _dt.datetime.fromtimestamp(r.at, _dt.timezone.utc).strftime("%H:%MZ") \
                        if not _math.isinf(r.at) else "?"
                    nxt.append(f"{r.job_id} at {at}")
                self.out(f"heartbeat: running {', '.join(sorted(self.active)) or 'nothing'}; "
                         f"started now {', '.join(s.job_id for s in plan.starts) or 'nothing'}; "
                         f"next {'; '.join(nxt) or 'nothing booked'}")
        except Exception as exc:
            self.out(f"heartbeat failed: {exc}")
        try:
            from . import cleanup as _cleanup
            cfg = _cleanup.cleanup_config(self.queue)
            if not cfg["enabled"] or (in_test_mode() and (is_live_path(self.root) or not cfg["explicit"])):
                return
            from . import sweep as _sweep
            p = getattr(self, "_sweep", None)
            if p is not None and p.poll() is None:
                return
            if p is not None:
                self._sweep = None
                if p.returncode:
                    self.out(f"clean-up failed (exit {p.returncode}); see {_sweep.OWN}/sweep.out")
            if now - getattr(self, "_sweep_t", -1e18) < _sweep.RETRY_S or plan.starts:
                return
            why = _sweep.due(self.root, self.queue, cfg, time.time())
            if why and not _sweep.in_the_way(self.root, self.queue):
                self._sweep_t = now
                self._sweep = _sweep.start(self.root, self.queue, why)
                self.out(f"clean-up started ({ {'timer': '12-hourly', 'job': 'after a job', 'disk': 'the disk is nearly full'}[why]})")
        except Exception as exc:
            self.out(f"cleanup pass failed: {exc}")

    def print_plan(self, plan: Plan, state: QueueState, now: float) -> None:
        stamp = _dt.datetime.fromtimestamp(now, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines = [f"=== plan-only tick {stamp} ==="]
        for d in self.legacy.described:
            lines.append(f"legacy runner: {d}")
        if self.legacy.ps_failed:
            lines.append(f"NO NEW STARTS: process table unreadable ({self.legacy.ps_failed}); last reservations kept")
        if self.legacy.bare_pids:
            lines.append(f"NO NEW STARTS: a legacy runner owns the whole queue (pid {self.legacy.bare_pids[0]}); "
                         f"`run` would refuse to start")
        for a in state.foreign:
            lines.append(f"foreign (untouched, counted busy): {a.job_id} [{a.resource}]")
        for a in state.running:
            lines.append(f"running (ours): {a.job_id} [{a.resource}]")
        for s in plan.starts:
            extra = f" shards {list(s.shards)}" if s.shards else (
                " alone" if s.alloc.exclusive else f" {s.alloc.cores:g} cores {s.alloc.mem_gb:g} GB")
            lines.append(f"WOULD START {s.job_id} [{s.alloc.resource}]{extra}")
        for r in plan.reservations:
            at = _dt.datetime.fromtimestamp(r.at, _dt.timezone.utc).strftime("%H:%MZ") if not _math.isinf(r.at) else "?"
            lines.append(f"reserve {r.job_id} [{r.resource}] at {at}")
        for n in plan.notes:
            lines.append(f"note: {n}")
        print("\n".join(lines), flush=True)

    # ---- main loop --------------------------------------------------------------------------------------------------
    def _install_signals(self):
        def handler(signum, _frame):
            self.signal_stop = True
        old = {}
        for sig in (_signal.SIGTERM, _signal.SIGHUP, _signal.SIGINT):
            try:
                old[sig] = _signal.signal(sig, handler)
            except ValueError:      # not the main thread (tests)
                pass
        return old

    def _nothing_left(self, jobs: list[dict[str, Any]]) -> bool:
        for j in jobs:
            if self.only and not j["id"].startswith(self.only):
                continue
            st = j.get("status", "pending")
            if st == "running":
                return False
            if st == "pending" and (self.run_unapproved or j.get("approved")):
                return False
        return True

    def run(self, adopt_legacy_kaggle: Iterable[str] = ()) -> int:
        if self.plan_only:
            while True:
                self.tick()
                if self.once or self.no_wait:
                    return 0
                self.sleep(self.poll_s)
        jobs = load_queue(self.queue)["jobs"]
        self.legacy = self.detect_legacy(jobs)
        if self.legacy.ps_failed:
            print(f"[queue] refusing to start: cannot read the process table to look for legacy runners "
                  f"({self.legacy.ps_failed})", file=sys.stderr, flush=True)
            return 3
        if self.legacy.bare_pids:
            print(f"[queue] refusing to start: a legacy runner owns the whole queue: {'; '.join(self.legacy.described)}",
                  file=sys.stderr, flush=True)
            return 3
        self.adopt_all()
        if adopt_legacy_kaggle:
            errs = self.adopt_legacy_kaggle(adopt_legacy_kaggle)
            for e in errs:
                print(f"[queue] adopt-legacy-kaggle: {e}", file=sys.stderr, flush=True)
            if errs:
                return 2
        old = self._install_signals()
        try:
            while True:
                ctrl = read_control(self.queue)
                if self.signal_stop or (ctrl and ctrl.get("command") == "stop"):
                    leave = self.signal_stop or bool(ctrl.get("leave_running"))
                    if leave:
                        jobs = {j["id"]: j for j in load_queue(self.queue)["jobs"]}
                        for jid, att in list(self.active.items()):
                            j = jobs.get(jid)
                            ad = self.adapter_for(j or {"id": jid})
                            if j is not None and ad is not None:
                                ad.stop(j, "scheduler stop", leave_running=True)
                        self.out(f"stopping, leaving {len(self.active)} job(s) running for the next scheduler")
                        return 0
                    if not self.draining:
                        self.out("stop requested: stopping running jobs")
                    self.draining = True
                    jobs = {j["id"]: j for j in load_queue(self.queue)["jobs"]}
                    for jid in list(self.active):
                        j = jobs.get(jid)
                        ad = self.adapter_for(j or {"id": jid})
                        if j is None or ad is None:
                            continue
                        if ad is self.kaggle:
                            # push.sh can't cancel a kernel: detach, leaving the job running for the next scheduler
                            ad.stop(j, "scheduler stop", leave_running=True)
                            self.active.pop(jid, None)
                            self.out(f"{jid}: Kaggle job left running (kernels can't be cancelled); adopt it later")
                        else:
                            ad.stop(j, "interrupted")
                elif ctrl and ctrl.get("command") == "drain" and not self.draining:
                    self.out("drain requested: no new starts; exiting when nothing of ours runs")
                    self.draining = True
                plan = self.tick()
                if self.draining and not self.active:
                    return 0
                if not self.active and (self.once or (self.max_jobs > 0 and self.started >= self.max_jobs)) \
                        and self.started > 0:
                    return 0
                if self.no_wait and not self.active and not plan.starts:
                    return 0
                if self.until_empty and not self.active and self._nothing_left(load_queue(self.queue)["jobs"]):
                    return 0
                self.sleep(self.poll_s)
        finally:
            for sig, h in old.items():
                try:
                    _signal.signal(sig, h)
                except ValueError:
                    pass
            if not self.plan_only:
                try:
                    clear_control(self.queue)
                except Exception:
                    pass


def run(queue: Path, locks: Path, audit_lock: Path, root: Path, poll_s: float, run_unapproved: bool = False,
        only: tuple[str, ...] = (), once: bool = False, max_jobs: int = 0, no_wait: bool = False,
        until_empty: bool = False, plan_only: bool = False, adopt_legacy_kaggle: Iterable[str] = (),
        **kw: Any) -> int:
    """`exp_queue.py run`: the packing scheduler (called by cli._run_loop under the runner pid lock; plan-only runs
    without the lock and writes nothing)."""
    s = Scheduler(queue, locks, audit_lock, root, poll_s, run_unapproved=run_unapproved, only=only, once=once,
                  max_jobs=max_jobs, no_wait=no_wait, until_empty=until_empty, plan_only=plan_only, **kw)
    return s.run(adopt_legacy_kaggle=tuple(adopt_legacy_kaggle))
