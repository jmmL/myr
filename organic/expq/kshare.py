"""Shared Kaggle record: lets the Mac scheduler and the hourly cloud check (kcloud.py) both start Kaggle shards without
ever starting the same one.

The record is one JSON file (kaggle.json) on one branch (default `queue-control`) of the private GitHub repo; the Mac's status
board (autopilot.py) is a second file there, and a write to one leaves the other as it is. Every write is a
compare-and-swap: a one-commit branch pushed with `--force-with-lease=<the commit we read>`, which GitHub refuses if
anyone wrote in between; the writer then reads again and redoes its change. The branch never grows a history and never
exists as a local branch.

  {"version": 1,
   "mac":    {"ts", "utc", "enabled", "code", "capacities", "known", "jobs": [...]},      written by the Mac only
             ("known": a kernel that surely exists, so the cloud can tell a new name from a failed login)
   "claims": {"<slug>": {"by": "mac"|"cloud", "who", "ts", "utc", "state": "claimed"|"maybe"|"pushed",
                         "new": the name did not exist when it was claimed, "adopted_by"}},
   "cloud":  {"ts", "utc", "finished": {"<slug>": {...}}, "reported": [job ids]}}     written by the cloud check only

Rule: nobody pushes a shard without holding its claim, and neither side ever takes over the other's claim, except that
the Mac clears a cloud claim that is 3 hours old and has no kernel. Safety does not depend on guessing whether the Mac
is awake: a Mac that wakes in the middle of a cloud check asks
for the same claim, is told the cloud has it, and polls that kernel instead. If GitHub can't be reached nothing is
pushed. No keys, names or home paths go in the record.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from .store import ROOT, utc_now

BRANCH = "queue-control"
FILE = "kaggle.json"
BOARD = "board.json"          # the queue's status, answers and verdicts (autopilot.py), on the same branch
CLAIM_KEEP_S = 60 * 86400.0
RETAKE_S = 45 * 60.0          # a cloud claim whose push was never confirmed can be cleared by a later cloud check
MAC_RETAKE_S = 3 * 3600.0     # ... and by the Mac, if no cloud check has (the hourly task may be off)
PUBLISH_EVERY_S = 600.0
PUBLISH_MIN_GAP_S = 60.0
# Spec fields the cloud needs to plan and push a shard; everything else (descriptions, commands, log paths) stays home.
JOB_FIELDS = ("id", "exp_id", "resource", "status", "attempt_id", "approved", "priority", "depends_on", "gate_result",
              "env", "kaggle", "wall_cap_h", "shards_state", "kill_requested", "started_utc")
SHARD_FIELDS = ("state", "slug", "pushed_ts")      # never "error": Kaggle's messages contain the account name
KAGGLE_RES = ("kaggle-cpu", "kaggle-gpu")
GAP_S = 180.0                 # scheduler ticks further apart than this: the machine slept in between
TICK_CREDIT_S = 30.0          # one gap between ticks proves at most this much time awake
NO_BRANCH_RE = re.compile(r"couldn't find remote ref", re.I)


class ShareError(RuntimeError):
    """The record could not be read or written. Callers push nothing."""


def code_digest(root: Path = ROOT) -> str:
    """Identifies the scripts that become the kernel: the cloud refuses to push with other versions than the Mac's."""
    h = hashlib.sha256()
    for name in ("push.sh", "run_kaggle.py"):
        h.update((Path(root) / "organic" / "cloud" / "kaggle" / name).read_bytes())
    return h.hexdigest()[:16]


def killed_in(data: dict[str, Any], job: dict[str, Any]) -> bool:
    """Whether `exp_queue.py kill` recorded a kill that the Mac's snapshot of this job may not show yet: it names the
    snapshot's attempt, or it is newer than the snapshot (the job was started and killed since)."""
    gone = (data.get("killed") or {}).get(job.get("id")) or {}
    return bool(gone) and (gone.get("attempt") == job.get("attempt_id")
                           or gone.get("ts", 0.0) > (data.get("mac") or {}).get("ts", 0.0))


