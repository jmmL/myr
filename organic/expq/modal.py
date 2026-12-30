"""Modal executor (exp 171 §2.7). Disabled until 135 settles (Capacities.modal_enabled = False, ENABLED = False).

`modal run --detach <app>::<function> [args]` launches the job; the app keeps running if the scheduler or the client
dies. The adapter polls `modal app list --json`, then pulls the job's outputs from its volume with
`modal volume get`. Everything slow (status checks, downloads, stop) runs in worker threads with timeouts; poll()
only collects their results.

Job fields (spec): `modal: {app, function, args, volume, outputs, function_timeout_s, out_dir, done_file?}`,
`cost_cap_usd`, `approved_cost_usd` (set only by explicit approval, never by a generic edit).
Refusals (start returns ok=False, nothing launched):
  - adapter disabled (default);
  - `approved_cost_usd` missing or below `cost_cap_usd` (or no cost cap);
  - no `modal.function_timeout_s`: the cost cap must live in the Modal function's own timeout, so it does not depend
    on the scheduler being alive; the adapter also stops the app a little after that timeout as a second line.
Runtime state is kept under shards_state["modal"] (no new runtime field): {app_id, state, launched_ts, ...}.
In test mode (QUEUE_TEST=1) only a stub binary named in QUEUE_MODAL_BIN is allowed; the real `modal` is refused.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional

from .interfaces import Adapter, AdoptResult, CollectResult, PollResult, StartResult
from .store import ROOT, in_test_mode, resolve_path, utc_now

ENABLED = False
APP_ID_RE = re.compile(r"\bap-[A-Za-z0-9]+\b")


class ModalAdapter(Adapter):
    name = "modal"
    resources = ("modal-cpu", "modal-gpu")

    def __init__(self, enabled: Optional[bool] = None, root: Path = ROOT, modal_bin: Optional[str] = None,
                 clock: Callable[[], float] = time.time, status_poll_s: float = 30.0, stop_grace_s: float = 300.0,
                 max_dl_attempts: int = 3, workers: int = 3):
        self.enabled = ENABLED if enabled is None else enabled
        self.root = Path(root)
        self.modal_bin = modal_bin or os.environ.get("QUEUE_MODAL_BIN") or "modal"
        self._clock = clock
        self.status_poll_s = status_poll_s
        self.stop_grace_s = stop_grace_s
        self.max_dl_attempts = max_dl_attempts
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="modal")
        self._flights: dict[tuple, Future] = {}
        self._cache: dict[tuple, dict] = {}
        self._procs: dict[tuple, subprocess.Popen] = {}

    # ---- guards ---------------------------------------------------------------------------------------------------
    def _check_bin(self) -> Optional[str]:
        resolved = shutil.which(self.modal_bin) or self.modal_bin
        if in_test_mode():
            if not os.environ.get("QUEUE_MODAL_BIN") and self.modal_bin == "modal":
                return "QUEUE_TEST=1 refuses the real modal binary: set QUEUE_MODAL_BIN to a stub"
            if "stubs" not in os.path.realpath(resolved) and not os.environ.get("QUEUE_ALLOW_FAKE_MODAL"):
                return f"QUEUE_TEST=1: {resolved} is not a stub (path must contain 'stubs/')"
        return None

    def check_approval(self, job: dict) -> Optional[str]:
        """Return a refusal reason, or None when the job may be launched."""
        if not self.enabled:
            return "modal adapter disabled (exp 171 §8)"
        m = job.get("modal")
        if not isinstance(m, dict) or not m.get("app") or not m.get("function"):
            return "job has no modal.app / modal.function"
        cap = job.get("cost_cap_usd")
        if not isinstance(cap, (int, float)) or cap <= 0:
            return "no cost_cap_usd"
        appr = job.get("approved_cost_usd")
        if not isinstance(appr, (int, float)) or appr < cap:
            return f"approved_cost_usd {appr!r} < cost_cap_usd {cap}: needs explicit approval"
        fts = m.get("function_timeout_s")
        if not isinstance(fts, (int, float)) or fts <= 0:
            return "modal.function_timeout_s missing: the cost cap must live in the Modal function's own timeout"
        return self._check_bin()

    # ---- helpers --------------------------------------------------------------------------------------------------
    @staticmethod
    def _key(job: dict) -> tuple:
        return (job["id"], job.get("attempt_id"))

    def _out_dir(self, job: dict) -> Path:
        return resolve_path(job["modal"].get("out_dir", f"organic/runs/modal-{job['id']}"), self.root)

    def _state(self, job: dict) -> dict:
        key = self._key(job)
        if key not in self._cache:
            self._cache[key] = copy.deepcopy((job.get("shards_state") or {}).get("modal") or {})
        return self._cache[key]

    def _run(self, args: list, timeout: float) -> tuple:
        try:
            r = subprocess.run([self.modal_bin, *args], capture_output=True, text=True, timeout=timeout,
                               cwd=str(self.root))
            return r.returncode, (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            return 124, "timeout"
        except OSError as e:
            return 127, str(e)

    def wait_idle(self, timeout: float = 30.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if all(f.done() for f in list(self._flights.values())):
                return True
            time.sleep(0.01)
        return False

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _patch(self, st: dict) -> dict:
        return {"shards_state": {"modal": copy.deepcopy(st)}}

    # ---- worker tasks ---------------------------------------------------------------------------------------------
    def _task_status(self, app_id: str) -> tuple:
        rc, out = self._run(["app", "list", "--json"], 60)
        if rc != 0:
            return ("unknown", out)
        try:
            rows = json.loads(out)
        except ValueError:
            return ("unknown", out[-200:])
        for row in rows if isinstance(rows, list) else []:
            rid = row.get("App ID") or row.get("app_id") or row.get("id")
            if rid == app_id:
                s = str(row.get("State") or row.get("state") or "").lower()
                return ("stopped" if "stop" in s or "complete" in s else "running", s)
        return ("absent", "")

    def _task_download(self, volume: str, outputs: list, dest: Path) -> tuple:
        dest.mkdir(parents=True, exist_ok=True)
        for rem in outputs:
            rc, out = self._run(["volume", "get", "--force", volume, rem, str(dest)], 1800)
            if rc != 0:
                return (rc, f"{rem}: {out[-200:]}")
        return (0, "ok")

    def _task_stop(self, app_id: str) -> tuple:
        return self._run(["app", "stop", app_id], 60)

    # ---- protocol -------------------------------------------------------------------------------------------------
    def start(self, job: dict, alloc: Any = None) -> StartResult:
        why = self.check_approval(job)
        if why:
            return StartResult(ok=False, reason=why)
        m = job["modal"]
        out_dir = self._out_dir(job)
        out_dir.mkdir(parents=True, exist_ok=True)
        log = out_dir / "modal_run.log"
        cmd = [self.modal_bin, "run", "--detach", f"{m['app']}::{m['function']}", *[str(a) for a in m.get("args", [])]]
        env = os.environ.copy()
        env.update({str(k): str(v) for k, v in job.get("env", {}).items()})
        try:
            fh = log.open("a")
            fh.write(f"[{utc_now()}] LAUNCH: {' '.join(cmd)}\n")
            fh.flush()
            proc = subprocess.Popen(cmd, cwd=str(self.root), env=env, stdout=fh, stderr=subprocess.STDOUT,
                                    start_new_session=True)
        except OSError as e:
            return StartResult(ok=False, reason=f"modal launch failed: {e}")
        self._procs[self._key(job)] = proc
        st = {"state": "launching", "app_id": None, "launched_ts": self._clock(), "launched_utc": utc_now(),
              "log": str(log), "dl_attempts": 0, "last_status_ts": 0.0, "client_rc": None}
        self._cache[self._key(job)] = st
        return StartResult(ok=True, runtime={**self._patch(st), "pid": proc.pid, "started_utc": utc_now()})

    def poll(self, job: dict) -> PollResult:
        key = self._key(job)
        st = self._state(job)
        if not st:
            return PollResult(state="lost", note="no modal state")
        m = job["modal"]
        now = self._clock()
        note = ""
        if st["app_id"] is None:
            try:
                txt = Path(st["log"]).read_text()
            except OSError:
                txt = ""
            hit = APP_ID_RE.search(txt)
            if hit:
                st["app_id"] = hit.group(0)
                st["state"] = "running"
        proc = self._procs.get(key)
        if proc is not None and st.get("client_rc") is None and proc.poll() is not None:
            st["client_rc"] = proc.returncode
        if st["app_id"] is None and st.get("client_rc") not in (None,):
            st["state"] = "error"
            st["error"] = f"modal run exited rc={st['client_rc']} without an app id"
        # collect worker results
        for kind in ("status", "download", "stop"):
            fut = self._flights.get(key + (kind,))
            if fut is None or not fut.done():
                continue
            del self._flights[key + (kind,)]
            try:
                res = fut.result()
            except Exception as exc:  # noqa: BLE001
                res = ("unknown", repr(exc)) if kind == "status" else (1, repr(exc))
            if kind == "status":
                tag = res[0]
                if tag == "stopped" or (tag == "absent" and st["state"] == "running"
                                        and st.get("client_rc") is not None):
                    st["state"] = "stopped"
            elif kind == "download":
                if res[0] == 0:
                    done = m.get("done_file")
                    if done and not (self._out_dir(job) / Path(done).name).exists():
                        st.update(state="error", error=f"done_file {done} missing after download")
                    else:
                        st["state"] = "collected"
                else:
                    st["dl_attempts"] = int(st.get("dl_attempts", 0)) + 1
                    note = f"download failed: {res[1]}"
                    if st["dl_attempts"] >= self.max_dl_attempts:
                        st.update(state="error", error=f"download_failed: {res[1]}")
        busy = any((key + (k,)) in self._flights for k in ("status", "download", "stop"))
        # wall: the Modal function's own timeout is the cost cap; the scheduler-side stop is a second line only
        limit = float(m.get("function_timeout_s", 0)) + self.stop_grace_s
        if st["state"] == "running" and now - st["launched_ts"] > limit and not busy:
            st.update(state="error", error="wall_cap")
            if st["app_id"]:
                self._flights[key + ("stop",)] = self._pool.submit(self._task_stop, st["app_id"])
        elif st["state"] == "running" and not busy and now - float(st.get("last_status_ts", 0)) >= self.status_poll_s:
            st["last_status_ts"] = now
            self._flights[key + ("status",)] = self._pool.submit(self._task_status, st["app_id"])
        elif st["state"] == "stopped" and not busy:
            self._flights[key + ("download",)] = self._pool.submit(
                self._task_download, m["volume"], list(m.get("outputs", [])), self._out_dir(job))
        finished = st["state"] in ("collected", "error")
        return PollResult(state="exited" if finished else "running", runtime=self._patch(st),
                          last_activity=now, note=note or f"modal {st['state']} {st.get('app_id') or ''}".strip())

    def collect(self, job: dict) -> CollectResult:
        st = self._state(job)
        rt = self._patch(st)
        if st.get("state") == "collected":
            return CollectResult(rc=0, reason="ok", runtime=rt)
        if st.get("error") == "wall_cap":
            return CollectResult(rc=124, reason="wall_cap", runtime=rt)
        return CollectResult(rc=1, reason=str(st.get("error", "modal job failed")), runtime=rt)

    def stop(self, job: dict, reason: str, leave_running: bool = False) -> None:
        key = self._key(job)
        st = self._state(job)
        if not leave_running and st.get("app_id"):
            self._flights[key + ("stop",)] = self._pool.submit(self._task_stop, st["app_id"])
        if leave_running:
            self._cache.pop(key, None)

    def adopt(self, job: dict) -> AdoptResult:
        ms = (job.get("shards_state") or {}).get("modal")
        if not ms or not ms.get("app_id"):
            return AdoptResult(adopted=False, reason="orphaned: modal job has no recorded app id")
        self._cache[self._key(job)] = copy.deepcopy(ms)
        return AdoptResult(adopted=True, runtime={})
