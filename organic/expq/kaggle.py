"""Kaggle executor (exp 137 legacy sharded dispatch; exp 171 §2.6 session hand-out).

Today: `run_kaggle_job`, the legacy blocking dispatch (push all shards, poll, download), moved unchanged.
Phase 1 (cloud builder): KaggleAdapter hands out one shard per free session, saves `shards_state` after every
change ("pushing" written before a push, status checked before any re-push, push time recorded), downloads each
shard as its kernel finishes, adopts legacy jobs by slug (`{slug_prefix}-{i}`), backs off at the session cap, and
does pushes and downloads off the main loop. In test mode (QUEUE_TEST=1) only stub push scripts are allowed.
"""
from __future__ import annotations

import copy
import datetime as dt
import os
import json
import re
import subprocess
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional

from .interfaces import Adapter, AdoptResult, CollectResult, PollResult, StartResult
from .store import ROOT, guard_test_path, in_test_mode, resolve_path, utc_now

KAGGLE_PUSH = ROOT / "organic" / "cloud" / "kaggle" / "push.sh"


def run_kaggle_job(
    job: dict[str, Any],
    log_path: Path,
    poll_s: float,
    root: Path = ROOT,
) -> tuple[int, str]:
    """Dispatch sharded Kaggle CPU/GPU kernels via push.sh, wait for completion, and download outputs."""
    kcfg = job["kaggle"]
    mode = kcfg["mode"]
    slug_prefix = kcfg["slug_prefix"]
    shards = int(kcfg.get("shards", 1))
    total_pairs = int(kcfg.get("total_pairs", 0))
    hours = float(kcfg.get("hours", job.get("wall_cap_h", 2.0)))
    base_seed = int(kcfg.get("seed", 21370))
    out_dir = resolve_path(kcfg["out_dir"], root)
    out_dir.mkdir(parents=True, exist_ok=True)
    enable_gpu = "true" if job.get("resource") == "kaggle-gpu" else "false"
    push_script = str(root / "organic" / "cloud" / "kaggle" / "push.sh")
    guard_test_path(push_script, "Kaggle push script")  # QUEUE_TEST=1: never the live checkout's real push.sh

    env = os.environ.copy()
    env["ENABLE_GPU"] = enable_gpu
    for k, v in job.get("env", {}).items():
        env[str(k)] = str(v)
    for k, v in kcfg.get("extra_env", {}).items():
        env[str(k)] = str(v)

    log_path.parent.mkdir(parents=True, exist_ok=True)
    slugs: list[str] = []
    with log_path.open("a") as lf:
        for i in range(shards):
            slug = f"{slug_prefix}-{i}" if shards > 1 else slug_prefix
            p0 = (total_pairs * i) // shards if total_pairs else 0
            p1 = (total_pairs * (i + 1)) // shards if total_pairs else 0
            cmd = [
                "bash", push_script, "kernel", mode, slug, str(hours), str(base_seed), str(p0), str(p1),
            ]
            lf.write(f"[{utc_now()}] PUSH {slug} pairs=[{p0},{p1}): {' '.join(cmd)}\n")
            lf.flush()
            r = subprocess.run(cmd, cwd=str(root), env=env, stdout=lf, stderr=subprocess.STDOUT)
            if r.returncode != 0:
                return r.returncode, f"kaggle push failed on {slug}"
            slugs.append(slug)

        wall_cap_s = float(job.get("wall_cap_h", hours + 1.0)) * 3600.0
        t0 = time.time()
        pending = set(slugs)
        failed_slugs: list[str] = []
        while pending:
            if time.time() - t0 > wall_cap_s:
                return 124, f"kaggle wall cap exceeded with pending: {sorted(pending)}"
            time.sleep(max(poll_s, 10.0))
            for slug in sorted(pending):
                r = subprocess.run(
                    ["bash", push_script, "status", slug],
                    cwd=str(root),
                    env=env,
                    capture_output=True,
                    text=True,
                )
                txt = (r.stdout + " " + r.stderr).lower()
                lf.write(f"[{utc_now()}] STATUS {slug}: {txt.strip()}\n")
                lf.flush()
                if "complete" in txt:
                    pending.remove(slug)
                    shard_out = out_dir / slug
                    subprocess.run(
                        ["bash", push_script, "output", str(shard_out), slug],
                        cwd=str(root),
                        env=env,
                        stdout=lf,
                        stderr=subprocess.STDOUT,
                    )
                elif "error" in txt or "cancel" in txt:
                    pending.remove(slug)
                    failed_slugs.append(slug)

    if failed_slugs:
        return 1, f"kaggle kernels failed: {failed_slugs}"
    return 0, "ok"