class Share:
    def __init__(self, side: str, root: Path = ROOT, remote: str = "private", branch: str = BRANCH, who: str = "",
                 clock: Callable[[], float] = time.time, timeout_s: float = 60.0, tries: int = 6,
                 steady_s: float = 0.0, file: str = FILE):
        if side not in ("mac", "cloud"):
            raise ValueError(f"side must be mac or cloud, got {side!r}")
        self.side, self.root, self.remote, self.branch, self.file = side, Path(root), remote, branch, file
        self.who, self.clock, self.timeout_s, self.tries = who, clock, timeout_s, tries
        self.steady_s = steady_s           # Mac: how long the scheduler must have ticked without a gap (0: no check)
        self._beat, self._awake = float("-inf"), 0.0
        self._lock = threading.Lock()      # adapter worker threads share one local tracking ref
        self._last_pub = 0.0
        self._last_digest = ""
        self._pub: Optional[threading.Thread] = None
        self.last_error = ""

    # ---- brief wake-ups -------------------------------------------------------------------------------------------
    def beat(self) -> None:
        """Called every scheduler tick."""
        now = self.clock()
        gap = now - self._beat
        self._awake = 0.0 if gap > GAP_S else self._awake + min(gap, TICK_CREDIT_S)
        self._beat = now

    def steady(self) -> bool:
        """False just after a start or a wake-up. A sleeping Mac wakes for a few seconds every 15 minutes or so; it must
        not look in charge then, nor claim a shard and fall asleep holding it."""
        if not self.steady_s:
            return True
        return self.clock() - self._beat <= GAP_S and self._awake >= self.steady_s

    # ---- git ------------------------------------------------------------------------------------------------------
    def _git(self, *args: str, stdin: Optional[str] = None) -> tuple[int, str, str]:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_AUTHOR_NAME="queue", GIT_AUTHOR_EMAIL="queue@localhost",
                   GIT_COMMITTER_NAME="queue", GIT_COMMITTER_EMAIL="queue@localhost", LC_ALL="C")
        try:
            r = subprocess.run(["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", *args], cwd=self.root, env=env, input=stdin, capture_output=True, text=True,
                               timeout=self.timeout_s)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return 124, "", str(exc)
        return r.returncode, r.stdout.strip(), r.stderr.strip()

    def _must(self, *args: str, stdin: Optional[str] = None) -> str:
        rc, out, err = self._git(*args, stdin=stdin)
        if rc:
            raise ShareError(f"git {args[0]}: {err[-200:]}")
        return out

    def _read(self) -> tuple[str, dict[str, Any]]:
        track = f"refs/expq/{self.branch}-{self.side}" + ("" if self.file == FILE else f"-{Path(self.file).stem}")
        empty = {"version": 1, "claims": {}} if self.file == FILE else {"version": 1}
        rc, _, err = self._git("fetch", "-q", "--no-tags", "--no-write-fetch-head", self.remote,
                               f"+refs/heads/{self.branch}:{track}")
        if rc:
            if NO_BRANCH_RE.search(err):
                return "", empty
            raise ShareError(f"cannot read the shared record: {err[-200:]}")
        oid = self._must("rev-parse", track)
        if not self._must("ls-tree", oid, "--", self.file):
            return oid, empty                 # only the branch's other file is there yet
        try:
            data = json.loads(self._must("cat-file", "blob", f"{oid}:{self.file}"))
        except ValueError as exc:
            raise ShareError(f"the shared record is not valid JSON: {exc}") from exc
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("claims", None if self.file == FILE else {}), dict):
            raise ShareError("the shared record has an unknown format")
        return oid, data

    def read(self) -> dict[str, Any]:
        with self._lock:
            return self._read()[1]

    def update(self, change: Callable[[dict[str, Any]], Any]) -> Any:
        """Read, change, write only if nobody wrote meanwhile; else again. `change` may run several times and must
        give the same answer when its own earlier write went through but the reply was lost."""
        err = ""
        with self._lock:
            for k in range(self.tries):
                old, data = self._read()
                before = json.dumps(data, sort_keys=True)
                result = change(data)
                text = json.dumps(data, indent=1, sort_keys=True)
                if json.dumps(data, sort_keys=True) == before:
                    return result
                blob = self._must("hash-object", "-w", "--stdin", stdin=text + "\n")
                others = [ln for ln in self._must("ls-tree", old).splitlines() if ln.split("\t", 1)[1] != self.file] if old else []
                tree = self._must("mktree", stdin="\n".join([*others, f"100644 blob {blob}\t{self.file}"]) + "\n")
                commit = self._must("commit-tree", tree, "-m", f"queue record ({self.side})")
                rc, _, err = self._git("push", "-q", "--no-verify",
                                       f"--force-with-lease=refs/heads/{self.branch}:{old}", self.remote,
                                       f"{commit}:refs/heads/{self.branch}")
                if rc == 0:
                    return result
                time.sleep(min(2.0, 0.1 * 2 ** k))
        raise ShareError(f"cannot write the shared record: {err[-200:]}")

    # ---- claims ---------------------------------------------------------------------------------------------------
    def claim(self, slug: str, who: str = "", job_id: str = "", absent: bool = False) -> str:
        """"killed" (cloud only): the job was killed or has left the Mac's queue since the check read it; never push.
        "ours": push it. "theirs": the other side (or an earlier cloud check) has it; never push. "landed": our own
        earlier push of this attempt made the kernel; collect it. `absent`: Kaggle surely has no kernel of this name now.
        A new claim by the Mac also clears what the cloud remembers of an earlier run under this name (the job was reset)."""
        who = who or self.who
        if not self.steady():
            raise ShareError("this machine has only just woken up or started")

        def change(data: dict[str, Any]) -> str:
            now, claims = self.clock(), data["claims"]
            if self.side == "cloud" and job_id and data.get("mac"):
                # read with the claim itself, so a kill recorded at any moment before this stops the push
                j = next((x for x in data["mac"].get("jobs", []) if x.get("id") == job_id), None)
                if j is None or j.get("kill_requested") or killed_in(data, j):
                    return "killed"
            c = claims.get(slug)
            if c is not None:
                if self.side == "cloud":
                    return "ours" if c["by"] == "cloud" and c["who"] == who and c["state"] == "claimed" else "theirs"
                if c["by"] == "cloud" and absent and c["state"] != "pushed" and now - c["ts"] > MAC_RETAKE_S:
                    pass                      # the cloud died before its push, and no cloud check cleared up
                elif c["by"] == "cloud":
                    if c.setdefault("adopted_by", who) == who:
                        return "theirs"       # started by the cloud for this attempt
                    # a later attempt of the same job: someone reset it on the Mac on purpose
                elif c["who"] == who:
                    return "landed" if c.get("new") and not absent else "ours"
            claims[slug] = {"new": absent, "by": self.side, "who": who, "ts": now, "utc": utc_now(), "state": "claimed"}
            cloud = data.get("cloud") or {}
            if self.side == "mac" and cloud:
                (cloud.get("finished") or {}).pop(slug, None)
                cloud["reported"] = [j for j in cloud.get("reported") or [] if j != job_id]
            return "ours"
        return self.update(change)

    def settle(self, slug: str, state: Optional[str], who: str = "") -> None:
        """Record how our push went; None gives the claim back (only when Kaggle certainly did not take the push)."""
        who = who or self.who

        def change(data: dict[str, Any]) -> None:
            c = data["claims"].get(slug)
            if c is None or c["by"] != self.side or c["who"] != who:
                return
            if state is None:
                del data["claims"][slug]
            else:
                c["state"] = state
        self.update(change)

    def record_kill(self, job_id: str, attempt: str) -> None:
        """Written by `exp_queue.py kill` itself: the Mac's next publish may never come (stopped or asleep)."""
        def change(data: dict[str, Any]) -> None:
            now = self.clock()
            killed = {k: v for k, v in (data.get("killed") or {}).items() if now - v.get("ts", 0.0) < CLAIM_KEEP_S}
            old = killed.get(job_id) or {}
            killed[job_id] = old if old.get("attempt") == attempt else {"attempt": attempt, "ts": now}
            data["killed"] = killed
        self.update(change)

    # ---- the Mac's copy of its Kaggle queue -------------------------------------------------------------------------
    def snapshot(self, queue: dict[str, Any], capacities: Any) -> dict[str, Any]:
        jobs = queue["jobs"]
        by_id = {j["id"]: j for j in jobs}
        keep: dict[str, dict[str, Any]] = {}
        for j in jobs:
            if j.get("resource") in KAGGLE_RES and j.get("kaggle") and \
                    j.get("status", "pending") in ("pending", "running"):
                keep[j["id"]] = {k: j[k] for k in JOB_FIELDS if k in j}
                if j.get("shards_state"):
                    keep[j["id"]]["shards_state"] = {i: {k: e[k] for k in SHARD_FIELDS if k in e}
                                                     for i, e in j["shards_state"].items()}
        for j in list(keep.values()):
            for d in j.get("depends_on", []):
                if d in by_id and d not in keep:
                    keep[d] = {k: by_id[d][k] for k in ("id", "resource", "status", "gate_result") if k in by_id[d]}
        known = [(e.get("pushed_ts") or 0.0, e["slug"]) for j in jobs for e in (j.get("shards_state") or {}).values()
                 if e.get("slug") and e.get("state") in ("running", "complete", "collected")]
        return {"enabled": True, "known": max(known)[1] if known else "", "code": code_digest(self.root),
                "capacities": {k: getattr(capacities, k) for k in ("kaggle_cpu_sessions", "kaggle_gpu_sessions")},
                "jobs": [keep[j["id"]] for j in jobs if j["id"] in keep]}      # file order = priority

    def publish(self, snap: dict[str, Any]) -> None:
        def change(data: dict[str, Any]) -> None:
            now = self.clock()
            data["mac"] = dict(snap, ts=now, utc=utc_now())
            data["claims"] = {s: c for s, c in data["claims"].items() if now - c["ts"] < CLAIM_KEEP_S}
        self.update(change)

    def maybe_publish(self, queue: dict[str, Any], capacities: Any, out: Callable[[str], None] = print) -> None:
        """Called every scheduler tick. Publishes in a thread when the Kaggle part of the queue changed, and every
        PUBLISH_EVERY_S as a sign of life. Never raises and never blocks the tick."""
        try:
            now = self.clock()
            if not self.steady() or (self._pub is not None and self._pub.is_alive()) or now - self._last_pub < PUBLISH_MIN_GAP_S:
                return
            snap = self.snapshot(queue, capacities)
            digest = hashlib.sha256(json.dumps(snap, sort_keys=True).encode()).hexdigest()
            if digest == self._last_digest and now - self._last_pub < PUBLISH_EVERY_S:
                return
            self._last_pub = now

            def work() -> None:
                try:
                    self.publish(snap)
                    self._last_digest, self.last_error = digest, ""
                except Exception as exc:  # noqa: BLE001
                    if str(exc) != self.last_error:
                        out(f"shared Kaggle record not updated: {exc}")
                    self.last_error = str(exc)
            self._pub = threading.Thread(target=work, name="kshare", daemon=True)
            self._pub.start()
        except Exception as exc:  # noqa: BLE001
            out(f"shared Kaggle record: {exc}")