# ---------------------------------------------------------------------------------------------------------------------
# KaggleAdapter (exp 171 §2.6, §8)
# ---------------------------------------------------------------------------------------------------------------------
# shards_state (runtime field) is a dict keyed by the shard index as a string:
#   {"0": {"state": "pushing|running|complete|error|collected", "slug", "pushed_utc", "pushed_ts", "push_id",
#          "started_utc", "collected_utc", "seen_live", "retry_after", "backoffs", "push_attempts", "dl_attempts",
#          "unknown_n", "missing_n", "alive_ts" (when it was asked and said "running"), "lost_n" (useless answers in a
#          row, asked past the cap), "maybe_pushed" (a first push whose reply was lost), "error", "legacy"}, ...}
# A shard that has not been handed out yet has no entry. "pushing" is written (and saved by the scheduler) BEFORE any
# push is made: start() only returns the patch; the push itself is launched by the next poll(), and it always asks
# Kaggle for the slug's status first, so a restart between "pushing" and the push (or after the push, before the
# state was saved) can never push a live kernel twice.
#
# A KILLED job (job["kill_requested"], saved in the queue file, so it holds after a restart too) never pushes again.
# Kaggle cannot be told to stop a kernel: its cancel call (POST /api/v1/kernels/cancel-session/{id}, in kagglesdk 0.1.40)
# needs a session id that no public call returns (github.com/Kaggle/kaggle-cli issue 1169 and PR 1255, checked 27 Dec
# 2026). So parts not handed out end at once with error "killed", and the job stays running until Kaggle says every
# part it did push has ended (stop those by hand on its page). Finished parts are still downloaded. With sharing on,
# the cloud check may have pushed parts this machine never handed out, so those are looked for too (never pushed).
TERMINAL = ("collected", "error")
CAP_RE = re.compile(r"maximum\s+(batch\s+)?(cpu|gpu|tpu)?\s*(batch\s+)?session\s+count|too many requests|\b429\b", re.I)
ERROR_WORDS = ("error", "cancel", "fail")
MISSING_RE = re.compile(r"not found|\b404\b|does not exist|no such kernel|could not find", re.I)
# Kaggle's answer for a kernel that does not exist, but also for a private one or a doubtful login: never "missing" by itself.
DENIED_RE = re.compile(r"cannot access kernel .*kernels\.get' was denied", re.I | re.S)
SERVER_RE = re.compile(r"\b50[0234] (?:server )?error|bad gateway|gateway time-?out|service unavailable", re.I)
BUSY_RE = re.compile(r"too many requests|\b429 client error|http 429|\(429\)|rate limited", re.I)   # wait, no attempts used
# This machine could not reach Kaggle (asleep, no network): says nothing about the kernel and uses up no attempts.
OFFLINE_RE = re.compile(r"NameResolutionError|failed to resolve|nodename nor servname|name or service not known|temporary failure in "
                        r"name resolution|NewConnectionError|ConnectTimeout|connection (?:refused|aborted|reset)|network is "
                        r"(?:unreachable|down)|no route to host|timed out|connection broken|IncompleteRead|SSLEOFError|"
                        r"UNEXPECTED_EOF|timeout after \d", re.I)
UNKNOWN_MAX = 20   # past the wall cap: give up after this many answers in a row that say nothing
SENDING = "Pushing PRIVATE"      # push.sh prints this just before the push itself: without it nothing was sent
REFUSED = "kernel push error"   # the CLI prints this and still exits 0
PUSH_ID_RE = re.compile(r"(?:version|ref|id)\D{0,12}(\d{3,})", re.I)


def parse_kernel_status(rc: int, text: str) -> str:
    """Map `push.sh status` output to complete | error | running | missing | denied | offline | unknown.

    Only a status line counts as an error: a failed call's own text often says "error" (22 Dec: "NameResolutionError"
    while the Mac slept made a running kernel look finished)."""
    low = (text or "").lower()
    m = re.search(r'status\s*[:=]?\s*"?([a-z_.]+)"?', low)
    if m:
        word = m.group(1).split(".")[-1]
        if word == "complete":
            return "complete"
        if any(w in word for w in ERROR_WORDS):
            return "error"
        if word in ("queued", "running", "new", "starting", "pending"):
            return "running"
    if OFFLINE_RE.search(low) or (rc != 0 and BUSY_RE.search(low)):
        return "offline"
    if DENIED_RE.search(low):
        return "denied"
    if MISSING_RE.search(low):
        return "missing"
    if rc != 0:
        return "unknown"
    if "complete" in low:           # legacy substring rules (run_kaggle_job)
        return "complete"
    if "error" in low or "cancel" in low:
        return "error"
    if "running" in low or "queued" in low:
        return "running"
    return "unknown"


def _parse_utc(s: Any) -> Optional[float]:
    if not s:
        return None
    try:
        return dt.datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return None


def _utc(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class KaggleAdapter(Adapter):
    """One shard per free session; non-blocking (pushes, status checks and downloads run in worker threads with
    timeouts, results are collected by poll()). Never writes QUEUE.json: every method returns runtime patches."""

    name = "kaggle"
    resources = ("kaggle-cpu", "kaggle-gpu")

    def __init__(self, root: Path = ROOT, push_script: Optional[str] = None, clock: Callable[[], float] = time.time,
                 status_poll_s: float = 60.0, stale_grace_s: float = 180.0, backoff_s: float = 120.0,
                 backoff_max_s: float = 900.0, push_timeout_s: float = 600.0, status_timeout_s: float = 90.0,
                 output_timeout_s: float = 1800.0, max_push_attempts: int = 3, max_dl_attempts: int = 5,
                 workers: int = 4, share: Any = None):
        self.root = Path(root)
        self.share = share           # kshare.Share: claim a shard in the shared record before pushing it (None: off)
        self.push_script = str(push_script or os.environ.get("QUEUE_PUSH_SH") or
                               self.root / "organic" / "cloud" / "kaggle" / "push.sh")
        self._clock = clock
        self.status_poll_s = status_poll_s
        self.stale_grace_s = stale_grace_s
        self.backoff_s = backoff_s
        self.backoff_max_s = backoff_max_s
        self.push_timeout_s = push_timeout_s
        self.status_timeout_s = status_timeout_s
        self.output_timeout_s = output_timeout_s
        self.max_push_attempts = max_push_attempts
        self.max_dl_attempts = max_dl_attempts
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="kaggle")
        self._flights: dict[tuple, Future] = {}      # (job_id, attempt, shard, kind) -> in-flight worker task
        self._cache: dict[tuple, dict] = {}          # (job_id, attempt) -> shards_state (we are its only writer)
        self._log_lines: dict[tuple, list] = {}
        self._killed: set[tuple] = set()             # (job_id, attempt) that must not push; push threads read it
        self.kill_asked: Callable[[dict], bool] = lambda job: False   # the scheduler's look at the queue file, now

    # ---- guards ---------------------------------------------------------------------------------------------------
    def _guard(self) -> None:
        guard_test_path(self.push_script, "Kaggle push script")
        if in_test_mode() and os.path.realpath(self.push_script) == os.path.realpath(KAGGLE_PUSH):
            raise RuntimeError(f"QUEUE_TEST=1 refuses the real push.sh ({self.push_script}); use a stub script")

    # ---- helpers --------------------------------------------------------------------------------------------------
    @staticmethod
    def _key(job: dict) -> tuple:
        return (job["id"], job.get("attempt_id"))

    @staticmethod
    def _kcfg(job: dict) -> dict:
        return job["kaggle"]

    def _slug(self, job: dict, i: int) -> str:
        k = self._kcfg(job)
        n = int(k.get("shards", 1))
        return f"{k['slug_prefix']}-{i}" if n > 1 else k["slug_prefix"]

    def _out_dir(self, job: dict) -> Path:
        return resolve_path(self._kcfg(job)["out_dir"], self.root)

    def _env(self, job: dict) -> dict:
        env = os.environ.copy()
        env["ENABLE_GPU"] = "true" if job.get("resource") == "kaggle-gpu" else "false"
        for k, v in job.get("env", {}).items():
            env[str(k)] = str(v)
        for k, v in self._kcfg(job).get("extra_env", {}).items():
            env[str(k)] = str(v)
        return env

    def _cap_s(self, job: dict) -> float:
        k = self._kcfg(job)
        hours = float(k.get("hours", job.get("wall_cap_h", 2.0)))
        return float(job.get("wall_cap_h", hours + 1.0)) * 3600.0

    def _state(self, job: dict) -> dict:
        key = self._key(job)
        if key not in self._cache:
            self._cache[key] = copy.deepcopy(job.get("shards_state") or {})
        return self._cache[key]

    def _log(self, job: dict, msg: str) -> None:
        self._log_lines.setdefault(self._key(job), []).append(f"[{utc_now()}] {msg}")
        try:
            lp = job.get("log_path")
            path = resolve_path(lp, self.root) if lp else self._out_dir(job) / "kaggle_adapter.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as fh:
                fh.write(self._log_lines[self._key(job)][-1] + "\n")
        except OSError:
            pass

    def _run(self, args: list, env: dict, timeout: float) -> tuple[int, str]:
        try:
            self._guard()                # test mode: never run the real push.sh, whatever the entry point
            r = subprocess.run(["bash", self.push_script, *args], cwd=str(self.root), env=env,
                               capture_output=True, text=True, timeout=timeout)
            return r.returncode, (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            return 124, f"timeout after {timeout}s"
        except RuntimeError as e:
            return 126, str(e)
        except OSError as e:
            return 127, str(e)

    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Block until every in-flight worker task has finished (tests; the scheduler never calls this)."""
        end = time.time() + timeout
        while time.time() < end:
            if all(f.done() for f in list(self._flights.values())):
                return True
            time.sleep(0.01)
        return False

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    # ---- worker tasks (run in threads; no shared mutation, return plain tuples) ----------------------------------
    def _task_check_killed(self, job: dict, slug: str, env: dict, maybe: bool) -> tuple:
        """A killed job's shard with no confirmed push: is it on Kaggle, or could it still get there? Never pushes."""
        claim = None
        if self.share is not None:
            try:
                claim = self.share.read()["claims"].get(slug)
            except Exception as e:  # noqa: BLE001
                return ("offline", f"can't read the shared record: {e}")
        attempt = str(job.get("attempt_id") or "")
        ours = bool(claim) and (claim.get("adopted_by", attempt) == attempt if claim["by"] == "cloud"
                                else claim.get("who") == attempt)
        if claim and claim["by"] == "cloud" and "adopted_by" not in claim:     # from this run, or an earlier one?
            ours = float(claim.get("ts") or 0.0) >= (_parse_utc(job.get("started_utc")) or float("inf"))
        landed = maybe or ours
        rc, out = self._run(["status", slug], env, self.status_timeout_s)
        st = parse_kernel_status(rc, out)
        if st == "running" or (st in ("complete", "error") and landed):
            return ("live", out)
        if st == "denied":
            exists, why = self._exists(slug, env)
            if exists is None:
                return ("offline", f"can't tell whether {slug} exists, {why}")
            if exists:
                return ("live", out) if landed else ("offline", f"{slug} exists but Kaggle refuses its status")
            st = "missing"
        if st in ("complete", "error") and (self.share is None or claim):
            # perhaps our own push whose note was lost, perhaps an earlier run of this name: never counted as a result
            return ("unproven", out)
        if st in ("missing", "complete", "error"):
            from .kshare import RETAKE_S
            if claim and claim.get("state") in ("claimed", "maybe") and self._clock() - claim.get("ts", 0.0) < RETAKE_S:
                return ("offline", f"a push of {slug} may still be on its way")
            return ("killed", out)
        return ("offline", out)                          # no usable answer: ask again, never assume

    def _task_push(self, job: dict, i: int, slug: str, env: dict, maybe: bool = False) -> tuple:
        """Status first: a live kernel is adopted, never pushed again. Then push, and only when Kaggle answered.
        `maybe`: an earlier push of this slug, which did not exist before it, may have landed; a finished run is then ours."""
        rc, out = self._run(["status", slug], env, self.status_timeout_s)
        st = parse_kernel_status(rc, out)
        if st == "running" or (maybe and st in ("complete", "error")):
            return ("live", out)
        if st == "offline":
            return ("offline", out)
        if st == "denied":   # a new name, unless our own list, fetched whole, says otherwise
            exists, why = self._exists(slug, env)
            if exists is None:
                return ("offline", f"can't tell whether {slug} exists, {why}")
            if maybe and exists:
                return ("live", out)         # it did not exist before our push, so the push landed
            if not maybe and not exists:
                st = "missing"
        if st in ("unknown", "denied"):
            return ("fail", f"no usable status, rc={rc}: {out[:300]}")
        if self._key(job) in self._killed:     # killed while the status was asked: nothing claimed, nothing sent
            return ("killed", "killed before the push")
        share, who = self.share, ""
        if share is not None:
            if share.side == "cloud" and st != "missing":
                return ("exists", out)       # the cloud never replays a slug; only a reset on the Mac may
            who = share.who if share.side == "cloud" else str(job.get("attempt_id") or "")
            try:
                got = share.claim(slug, who, job["id"], absent=st == "missing")
            except Exception as e:  # noqa: BLE001
                return ("offline", f"no claim, not pushed: {e}")
            if got == "killed":
                return ("killed", out)
            if got == "landed":              # we stopped after the push, before saving that it was made
                return ("live", f"our own earlier push made this kernel: {out}")
            if got == "theirs":
                if share.side == "cloud":
                    return ("theirs", out)
                if st in ("complete", "error"):
                    return ("live", f"started and finished by the cloud check: {out}")
                return ("held", "claimed by the cloud check; waiting for it to show up on Kaggle")
        # The claim takes a while (GitHub), so look once more, at the queue file too, just before the push.
        if self._key(job) in self._killed or self.kill_asked(job):
            if share is not None:
                try:
                    share.settle(slug, None, who)
                except Exception:  # noqa: BLE001  the claim then stands, which is the safe side
                    pass
            return ("killed", "killed before the push")
        tag, out = self._push_now(job, i, slug, env, st)
        if share is not None:
            try:
                if tag == "cap" or (tag == "offline" and st == "missing"):      # certainly not on Kaggle
                    share.settle(slug, None, who)
                elif tag != "fail":
                    share.settle(slug, "pushed" if tag == "pushed" else "maybe", who)
            except Exception as e:  # noqa: BLE001
                out = f"{out} (shared record not updated: {e})"      # the claim stands, which is the safe side
        return (tag, out)

    def _push_now(self, job: dict, i: int, slug: str, env: dict, st: str) -> tuple:
        k = self._kcfg(job)
        total, n = int(k.get("total_pairs", 0)), int(k.get("shards", 1))
        p0 = (total * i) // n if total else 0
        p1 = (total * (i + 1)) // n if total else 0
        hours = float(k.get("hours", job.get("wall_cap_h", 2.0)))
        args = ["kernel", k["mode"], slug, str(hours), str(int(k.get("seed", 21370))), str(p0), str(p1)]
        rc, out = self._run(args, env, self.push_timeout_s)
        if rc == 0 and REFUSED not in out.lower():
            return ("pushed", out)
        if CAP_RE.search(out):
            return ("cap", out)
        if rc == 124:
            return ("maybe-timeout" if st == "missing" else "fail", out)
        if OFFLINE_RE.search(out):
            return ("maybe" if st == "missing" and SENDING in out else "offline", out)
        if st == "missing" and SENDING in out and SERVER_RE.search(out):
            return ("maybe-timeout", out)    # Kaggle may have made the kernel all the same
        return ("fail", f"rc={rc}: {out[-300:]}")

    def _exists(self, slug: str, env: dict) -> tuple[Optional[bool], str]:
        """Whether a kernel whose status was denied is one of ours, by our own list fetched whole; None: can't tell."""
        rc, mine = self._run(["mine"], env, self.push_timeout_s)
        lines = mine.split("\n")
        if rc != 0 or "LIST COMPLETE" not in lines:
            return None, f"the list of our kernels failed, rc={rc}: {mine[-200:]}"
        return slug in lines, ""

    def _task_status(self, slug: str, env: dict) -> tuple:
        rc, out = self._run(["status", slug], env, self.status_timeout_s)
        return (parse_kernel_status(rc, out), out)

    def _deadline_stopped(self, job: dict, slug: str) -> bool:
        """True when the shard's own command stopped at its deadline (valid partial output, not a crash)."""
        try:
            st = json.loads((self._out_dir(job) / slug / "command_status.json").read_text())
        except (OSError, ValueError):
            return False
        return bool(st.get("stopped_at_deadline"))

    def _task_output(self, slug: str, dest: str, env: dict) -> tuple:
        rc, out = self._run(["output", dest, slug], env, self.output_timeout_s)
        return (rc, out)

    def _submit(self, key: tuple, fn: Callable, *a: Any) -> None:
        self._flights[key] = self._pool.submit(fn, *a)

    # ---- protocol -------------------------------------------------------------------------------------------------
    def start(self, job: dict, alloc: Any = None, shards: Optional[tuple] = None) -> StartResult:
        """Hand out shards. `shards` (or alloc.shards / alloc['shards'], i.e. planner Start.shards) lists the shard
        indices to push now; call again on later ticks for the rest. Returns the "pushing" state to save; the push is
        launched by the next poll(), after the scheduler has saved it."""
        k = job.get("kaggle")
        if not k:
            return StartResult(ok=False, reason="job has no kaggle config")
        try:
            self._guard()
        except Exception as e:  # noqa: BLE001
            return StartResult(ok=False, reason=str(e))
        n = int(k.get("shards", 1))
        if shards is None:
            shards = getattr(alloc, "shards", None) if alloc is not None and not isinstance(alloc, dict) else None
            if shards is None and isinstance(alloc, dict):
                shards = alloc.get("shards")
        st = self._state(job)
        todo = [i for i in (range(n) if not shards else shards) if 0 <= int(i) < n and str(int(i)) not in st]
        if job.get("kill_requested"):
            todo = []
        if not shards:
            slots = getattr(alloc, "slots", 0) if alloc is not None and not isinstance(alloc, dict) else (
                (alloc or {}).get("slots", 0))
            if slots:
                todo = todo[: int(slots)]
        self._out_dir(job).mkdir(parents=True, exist_ok=True)
        now = self._clock()
        for i in todo:
            st[str(int(i))] = {"state": "pushing", "slug": self._slug(job, int(i)), "pushed_utc": None,
                               "pushed_ts": None, "push_id": None, "started_utc": None, "collected_utc": None,
                               "seen_live": False, "retry_after": 0.0, "backoffs": 0, "push_attempts": 0,
                               "dl_attempts": 0, "unknown_n": 0, "missing_n": 0, "handed_out_ts": now}
        runtime: dict = {"shards_state": copy.deepcopy(st)}
        if not job.get("started_utc"):
            runtime["started_utc"] = _utc(now)
        return StartResult(ok=True, runtime=runtime)

    def sessions_in_use(self, job: dict) -> int:
        """Kaggle sessions this job holds now (shards pushing, running or being downloaded count as 1 each, except
        downloads, which no longer hold a session)."""
        return sum(1 for e in self._state(job).values() if e["state"] in ("pushing", "running"))

    def unstarted_shards(self, job: dict) -> list:
        st = self._state(job)
        return [i for i in range(int(self._kcfg(job).get("shards", 1))) if str(i) not in st]

    def poll(self, job: dict) -> PollResult:
        key = self._key(job)
        st = self._state(job)
        env = self._env(job)
        now = self._clock()
        changed: list = []
        notes: list = []
        cap_s = self._cap_s(job)
        killed = bool(job.get("kill_requested")) or key in self._killed
        if killed:
            self._killed.add(key)
            for i in self.unstarted_shards(job):
                st[str(i)] = ({"state": "error", "error": "killed", "slug": self._slug(job, i)} if self.share is None
                              else {"state": "pushing", "slug": self._slug(job, i)})   # the cloud may have pushed it
                changed.append(str(i))
            since = _parse_utc(str(job.get("kill_requested") or "").split(" ")[0])
            for e in st.values():
                if e["state"] == "error" and e.get("maybe_pushed") and str(e.get("error")).startswith("push_failed"):
                    e.update(state="pushing", retry_after=0.0)       # it may have landed: look before calling it over
                    e.pop("error")
                # Nothing pushed before the kill outlives its own time limit, so a question still unanswered when asked
                # after that ends it (ask first: the answer may be there once this machine is back).
                if e["state"] == "pushing" and since is not None and float(e.get("check_ts") or 0.0) - since > cap_s:
                    e.update(state="error", error="killed_unconfirmed")
        for sk in sorted(st, key=int):
            e = st[sk]
            i = int(sk)
            fkey = key + (i,)
            # ---- collect finished worker results -------------------------------------------------------------
            for kind in ("push", "status", "output"):
                fut = self._flights.get(fkey + (kind,))
                if fut is None or not fut.done():
                    continue
                del self._flights[fkey + (kind,)]
                try:
                    res = fut.result()
                except Exception as exc:  # noqa: BLE001
                    res = ("fail", f"{kind} task crashed: {exc!r}") if kind == "push" else (
                        ("unknown", repr(exc)) if kind == "status" else (1, repr(exc)))
                self._apply(job, e, kind, res, now, changed, notes)
            # ---- schedule new work -----------------------------------------------------------------------------
            busy = any((fkey + (kd,)) in self._flights for kd in ("push", "status", "output"))
            if busy or e["state"] in TERMINAL or now < float(e.get("retry_after") or 0.0):
                continue
            if e["state"] == "pushing" and killed:
                e["asked_ts"] = now
                self._submit(fkey + ("push",), self._task_check_killed, job, e["slug"], env, bool(e.get("maybe_pushed")))
            elif e["state"] == "pushing":
                self._log(job, f"PUSH {e['slug']} (shard {i}): status check, then push")
                self._submit(fkey + ("push",), self._task_push, job, i, e["slug"], env,
                             bool(e.get("maybe_pushed")))
            elif e["state"] == "running":
                pushed_ts = e.get("pushed_ts")
                over = pushed_ts is not None and now - pushed_ts > cap_s
                # Ask first: a kernel may have finished in time while this machine was away. The cap ends only a kernel
                # that Kaggle called running after the cap had passed, or one that nobody can say anything about.
                # (A killed job's part that Kaggle still calls running is not ended by the cap: it must be seen to end.)
                if over and ((not killed and float(e.get("alive_ts") or 0.0) - pushed_ts > cap_s)
                             or int(e.get("lost_n") or 0) >= UNKNOWN_MAX):
                    e.update(state="error", error="wall_cap")
                    self._log(job, f"WALL CAP {e['slug']} after {now - pushed_ts:.0f}s")
                    changed.append(sk)
                    continue
                if now - float(e.get("last_status_ts") or 0.0) >= self.status_poll_s:
                    e["last_status_ts"] = now
                    self._submit(fkey + ("status",), self._task_status, e["slug"], env)
            elif e["state"] == "complete":
                self._submit(fkey + ("output",), self._task_output, e["slug"], str(self._out_dir(job) / e["slug"]),
                             env)
        for e in st.values():
            if e["state"] == "pushing" and float(e.get("retry_after") or 0.0) > now and e.get("backoffs"):
                notes.append(f"{e['slug']}: session cap, retry in {float(e['retry_after']) - now:.0f}s")
        total = int(self._kcfg(job).get("shards", 1))
        terminal = sum(1 for e in st.values() if e["state"] in TERMINAL)
        done = terminal == total
        n_in = self.sessions_in_use(job)
        runtime = {"shards_state": copy.deepcopy(st)}
        note = (f"{terminal}/{total} shards finished, {n_in} sessions held, "
                f"{len(self.unstarted_shards(job))} not handed out" + ("; " + "; ".join(notes) if notes else ""))
        return PollResult(state="exited" if done else "running", runtime=runtime, live_procs=n_in,
                          last_activity=now if changed or not done else None, note=note)

    def _apply(self, job: dict, e: dict, kind: str, res: tuple, now: float, changed: list, notes: list) -> None:
        slug = e["slug"]
        if kind == "push":
            tag, out = res
            self._log(job, f"PUSH RESULT {slug}: {tag} {str(out).strip()[-200:]}")
            if tag in ("live", "pushed"):
                if tag == "pushed" or not e.get("pushed_ts"):
                    e["pushed_ts"] = now
                    e["pushed_utc"] = _utc(now)
                m = PUSH_ID_RE.search(out or "")
                if m and tag == "pushed":
                    e["push_id"] = m.group(1)
                e["state"] = "running"
                e["seen_live"] = tag == "live"
                e["last_status_ts"] = now
                if tag == "live":
                    e["started_utc"] = e.get("started_utc") or _utc(now)
            elif tag == "killed" or (tag == "cap" and self._key(job) in self._killed):
                e.update(state="error", error="killed")
            elif tag == "unproven":
                e.update(state="error", error="killed_unconfirmed")
            elif self._key(job) in self._killed and tag not in ("live", "pushed"):
                e["maybe_pushed"] = bool(e.get("maybe_pushed")) or tag in ("maybe", "maybe-timeout")
                e["check_n"] = int(e.get("check_n") or 0) + 1       # still "pushing": only ever looked at from here
                e["check_ts"] = float(e.get("asked_ts") or now)     # the answer may arrive after a sleep
                e["retry_after"] = now + 60.0
            elif tag == "cap":
                e["backoffs"] = int(e.get("backoffs", 0)) + 1
                wait = min(self.backoff_max_s, self.backoff_s * (2 ** (e["backoffs"] - 1)))
                e["retry_after"] = now + wait
            elif tag == "held":
                e["retry_after"] = now + 300.0
            elif tag in ("offline", "maybe"):
                e["maybe_pushed"] = bool(e.get("maybe_pushed")) or tag == "maybe"
                e["retry_after"] = now + 60.0
            else:
                if tag == "maybe-timeout":
                    e["maybe_pushed"] = True
                e["push_attempts"] = int(e.get("push_attempts", 0)) + 1
                if e["push_attempts"] >= self.max_push_attempts:
                    e.update(state="error", error=f"push_failed: {out}"[:300])
                else:
                    e["retry_after"] = now + 60.0 * e["push_attempts"]
        elif kind == "status":
            st, out = res
            asked = float(e.get("last_status_ts") or now)   # the answer may arrive after a sleep
            e["last_status_ts"] = now
            pushed_ts = e.get("pushed_ts")
            fresh = e.get("seen_live") or (pushed_ts is not None and asked - pushed_ts >= self.stale_grace_s)
            past = pushed_ts is not None and asked - pushed_ts > self._cap_s(job)
            e["lost_n"] = int(e.get("lost_n") or 0) + 1 if st in ("unknown", "denied") and past else 0
            if st == "running":
                e["seen_live"] = True
                e["alive_ts"] = asked
                e["unknown_n"] = e["missing_n"] = 0
                e["started_utc"] = e.get("started_utc") or _utc(now)
            elif st in ("complete", "error"):
                if not fresh:
                    self._log(job, f"STATUS {slug}: stale {st} ignored (run predates push)")
                    notes.append(f"{slug}: stale {st} ignored")
                elif st == "complete":
                    e["state"] = "complete"
                    e["unknown_n"] = e["missing_n"] = 0
                else:
                    # A shard stopped at its own deadline (command_status.json stopped_at_deadline) ends as a Kaggle
                    # ERROR but its output is valid: download it, then decide in the "output" branch.
                    e.update(state="complete", kernel_error=True)
                    e["unknown_n"] = e["missing_n"] = 0
            elif st == "missing":
                e["missing_n"] = int(e.get("missing_n", 0)) + 1
                if fresh and e["missing_n"] >= 3:
                    e.update(state="error", error="kernel_missing")
            elif st != "offline":
                e["unknown_n"] = int(e.get("unknown_n", 0)) + 1
            self._log(job, f"STATUS {slug}: {st} -> {e['state']}")
        else:  # output
            rc, out = res
            if rc == 0 and e.get("kernel_error") and not self._deadline_stopped(job, slug):
                e.update(state="error", error="kernel_error")
                self._log(job, f"KERNEL ERROR {slug}: output has no deadline stop, not counted as collected")
            elif rc == 0:
                e.update(state="collected", collected_utc=_utc(now))
                if e.pop("kernel_error", None):
                    self._log(job, f"{slug}: kernel ERROR was a deadline stop with valid output")
                self._log(job, f"COLLECTED {slug}")
            elif rc != 124 and OFFLINE_RE.search(str(out)):   # 124: may be too large to fetch in time, so it counts
                self._log(job, f"OFFLINE {slug}: download put off")
                e["retry_after"] = now + 60.0
            elif BUSY_RE.search(str(out)):
                e["dl_waits"] = int(e.get("dl_waits") or 0) + 1
                wait = min(self.backoff_max_s, self.backoff_s * (2 ** min(e["dl_waits"] - 1, 10)))
                self._log(job, f"RATE LIMITED {slug}: download put off for {wait:.0f}s")
                e["retry_after"] = now + wait
            else:
                e["dl_attempts"] = int(e.get("dl_attempts", 0)) + 1
                self._log(job, f"DOWNLOAD FAILED {slug} (attempt {e['dl_attempts']}): {str(out)[-200:]}")
                if e["dl_attempts"] >= self.max_dl_attempts:
                    e.update(state="error", error="download_failed")
                else:
                    e["retry_after"] = now + 60.0
        changed.append(slug)

    def collect(self, job: dict) -> CollectResult:
        st = self._state(job)
        bad = sorted(((e["slug"], e.get("error", "?")) for e in st.values() if e["state"] != "collected"))
        runtime = {"shards_state": copy.deepcopy(st)}
        if job.get("kill_requested") and (bad or len(st) < int(self._kcfg(job).get("shards", 1))):
            return CollectResult(rc=137, reason="killed", runtime=runtime)
        if not bad:
            return CollectResult(rc=0, reason="ok", runtime=runtime)
        if any(err == "wall_cap" for _, err in bad):
            return CollectResult(rc=124, reason="wall_cap", runtime=runtime)
        return CollectResult(rc=1, reason=f"kaggle kernels failed: {bad}", runtime=runtime)

    def stop(self, job: dict, reason: str, leave_running: bool = False) -> None:
        """leave_running only detaches (scheduler restart, reset). Otherwise this is a kill: nothing more is pushed, and
        poll() goes on watching the parts already on Kaggle (no cancel call works, see the top of this section)."""
        key = self._key(job)
        if not leave_running:
            self._killed.add(key)
            for e in self._state(job).values():
                if e["state"] == "pushing":
                    e["retry_after"] = 0.0        # a backoff must not delay looking
            for fk, fut in list(self._flights.items()):
                if fk[:2] == key and fk[3] == "push" and fut.cancel():      # not started: the shard gets checked
                    self._flights.pop(fk, None)
            self._log(job, f"STOP ({reason}): no further shards will be pushed; kernels already on Kaggle keep running "
                           f"until stopped by hand or their time limit")
            return
        for fk, fut in list(self._flights.items()):
            if fk[:2] == key:
                fut.cancel()
                if fut.done() or fut.cancelled():
                    self._flights.pop(fk, None)
        self._cache.pop(key, None)

    def adopt(self, job: dict) -> AdoptResult:
        """Re-attach. (a) job has shards_state: keep it (a "pushing" shard is recovered by status-before-push in
        poll). (b) LEGACY job (running under the old runner, no shards_state): rebuild one shard entry per slug
        from kaggle.slug_prefix + shards and let poll() check each slug and download completed ones. Never pushes."""
        k = job.get("kaggle")
        if not k:
            return AdoptResult(adopted=False, reason="orphaned: no kaggle config")
        key = self._key(job)
        self._cache.pop(key, None)
        if job.get("shards_state"):
            self._cache[key] = copy.deepcopy(job["shards_state"])
            return AdoptResult(adopted=True, runtime={})
        n = int(k.get("shards", 1))
        started_ts = _parse_utc(job.get("started_utc"))
        now = self._clock()
        st: dict = {}
        for i in range(n):
            st[str(i)] = {"state": "running", "slug": self._slug(job, i), "pushed_utc": job.get("started_utc"),
                          "pushed_ts": started_ts if started_ts is not None else now - 86400.0, "push_id": None,
                          "started_utc": None, "collected_utc": None, "seen_live": False, "retry_after": 0.0,
                          "backoffs": 0, "push_attempts": 0, "dl_attempts": 0, "unknown_n": 0, "missing_n": 0,
                          "legacy": True}
            if job.get("kill_requested"):      # perhaps never pushed: ask Kaggle first, report only what is there
                st[str(i)].update(state="pushing", maybe_pushed=True)
        self._cache[key] = st
        self._out_dir(job).mkdir(parents=True, exist_ok=True)
        self._log(job, f"ADOPT legacy job by slug: {[e['slug'] for e in st.values()]}; never re-pushed")
        return AdoptResult(adopted=True, runtime={"shards_state": copy.deepcopy(st)})
