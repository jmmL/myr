"""Lets the queue run without a standing Claude thread (AUTOPILOT.md): takes in job files that threads push to GitHub,
gives approvals their date or condition, restarts what is safe to restart, and publishes status, answers and verdicts.

Switch: QUEUE.json `defaults.autopilot = {"remote": "private"}`, re-read every tick; `"submit": false` keeps everything but the
intake. Absent: the scheduler does exactly what it did before. Git and hashing run on one worker thread, never in the tick.
"""
from __future__ import annotations

import csv
import getpass
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import at_commit, budget, inputs, jail, looks, planner, pull, submit, sweep, usage, writeup
from .kshare import BOARD, BRANCH, Share
from .local import GO_CACHE
from .store import (ACTIVE_STATUSES, NO_MACHINE, RUNTIME_FIELDS, drop_allowance, live_capacities, TERMINAL_STATUSES, add_jobs, archived_jobs, atomic_write, deps_satisfied, disable_job, edit_job, file_lock, load_history,
                    load_queue, move_job, mutate_queue, resume_attempt, retry_job, utc_now)

DIR = "organic/runs/queue-v2"
LEDGER, EVENTS = f"{DIR}/submissions.json", f"{DIR}/board_events.json"
RUNNER = "organic/expq/at_commit.py"
SCAN_S, PUBLISH_S, GAP_S, SWEEP_S, STALL_S = 120.0, 600.0, 60.0, 3600.0, 3600.0
KEEP = {"events": 200, "answers": 60, "verdicts": 60, "finished": 40, "off": 60}
MAX_RESTARTS = 3
MAX_GO_CACHE = 10e9
CLEAR_S = 3.0              # how often emptying it looks whether a timing job started
COPY, COPY_S = "queue.json", 86400.0          # a daily copy of the unfinished jobs, beside the board
OWED, NOTES = f"{DIR}/owed.json", "drafts.json"      # what was told as owed; the report drafts, published beside the board


def _load(path: Path, empty: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return empty


def scrub(text: str) -> str:
    """No names, addresses or home paths leave this machine."""
    text = text.replace(str(Path.home()), "~")
    for name in {getpass.getuser(), os.environ.get("KAGGLE_USERNAME", ""), Path.home().name}:
        if len(name) >= 4 and name not in ("root", "user"):
            text = re.sub(re.escape(name), "<name>", text, flags=re.I)
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<address>", text)


def why_failed(job: dict, root: Path) -> str:
    """The reason, with the log's last error lines. Nothing that could be a score: matches print scores as they go."""
    why = scrub(str(job.get("fail_reason") or "unknown"))
    path = Path(root) / job.get("log_path", f"organic/runs/queue/{job['id']}.log")
    try:
        with path.open("rb") as fh:
            at = fh.seek(max(0, path.stat().st_size - 20000))
            lines = fh.read().decode(errors="replace").splitlines()[1 if at else 0:]          # the first may be half a line, with half a name
        tail = scrub("\n".join(ln for ln in lines if len(ln) < 2000 or ln.startswith("=== ["))).rsplit("=== [", 1)[-1].splitlines()
    except OSError:
        tail = []
    if why.startswith("orphaned"):      # carries the log's tail
        why = "orphaned: the machine or the queue stopped while it ran"
    for word in ("REFUSED: ", "DID NO WORK: "):
        hit = [ln for ln in tail if ln.startswith(word)]
        if hit:
            return blank(hit[-1][:500])
    bad = [ln.strip() for ln in tail if re.search(r"error|exception|refus|not found|no such|denied|killed|lacks|missing", ln, re.I)
           and not re.search(r"PROGRESS|score|win|won|loss|lost|elo|sweep|points", ln, re.I)]
    return blank(why + (f": {bad[-1][:300]}" if bad else ""))


def may_build(job: dict) -> bool:
    """Can this job use the Go build cache? A submitted job only if it says that it builds: the limits it runs in close the folder to it."""
    return planner.job_resource(job) in planner.LOCAL and ("submitted" not in job or bool(job.get("builds_lib")))


def go_runs() -> bool:
    """Is a go command or one of its tools running, also one that a thread started by hand? Yes if it can't be told."""
    try:
        r = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, errors="replace", timeout=20, check=True)
    except (OSError, subprocess.SubprocessError):
        return True
    return any(re.search(r"(^|/)(go|compile|link|asm|cgo|vet)$", ln.strip()) for ln in r.stdout.splitlines())


def folder_bytes(top: Path) -> int:
    n = 0
    for d, _, files in os.walk(top):
        for f in files:
            try:
                n += os.lstat(os.path.join(d, f)).st_size
            except OSError:          # gone since it was listed
                pass
    return n


def blank(text: str) -> str:
    """Decimals and percentages could be a score."""
    return re.sub(r"\d*\.\d+\s*%?|\d+\s*%", "#", text)


COLAB_STATUS = "organic/runs/colab/status.json"      # written by the Colab controllers for the tracker's Colab lane


def colab_lane(status: dict, job: dict) -> dict:
    """What the controller's status file says about this running job, for the board. A file that is about another job, or
    that was last written before this attempt started (a controller writes nothing while it waits for a machine), is no report."""
    try:
        row = next((x for x in status.get("jobs") or [] if x.get("id") == job["id"]), None)
        at = str(status.get("updated_utc") or "")
        if row is None or at < str(job.get("started_utc") or ""):
            return {"machine": "none reported yet"}
        ses, units = status.get("session") or {}, status.get("compute_units") or {}
        out = {"machine": "yes" if ses.get("state") == "running" else "none yet", "gpu": ses.get("gpu"), "progress": row.get("progress_text"),
               "units_used": units.get("used"), "units_cap": units.get("cap"), "as_of": at[:15] + "0Z" if len(at) >= 16 else at}
        return {k: v for k, v in out.items() if v is not None}
    except (AttributeError, KeyError, TypeError):
        return {"machine": "status file not readable"}


def may_restart(job: dict, reason: str) -> str | None:
    """Why this ended job can simply go on, or None: stop and report. Only jobs that say they go on where they stopped, only
    after an interruption or their own time limit, never what costs money, reads a match or waits for approval."""
    allowed = job.get("retry_no_machine")     # set only by `approve --retry-no-machine` on the Mac
    if reason == f"exit_{NO_MACHINE}" and isinstance(allowed, int) and job.get("approved") and not job.get("kill_requested"):
        return "no machine was free" if int(job.get("no_machine_tries") or 0) < allowed else None
    if not job.get("resumable") or job.get("look") or job.get("uses") or job.get("kaggle") or job.get("needs_approval") or job.get("kill_requested"):
        return None
    n = int(job.get("auto_restarts") or 0)
    if n >= MAX_RESTARTS or float(job.get("wall_cap_h") or 8) * (n + 2) > submit.LONG_H:      # all runs together stay under what needs a yes
        return None
    if reason.startswith("orphaned"):
        return "it was cut off"
    return {"exit_3": "it ran out of its time and goes on", "wall_cap": "it reached its time cap and goes on"}.get(reason)


def group_alive(pgid: Any) -> bool:
    """Is anything of the job's process group left? Then a second run could work on the same files."""
    try:
        want = int(pgid)
    except (TypeError, ValueError):
        return False
    r = subprocess.run(["ps", "-axo", "pgid=,stat="], capture_output=True, text=True)
    rows = [ln.split() for ln in r.stdout.splitlines()]
    return not rows or any(int(x[0]) == want and not x[1].startswith("Z") for x in rows if len(x) == 2)


class Autopilot:
    def __init__(self, queue: Path, root: Path, clock: Callable[[], float] = time.time, out: Callable[[str], None] = print,
                 steady_s: float = 90.0, runner: str = RUNNER):
        self.queue, self.root, self.clock, self.out, self.steady_s, self.runner = Path(queue), Path(root), clock, out, steady_s, runner
        self.cfg: dict = {}
        self.share: Share | None = None
        self.notes: list[str] = []
        self.hold = ""
        self._work: threading.Thread | None = None
        self._lock = threading.Lock()          # the events file
        self._scan = self._sweep = float("-inf")
        self._pub, self._digest, self._said = float("-inf"), "", ""
        self._copied = float("-inf")
        self._drafts = ""          # not "{}": after a restart, drafts no longer owed are cleared from the published file
        self._heads: dict[str, str] = {}
        self._closed_said = False
        self._stall: dict[str, float] = {}
        self.usage = usage.Clock(self.root)
        self._past: dict | None = None         # idle time from the log, on its way from the worker to the clock's file
        self.left: dict = {}                   # how long the work will last: {"mac", "kaggle", "could"}
        self.speeds: dict = {}                 # what the training logs say: {results folder: {machine, games, hours, speed}}
        self._dry: set[str] = set()            # which machine's running dry was told
        self.code: dict = {}                   # the Mac's copy against top/main (pull.look)
        self._pull_said = ""
        self._faults: dict[str, str] = {}
        self.wake = threading.Event()

    # ---- from the scheduler ---------------------------------------------------------------------------------------------
    def configure(self, data: dict) -> bool:
        cfg = (data.get("defaults") or {}).get("autopilot")
        if not isinstance(cfg, dict):
            self.cfg, self.share = {}, None
            return False
        if self.share is None or cfg != self.cfg:
            self.share = Share("mac", root=self.root, remote=cfg.get("remote", "private"), branch=cfg.get("branch", BRANCH), clock=self.clock,
                               steady_s=self.steady_s, file=BOARD)
            self.out("autopilot on" + ("" if cfg.get("submit", True) else ", without taking in jobs"))
        self.cfg = cfg
        return True

    @property
    def on(self) -> bool:
        return bool(self.cfg)

    def before(self, data: dict) -> None:
        """Start of a tick, before the scheduler polls and plans. Quick, local, never raises."""
        try:
            if not self.configure(data):
                return
            self.share.beat()
            self.apart(self.put_back)
            looks.freeze(self.root, data["jobs"])
            self.apart(lambda: self.budgets(data), "budgets")
            self.approvals(data)
        except Exception as exc:  # noqa: BLE001
            self.out(f"autopilot: {exc!r}")

    def after(self, plan: Any, hold: str = "") -> None:
        """End of a tick: note why jobs wait, look for stalls, and hand the slow work to the worker thread."""
        if not self.on:
            return
        try:
            self.notes, self.hold = list(plan.notes), hold or ""
            self.stalls(load_queue(self.queue)["jobs"])
            self.apart(self.count_hours)
            if (self._work is None or not self._work.is_alive()) and self.share.steady():
                self.apart(self.pull)    # not while the worker uses git
                self._work = threading.Thread(target=self.work, name="autopilot", daemon=True)
                self._work.start()
        except Exception as exc:  # noqa: BLE001
            self.out(f"autopilot: {exc!r}")

    def ended(self, job: dict, rc: int, reason: str, patch: dict, started: float) -> tuple[dict, dict | None]:
        """A job of ours ended: turn a look's exit code into its verdict. Only here does the queue learn a score."""
        if self.on and rc in (at_commit.REFUSED, at_commit.NO_WORK) and "submitted" in job:
            patch = patch | {"fail_reason": why_failed(job | {"fail_reason": reason}, self.root)[:300]}
        elif self.on and job.get("look"):
            try:
                return looks.judge(self.root, job, rc, patch, started)
            except Exception as exc:  # noqa: BLE001        a look written by hand can be malformed
                return patch | {"status": "failed", "gate_result": None, "fail_reason": f"no verdict: {exc!r}"[:300]}, None
        return patch, None

    def restart(self, job: dict, attempt: str, reason: str) -> bool:
        why = may_restart(job, reason) if self.on else None
        machine = reason == f"exit_{NO_MACHINE}"
        count, most = ("no_machine_tries", job.get("retry_no_machine")) if machine else ("auto_restarts", MAX_RESTARTS)
        if not why or group_alive(job.get("pgid")) or not resume_attempt(self.queue, job["id"], attempt, why, count):
            return False
        said = f"{why}; back to pending (restart {int(job.get(count) or 0) + 1} of {most})"
        self.out(f"{job['id']}: {said}")
        if machine:
            self.event("retry", job, said)
        return True

    def verdict(self, job: dict, v: dict) -> None:
        try:
            v = looks.settle(self.root, self.queue, job, v)
        except Exception as exc:  # noqa: BLE001
            self.out(f"autopilot: the verdict of {job['id']} was not recorded: {exc!r}")
        self.event("result" if v["over"] else "look", job, looks.words(v))      # "play on" goes on the board only

    def event(self, kind: str, job: dict, text: str) -> None:
        """One thing worth telling. The hourly check passes new ones on (watch.py)."""
        if not self.on:
            return
        with self._lock:
            ev = _load(self.root / EVENTS, [])
            ev.append({"seq": (ev[-1]["seq"] if ev else 0) + 1, "utc": utc_now(), "ts": self.clock(), "kind": kind, "job": job.get("id", ""),
                       "exp_id": job.get("exp_id", ""), "thread": job.get("thread", ""), "title": job.get("thread_title", ""), "text": scrub(text)[:900]})
            atomic_write(self.root / EVENTS, json.dumps(ev[-KEEP["events"]:], indent=1))

    def on_event(self, kind: str, job: dict, extra: dict) -> None:
        """The scheduler's own events (job-failed, needs-writeup, ...). Never raises."""
        try:
            self._on_event(kind, job, extra)
        except Exception as exc:  # noqa: BLE001
            self.out(f"autopilot: {exc!r}")

    def _on_event(self, kind: str, job: dict, extra: dict) -> None:
        if not self.on:
            return
        if kind == "job-failed":
            cur = next((j for j in load_queue(self.queue)["jobs"] if j["id"] == job.get("id")), job)
            behind = [j["id"] for j in load_queue(self.queue)["jobs"] if f"'{job.get('id')}'" in str(j.get("skip_reason", "")) and j.get("status") == "skipped"]
            self.event("failed", job, why_failed(cur, self.root) + (f"; skipped behind it: {', '.join(behind[:6])}" if behind else ""))
        elif kind == "needs-writeup":
            self.event("finished", job, "all its jobs have ended; it needs its write-up")
        elif kind in ("stop-by-hand", "by-hand-done"):
            self.event("byhand" if kind == "stop-by-hand" else "ended", job, str(extra.get("reason", "")))
        elif kind == "speed-regression":
            self.event("failed", job, str(extra.get("reason", "a speed check found the new library slower"))[:300])

    # ---- approvals with a condition (set on the Mac only: exp_queue.py approve ID --not-before / --after-job / --if-verdict) -----
    def approvals(self, data: dict) -> None:
        by_id = {j["id"]: j for j in data["jobs"]}
        ready, void = [], {}
        for j in data["jobs"]:
            w = j.get("approve_when")
            if not w or j.get("approved") or j.get("status", "pending") != "pending":
                continue
            wait = bool(w.get("not_before") and utc_now() < w["not_before"])
            if w.get("after_file"):
                wait |= not (self.root / w["after_file"]).is_file()
            for jid in w.get("after_job") or []:
                dep = by_id.get(jid) or next((a for a in archived_jobs(self.queue) if a["id"] == jid), {})
                st = dep.get("status", "missing")
                if st == "done" and not deps_satisfied({"depends_on": [jid]}, {jid: dep}):
                    void[j["id"]] = f"{jid} ended but failed its gate or was a match that is over"
                wait |= st != "done"
                if st in ("failed", "skipped", "disabled", "missing"):
                    void[j["id"]] = f"{jid} is {st}"
            for jid, want in (w.get("if_verdict") or {}).items():
                got = next((v["verdict"] for v in reversed(looks.verdicts(self.root)) if v["job"] == jid), None)
                wait |= got != want
                if got is not None and got != want:
                    void[j["id"]] = f"{jid} said \"{got}\", not \"{want}\""
            if not wait and j["id"] not in void:
                ready.append(j["id"])
        if not ready and not void:
            return

        def change(d):
            for j in d["jobs"]:
                if j["id"] in ready and j.get("approve_when"):
                    j["approved"], j["approved_note"] = True, f"{utc_now()}: its condition was met: {json.dumps(j.pop('approve_when'))}"
                elif j["id"] in void and j.get("approve_when"):
                    j["approval_void"] = f"{void[j['id']]}; it had: {json.dumps(j.pop('approve_when'))}"
                    drop_allowance(j)
        mutate_queue(self.queue, change)
        for i in ready:
            self.out(f"{i}: approved, its condition was met")
        for i, why in void.items():
            self.event("approval", by_id[i], f"the approval given beforehand no longer applies: {why}")

    def budgets(self, data: dict) -> None:
        """Approves what an experiment's budget covers, and holds what is about a bot no longer in use (budget.py)."""
        bots = budget.bots_now(self.root)
        if not (data.get("experiments") or bots - set(data.get("bots_seen") or []) or any(j.get("target_bot") for j in data["jobs"])):
            return
        archived = archived_jobs(self.queue)

        def change(d):
            held = budget.hold_retired(d, bots)
            return held, budget.cover(d, archived), budget.retired_text(held, d, bots) if held else "", next((dict(j) for j in d["jobs"] if held and j["id"] == held[0][0]), {})
        trial = json.loads(json.dumps(data))
        if not any(change(trial)[:2]) and trial.get("bots_seen") == data.get("bots_seen"):          # nothing to do: don't write the queue file every tick
            return
        held, covered, said, first = mutate_queue(self.queue, change)
        for i in covered:
            self.out(f"{i}: approved, within its experiment's budget")
        if held:
            self.event("held", first, said)

    # ---- the Mac's copy of the code --------------------------------------------------------------------------------------
    def put_back(self) -> None:
        lost = pull.put_back(self.root)
        if lost:
            self.event("copy", {}, lost)

    def pull(self) -> None:
        """Bring it up to date if the worker found something new and nothing is in the way (pull.py). What stops it is told once."""
        if not self.cfg.get("pull") or not self.code:
            return
        c, why = self.code, self.code["why"]
        if c["to"]:
            try:
                wait = pull.pull(self.root, self.queue, c["to"], c["at"])
                if wait:
                    self.code = c | {"waits": wait}
                    return
                self.out(f"the Mac's copy went from {c['at'][:10]} to {c['to'][:10]} of top/main")
                self.code = {}              # looked at again in two minutes
                return
            except Exception as exc:  # noqa: BLE001
                why = str(exc) if isinstance(exc, pull.Stopped) else repr(exc)
                self.code = c | {"to": "", "why": why}
        if why and why != self._pull_said:
            self.event("copy", {}, f"the Mac's copy of the code stays at {c['at'][:10]}, {c['behind']} commits behind top/main: {why}")
        self._pull_said = why

    # ---- running dry ----------------------------------------------------------------------------------------------------
    def supply(self) -> None:
        """How long the waiting work lasts, and a warning, once, when a machine has less than two hours of it."""
        data, now = load_queue(self.queue), self.clock()
        jobs, caps = data["jobs"], self.caps(data)
        times, stuck = usage.Times(load_history(self.queue)["jobs"]), usage.stuck_now(jobs, self.notes, caps)
        left = usage.forecast(jobs, caps, now, times, stuck)
        could = usage.openers(jobs, stuck, now, times, lambda j: why_failed(j, self.root))
        self.left = left | {"could": could}
        for name in ("mac", "kaggle"):
            h = left[name]
            if h is not None and h < usage.SHORT_H and name not in self._dry:
                self._dry.add(name)
                self.event("dry", {}, usage.warning(name, h, could[name]))
            elif h is None or h > usage.FINE_H:
                self._dry.discard(name)

    # ---- stalls --------------------------------------------------------------------------------------------------------
    def stalls(self, jobs: list[dict]) -> None:
        """Told once an episode, after an hour: the Mac has work it can't start. (Having none is told ahead: `supply`.)"""
        now, by_id = self.clock(), {j["id"]: j for j in jobs}
        mac = [j for j in jobs if planner.job_resource(j) in submit.LOCAL]
        ready = [j for j in mac if j.get("status", "pending") == "pending" and j.get("approved") and deps_satisfied(j, by_id)]
        state = None
        if not any(j.get("status") == "running" and not j.get("beside_timing") for j in mac):
            state = "held" if ready else None
        self._stall = {state: self._stall.get(state, now)} if state else {}
        shut = self.closed() if any(j.get("run") and "submitted" in j and j.get("status", "pending") == "pending" for j in jobs) else None
        if shut and not self._closed_said:
            self.event("stall", {}, f"submitted jobs wait: {shut}")
        self._closed_said = bool(shut)
        if not state or now - self._stall[state] < STALL_S:
            return
        self._stall[state] = float("inf")          # told
        why = [n for n in self.notes if n.split(":")[0] in {j["id"] for j in ready}]
        self.event("stall", ready[0], f"nothing has run on the Mac for an hour although {len(ready)} jobs are ready: "
                   f"{(why or [self.hold or 'no reason noted'])[0]}")

    # ---- the worker ----------------------------------------------------------------------------------------------------
    def work(self) -> None:
        try:
            now = self.clock()
            if now - self._scan >= SCAN_S:
                self._scan = now
                for part in (self.supply, self.history, self.look_for_code):
                    self.apart(part)
                if self.cfg.get("submit", True):
                    self.scan()
            if now - self._sweep >= SWEEP_S:
                self._sweep = now
                self.code = {}              # what stood in the way of a pull may be gone
                self.sweep()
                self.owed()
                self.apart(self.read_speeds)
            self.publish()
            self._said = ""
        except Exception as exc:  # noqa: BLE001
            if repr(exc) != self._said:            # once, not every tick while GitHub is away
                self.out(f"autopilot: {exc!r}")
            self._said = repr(exc)

    def apart(self, part: Callable[[], None], name: str = "") -> None:
        """Nice to have: a fault in it is logged once and doesn't stop the taking in of jobs."""
        name = name or part.__name__
        try:
            part()
            self._faults.pop(name, None)
        except Exception as exc:  # noqa: BLE001
            if self._faults.get(name) != repr(exc):
                self.out(f"autopilot: {name}: {exc!r}")
            self._faults[name] = repr(exc)

    def count_hours(self) -> None:
        data = load_queue(self.queue)
        self.usage.tick(data["jobs"], self.caps(data).kaggle_cpu_sessions, self.clock())
        if self._past is not None:
            past, self._past = self._past, None
            self.usage.keep_past(past)

    def history(self) -> None:
        if self._past is None and self.usage.wants_past():
            data = load_history(self.queue)
            self._past = self.usage.past(self.root / usage.LOG, data["jobs"], self.caps(data).kaggle_cpu_sessions)

    def look_for_code(self) -> None:
        if self.cfg.get("pull"):
            self.code = pull.look(self.root, self.cfg.get("remote", "private"), self.code)

    def git(self, *args: str, ok: bool = True) -> str:
        r = subprocess.run(["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", *args], cwd=self.root, capture_output=True, text=True, errors="replace",
                           timeout=300, env=dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C"))
        if r.returncode and ok:
            raise RuntimeError(f"git {args[0]}: {scrub(r.stderr).strip()[-200:]}")
        return r.stdout

    def closed(self) -> str | None:
        """Why no submitted job may run now, or None."""
        return jail.ready(self.root) if not os.environ.get("QUEUE_TEST") else None

    def scan(self) -> None:
        """Look for new job files on the threads' branches."""
        remote = self.cfg.get("remote", "private")
        heads = dict(reversed(ln.split("\t")) for ln in self.git("ls-remote", remote, "refs/heads/claude/*").splitlines())
        failed: list[str] = []
        for ref in sorted(heads):
            if self._heads.get(ref) == heads[ref]:
                continue
            try:
                self.look_at(remote, ref)
                self._heads[ref] = heads[ref]
            except Exception as exc:  # noqa: BLE001        the other branches still get their turn; this one again next time
                failed.append(f"{ref.removeprefix('refs/heads/')}: {exc!r}")
        for ref in self.git("for-each-ref", "--format=%(refname)", "refs/expq/in/").split():
            if "refs/heads/" + ref.removeprefix("refs/expq/in/") not in heads:
                self.git("update-ref", "-d", ref)
        if failed:
            raise RuntimeError("couldn't read " + "; ".join(failed)[:300])

    def look_at(self, remote: str, ref: str) -> None:
        branch = ref.removeprefix("refs/heads/")
        local = f"refs/expq/in/{branch}"
        self.git("fetch", "-q", "--no-tags", "--no-write-fetch-head", remote, f"+{ref}:{local}")
        for ln in filter(None, self.git("ls-tree", "-z", local, "--", submit.DIR + "/").split("\0")):
            meta, path = ln.split("\t", 1)
            if path.endswith(".json"):
                self.take(Path(path).stem, meta.split()[2], branch, local)

    def take(self, name: str, blob: str, branch: str, ref: str) -> None:
        ledger = _load(self.root / LEDGER, {})
        old = ledger.get(name)
        if old and (blob in old["blobs"]):
            return
        answer = {"name": name, "branch": branch, "utc": utc_now(), "ts": self.clock(), "blobs": (old or {}).get("blobs", []) + [blob]}
        try:
            data = json.loads(self.git("cat-file", "blob", blob))
        except ValueError as exc:
            data, bad = {}, [f"not valid JSON: {exc}"]
        else:
            bad = [f"{name} was accepted before; send changes under a new name"] if old and old["answer"] == "accepted" else []
        held: dict = {}
        notes: list[str] = []
        if not submit.NAME.fullmatch(name):
            bad = ["the file's name may hold only letters, digits, dashes and underscores"]
        if not bad:
            try:
                bad, held, notes = self.accept(name, data, branch, ref)
            except Exception as exc:  # noqa: BLE001        one odd file must not hold up the others
                bad = [scrub(f"it couldn't be checked: {exc!r}")[:400]]
        who = data if isinstance(data, dict) else {}
        answer |= {"thread": scrub(str(who.get("thread", "")))[:80], "title": scrub(str(who.get("title", "")))[:80], "answer": "refused" if bad else "accepted"}
        answer |= {"why": bad} if bad else {"jobs": [j["id"] for j in who.get("jobs", [])], "waits_for_approval": held, "notes": notes}
        if old and old["answer"] == "accepted" and bad:
            answer = old | {"blobs": answer["blobs"], "why": bad}          # the first one stands
        path = self.root / LEDGER
        with file_lock(path.with_name(path.name + ".lock")):
            atomic_write(path, json.dumps(ledger | {name: answer}, indent=1))
        job = {"thread": answer["thread"], "thread_title": answer["title"], "id": name}
        self.out(f"job file {name} from {branch}: {answer['answer']}" + (f": {'; '.join(bad)[:300]}" if bad else f" ({len(who.get('jobs', []))} jobs)"))
        if bad:
            self.event("refused", job, "job file refused: " + "; ".join(bad))
        for i, why in held.items():
            self.event("approval", job | {"id": i}, f"waits for approval on the Mac: {'; '.join(why)}")

    def caps(self, data: dict) -> planner.Capacities:
        have = vars(planner.Capacities())
        return planner.Capacities(**{**have, **{k: v for k, v in live_capacities(data.get("defaults") or {}, self.clock()).items() if k in have}})

    def short_of_memory(self, j: dict, jobs: list[dict]) -> str | None:
        """A job may name one of its own file, that has yet to run, in `mem_from`: then its memory is checked before it starts."""
        named = j.get("mem_from")
        src = named.get("job") if "submitted" in j and isinstance(named, dict) else None
        if not src or src not in (j.get("depends_on") or []) or not j.get("approved"):
            return None
        dep = next((x for x in jobs if x["id"] == src), None)
        try:
            return submit.mem_short(j, dep, planner.Capacities()) if dep and dep.get("status") == "done" else None
        except Exception as exc:  # noqa: BLE001  a job edited by hand must not stop the scheduler
            return f"its memory can't be checked against {src}: {exc!r}"

    def accept(self, name: str, data: Any, branch: str, ref: str) -> tuple[list[str], dict, list[str]]:
        """(reasons to refuse, {job: why it waits}, notes). Queues the jobs and carries out `do` only if there is nothing to refuse."""
        qdata = load_history(self.queue)
        caps = self.caps(qdata)
        bad, held = submit.check_file(data, lambda sha: submit.Commit(self.root, sha), caps)
        if bad:
            return bad, {}, []
        jobs, by_id = [dict(j) for j in data.get("jobs", [])], {j["id"]: j for j in qdata["jobs"]}
        if jobs and all((by_id.get(j["id"], {}).get("submitted") or {}).get("name") == name for j in jobs):
            return [], held, ["queued already, just before the queue program stopped"]
        why = self.closed() if jobs else None
        if why:
            return [why], {}, []
        bad, notes = [], []
        commit = submit.Commit(self.root, data.get("commit", ""))
        if jobs and not commit.on(ref):
            bad.append(f"commit {commit.sha[:10]} is not on branch {branch}")
        mine = {j["id"]: j for j in jobs}
        builds: dict[str, str] = {}
        for j in jobs:
            bad += [f"{j['id']}: {x}" for x in self.fits(j, by_id, mine, commit, builds)]
            src = (j.get("mem_from") or {}).get("job")
            if src in mine and src not in j.get("depends_on", []):
                bad.append(f"{j['id']}: mem_from: {src} is in this file, so it must also be in depends_on")
            elif src in mine:
                bad += [f"{j['id']}: {x}" for x in [submit.other_kind(j, mine[src])] if x]
            elif src and src not in mine:
                bad += [f"{j['id']}: {x}" for x in [submit.mem_short(j, by_id.get(src), caps)] if x]
        after = data.get("after")
        if after is not None and after not in by_id:
            bad.append(f"after: no job {after}")
        todo = [self.request(a, by_id, data["thread"], {j["exp_id"] for j in jobs}) for a in data.get("do", [])]
        bad += [x for x in todo if isinstance(x, str)]
        rows = {j["exp_id"]: self.row(j["exp_id"], commit) for j in jobs}
        bad += [f"experiment {e} has no row in experiments/INDEX.tsv" for e, r in rows.items() if r is None]
        if bad:
            return bad, {}, []
        ready = []
        for j in jobs:                             # beyond the hours its experiment was given, a job waits, whatever its kind
            too_much = budget.over(qdata | {"jobs": qdata["jobs"] + ready}, [], j)
            if too_much:
                held.setdefault(j["id"], []).append(too_much)
            ready.append(self.finish(j, name, branch, data, commit, held.get(j["id"])))
        for j in jobs:
            m = submit.mentions(j["command"], commit) if "command" in j and not j.get("uses") else ""
            if m:
                notes.append(f"{j['id']}: its script mentions {m}; it isn't declared, so any such call will fail")
            if j.get("target_bot") and j["target_bot"] not in budget.bots_now(self.root):
                notes.append(f"{j['id']}: {j['target_bot']} is not in organic/bots/current.json on the Mac")
            if planner.job_resource(j) in planner.MAC_FAMILY and float(j.get("wall_cap_h") or 0) > 2 and re.search(r"match_sets|ladder|run_sets\.sh play", str(j.get("command"))):
                notes.append(f"{j['id']}: a long match belongs on Kaggle CPU; the Mac is for engine builds and for training (AGENTS.md section 2)")
        for r in rows.values():
            self.register(r)
        if jobs:
            self.git("update-ref", f"refs/expq/keep/{name}", commit.sha)      # the commit stays here if the branch is deleted
            try:
                add_jobs(self.queue, ready, after)
            except ValueError as exc:
                return [str(exc)], {}, []
            if after is None:
                notes += self.by_bid(ready)
        for act in todo:
            try:
                notes.append(act())
            except Exception as exc:  # noqa: BLE001        the jobs are in the queue by now
                notes.append(f"not done: {exc}")
        return [], held, notes

    def by_bid(self, jobs: list[dict]) -> list[str]:
        """Puts new Kaggle GPU jobs before waiting ones whose bid is worth less an hour. `move` can still change it."""
        out = []
        try:
            worth = budget.bid_worth(self.root) if any(planner.job_resource(j) == "kaggle-gpu" for j in jobs) else {}
            for j in jobs:
                before = budget.place_before(load_queue(self.queue)["jobs"], j, worth)
                if before:
                    move_job(self.queue, j["id"], before=before)
                    out.append(f"{j['id']} goes before {before}: its bid is worth more an hour")
        except Exception as exc:  # noqa: BLE001        the jobs are queued; only their place is not settled
            out.append(f"not placed by its bid: {exc!r}")
        return out

    def fits(self, j: dict, by_id: dict, mine: dict, commit: submit.Commit, builds: dict) -> list[str]:
        """What only the Mac can check: the queue, its files and its hashes."""
        bad, jid, res = [], j["id"], j["results"]
        if jid in by_id:
            bad.append("the id is taken")
        for d in j.get("depends_on", []):
            st = "pending" if d in mine else by_id.get(d, {}).get("status")
            if st is None:
                bad.append(f"no job {d} to wait for")
            elif st in ("failed", "skipped", "disabled"):
                bad.append(f"it waits for {d}, which is {st}")
        seen, todo = set(), list(j.get("depends_on", []))
        while todo:
            d = todo.pop()
            if d not in seen and d in mine:
                seen.add(d)
                todo += mine[d].get("depends_on", [])
        if jid in seen:
            bad.append("it waits for itself")
        owner = {x.get("exp_id") for x in by_id.values() if x.get("results") == res or str(x.get("log_path", "")).startswith(res + "/")
                 or str((x.get("kaggle") or {}).get("out_dir", "") + "/").startswith(res + "/")}
        num = submit.EXP.fullmatch(j["exp_id"])[1]
        sole = re.match(rf"{num}(?!\d)", res.split("/")[-1]) and self.numbered(num, commit) == {j["exp_id"]}
        if owner - {j["exp_id"]} or ((self.root / res).exists() and not owner and not sole):
            bad.append(f"{res} belongs to other work" + (f" ({', '.join(sorted(map(str, owner - {j['exp_id']})))})" if owner else ""))
        elif at_commit.results_differ(self.root, commit.sha, res):
            bad.append(f"files in {res} differ between the commit and the Mac: {', '.join(at_commit.results_differ(self.root, commit.sha, res)[:3])}")
        for n in j.get("needs", []):
            if "from" in n and n["from"] in mine and n["path"] not in self.libs(mine[n["from"]]):
                bad.append(f"{n['from']} doesn't build {n['path']}")
        bad += at_commit.wrong_inputs(self.root, j | {"needs": [n for n in j.get("needs", []) if n.get("from") not in mine]}, queued=True)
        for lib in self.libs(j):
            other = builds.get(lib) or next((x["id"] for x in by_id.values() if x.get("status", "pending") in ("pending", "running") and lib in self.libs(x)), None)
            sweep.put_back_path(self.root, lib)          # the clean-up's bin counts as being on the Mac
            if (self.root / lib).exists() or other:
                bad.append(f"{lib} is " + (f"already built by {other}" if other else "on the Mac already; libraries are never replaced"))
            builds[lib] = jid
        for key, val in (("slug_prefix", (j.get("kaggle") or {}).get("slug_prefix")), ("slug", (j.get("upload") or {}).get("slug"))):
            part = "kaggle" if key == "slug_prefix" else "upload"
            for x in [*by_id.values(), *(m for m in mine.values() if m is not j)]:
                if not val:
                    break
                got = (x.get(part) or {}).get(key) if isinstance(x.get(part), dict) else None
                box = (x.get("env") or {}).get("DS_SLUG")
                if part == "kaggle" and got and (got == val or got.startswith(val + "-") or val.startswith(got + "-")) and (got == val or re.search(r"-\d+$", max(got, val, key=len))):
                    bad.append(f"the Kaggle name {val} clashes with {x['id']}")
                    break
                if part == "upload" and x.get("exp_id") != j["exp_id"] and val in (got, box):
                    bad.append(f"the Kaggle package {val} belongs to {x['id']}")
                    break
        look = j.get("look")
        if look:
            if looks.seen_before(self.root, j):
                bad.append(f"the look at {look['at']} was read already")
            twin = next((x["id"] for x in [*(m for m in mine.values() if m is not j), *by_id.values()]
                         if x.get("status", "pending") in ("pending", *ACTIVE_STATUSES) and looks.same_look(x, j)), None)
            if twin:
                bad.append(f"{twin} is the same look at {look['at']}")
            changed = looks.rule_changed(self.root, self.with_rule(j, commit.sha))
            if changed:
                bad.append(changed)
            for i in look.get("if_over_disable", []):
                x = mine.get(i) or by_id.get(i)
                if not x or x.get("exp_id") != j["exp_id"]:
                    bad.append(f"if_over_disable: {i} is not a job of this experiment")
        return bad

    @staticmethod
    def with_rule(j: dict, sha: str) -> dict:
        return j | {"commit": sha, "look": dict(j["look"], plan_in_git=not submit.inside(j["look"]["plan"], j["results"]))}

    def numbered(self, num: str, commit: submit.Commit) -> set[str]:
        """Every experiment registered under this number, here or in the commit."""
        path = "experiments/INDEX.tsv"
        text = commit.text(path) + "\n" + ((self.root / path).read_text() if (self.root / path).exists() else "")
        return {ln.split("\t", 1)[0] for ln in text.splitlines() if re.match(rf"\d{{4}}-\d\d-\d\d_{num}_", ln)}

    @staticmethod
    def libs(j: dict) -> list[str]:
        x = j.get("builds_lib") or []
        return [x] if isinstance(x, str) else list(x)

    def finish(self, j: dict, name: str, branch: str, data: dict, commit: submit.Commit, wait: list[str] | None) -> dict:
        """The job as it goes into QUEUE.json."""
        j = dict(j)
        asked = j.pop("approved", True)
        j["approved"] = bool(asked) and not wait
        if wait:
            j["needs_approval"] = wait
        if not asked:
            j["held_by_author"] = True
        named = (writeup.names_in(self.root) | writeup.names(commit.text(writeup.NAMES), commit.text(writeup.EXPLAIN))).get(writeup.number(j["exp_id"]))
        if named:          # for the tracker: the Mac's own files learn the name only when the thread's branch is merged
            j |= {"exp_name": named["name"], "exp_about": named["about"]}
        j |= {"owner": "submitted", "commit": commit.sha, "thread": data["thread"], "thread_title": data["title"],
              "submitted": {"name": name, "branch": branch, "utc": utc_now()}}
        j.setdefault("stage", j["id"])
        j.setdefault("log_path", f"{j['results']}/queue_{j['id']}.log")
        j.setdefault("exclusive", False)
        j.setdefault("acquire_lock", j["resource"] in ("mac-cpu", "mac-gpu"))
        if "command" in j:
            j["run"] = j["command"]
            j["command"] = ["python3", self.runner, j["id"]]
            if "env" in j:
                j["run_env"] = j.pop("env")      # only for the job's own script, inside the limits
            j["description"] = f"{j['description']} [{submit.show(j['run'])}]"
        elif "upload" in j:
            u = j["upload"]
            j["env"] = {"DS_SLUG": u["slug"], "DS_TITLE": f"mtg-rl box {u['slug'][11:]}", "D": j["results"], "TARBALL": str(self.root / u["box"])}
            j["command"] = ["bash", "organic/expq/upload_box.sh", u["libs"]]
        if j.get("look"):
            j = self.with_rule(j, commit.sha)
        return j

    def request(self, a: dict, by_id: dict, thread: str, exps: set[str]) -> Callable[[], str] | str:
        """One entry of `do`: what to call, or why not."""
        kind = next(k for k in submit.DO if k in a)
        jid = a[kind]
        if kind == "hash":
            sha = inputs.digest(self.root, jid)
            return (lambda: f"{jid} has sha256 {sha}") if sha else f"do: {jid} is not on the Mac"
        j = by_id.get(jid)
        if j is None:
            return f"do: no job {jid}"
        if j.get("thread") != thread and j.get("exp_id") not in exps:
            return f"do: {jid} belongs to {'thread ' + j['thread'] if j.get('thread') else 'an experiment without a thread noted'}, not to this one"
        if kind == "disable":
            if j.get("status", "pending") != "pending":
                return f"do: {jid} is {j.get('status')}; only waiting jobs can be called off"

            def off():
                done = disable_job(self.queue, jid, a["reason"])
                if j.get("thread") != thread:
                    self.event("called off", j, f"called off by thread {thread}: {a['reason']}")
                return f"{done} {jid}"
            return off
        if kind == "release":
            if not j.get("held_by_author") or j.get("held_by_hand") or j.get("held_for_bot") or j.get("approve_when") or j.get("approval_void"):
                return f"do: {jid} can only be approved on the Mac"
            return lambda: mutate_queue(self.queue, lambda d: budget.release(d, archived_jobs(self.queue), jid))
        if kind == "move":
            anchor = a.get("after") or a.get("before")
            if j.get("status", "pending") != "pending" or anchor not in by_id:
                return f"do: can't move {jid}"
            return lambda: (move_job(self.queue, jid, a.get("after"), a.get("before")), f"moved {jid}")[1]
        if j.get("status") != "failed" or j.get("needs_approval") or j.get("look") or j.get("uses") or "submitted" not in j or j.get("resource") == "kaggle-gpu":
            return f"do: {jid} can't be retried this way: only a failed submitted job that spends nothing and reads no match"

        def fits(d, back):          # what comes back with it may take the experiment over its hours
            return next((why for x in d["jobs"] if x["id"] in back and x.get("approved") and (why := budget.over(d, archived_jobs(self.queue), x))), None)
        return lambda: f"back to pending: {', '.join(retry_job(self.queue, jid, fits))}"

    # ---- the register --------------------------------------------------------------------------------------------------
    def row(self, exp_id: str, commit: submit.Commit) -> list[str] | None:
        """The experiment's row: [] if the Mac has it, else the commit's."""
        path = "experiments/INDEX.tsv"

        def find(text):
            return next((r for r in csv.reader(io.StringIO(text), delimiter="\t") if r and r[0] == exp_id), None)
        here = self.root / path
        return [] if here.exists() and find(here.read_text()) else find(commit.text(path))

    def register(self, row: list[str]) -> None:
        if not row:
            return
        path = self.root / "experiments/INDEX.tsv"
        with file_lock(self.root / "experiments/.audit.lock"):
            text = path.read_text()
            if not any(ln.startswith(row[0] + "\t") for ln in text.splitlines()):
                atomic_write(path, text.rstrip("\n") + "\n" + "\t".join(row) + "\n")

    # ---- tidying -------------------------------------------------------------------------------------------------------
    def sweep(self) -> None:
        """Remove checkouts whose job isn't running (the Mac went down in the middle), and commits no job needs any more."""
        jobs = load_queue(self.queue)["jobs"]
        running = {j["id"] for j in jobs if j.get("status") in ACTIVE_STATUSES}
        top = self.root / at_commit.SRC
        for ck in top.iterdir() if top.is_dir() else []:
            if ck.is_dir() and not ck.is_symlink() and not ck.name.startswith(".") and ck.name not in running and not self.runs(ck.name):
                self.out(f"old checkout {ck.name}: " + ("removed" if at_commit.remove(self.root, ck) else "couldn't be removed"))
        # Leftovers in the system's temporary folder stay: the clean-up has no permission outside the project folder (25 Dec 2026).
        self.empty_go_cache()
        live = {(j.get("submitted") or {}).get("name") for j in jobs if j.get("status", "pending") not in ("done", "disabled")}
        for ref in self.git("for-each-ref", "--format=%(refname)", "refs/expq/keep/").split():
            if ref.removeprefix("refs/expq/keep/") not in live:
                self.git("update-ref", "-d", ref)

    def empty_go_cache(self) -> None:
        """The jobs' Go build cache: rebuilt when needed, and it only ever grows. It goes when it is over its limit and nothing builds. It is
        moved aside with the queue's lock held, when no job can start; the next build begins a new one."""
        def wait() -> bool:
            return bool(sweep.in_the_way(self.root, self.queue)) or go_runs()
        cache = self.root / GO_CACHE
        if wait():
            return
        if cache.is_dir() and not cache.is_symlink() and folder_bytes(cache) > MAX_GO_CACHE:
            with file_lock(self.queue.with_name(self.queue.name + ".lock")):
                # asked again with the lock held: getting it may have taken a while
                if wait() or any(may_build(j) for j in load_queue(self.queue)["jobs"] if j.get("status") in ACTIVE_STATUSES):
                    return
                cache.rename(cache.with_name(f"{cache.name}.old-{int(time.time())}"))
            self.out("the jobs' Go build cache is over its limit: emptied")
        looked = time.monotonic()
        for old in cache.parent.glob(cache.name + ".old-*"):          # also what an earlier time left
            if old.is_symlink() or not old.is_dir():
                continue
            for part in list(old.iterdir()):
                if time.monotonic() - looked > CLEAR_S:
                    if sweep.in_the_way(self.root, self.queue):       # a timing job or a game started: the rest goes in an hour
                        return
                    looked = time.monotonic()
                try:
                    shutil.rmtree(part) if part.is_dir() and not part.is_symlink() else part.unlink()
                except OSError:                                       # tried again in an hour
                    continue
            shutil.rmtree(old, ignore_errors=True)

    def runs(self, jid: str) -> bool:
        """Asked again right before a checkout goes: clearing the others takes a while, and a job may have started since."""
        return any(j["id"] == jid and j.get("status") in ACTIVE_STATUSES for j in load_queue(self.queue)["jobs"])

    # ---- write-ups -----------------------------------------------------------------------------------------------------
    def owed(self) -> None:
        """Hourly: tell of each write-up, name or doc that has become owed since last time, once, and publish the drafts."""
        if not (self.root / "experiments/INDEX.tsv").is_file():
            return
        now = writeup.problems(self.root)
        # "results are in" was told when the last job ended; it isn't told again here
        new = sorted(x for x in set(now) - set(_load(self.root / OWED, [])) if not x.endswith(writeup.DUE))
        if new:
            self.event("finished", {}, f"owed ({len(now)} in all): " + "; ".join(new[:8]) + (f"; {len(new) - 8} more" if len(new) > 8 else ""))
        atomic_write(self.root / OWED, json.dumps(now, indent=1))
        rows = {r["exp_id"]: r for r in writeup.rows(self.root)}
        drafts = {p.stem: scrub(p.read_text()) for p in sorted((self.root / writeup.DRAFTS).glob("*.md"))
                  if p.stem in rows and writeup.owed(rows[p.stem], self.root)}
        digest = json.dumps(drafts, sort_keys=True)
        if digest != self._drafts:
            def change(d):
                d.clear()
                d.update(drafts, version=1)
            Share("mac", root=self.root, remote=self.share.remote, branch=self.share.branch, clock=self.clock, file=NOTES).update(change)
            self._drafts = digest

    def read_speeds(self) -> None:
        """Hourly: how fast each machine trained and how many games a run had, for `tools/bid refresh` in a cloud clone."""
        self.speeds = budget.bids_module(self.root).from_logs(self.root) if (self.root / "tools/bids.py").is_file() else {}

    # ---- the board -----------------------------------------------------------------------------------------------------
    def board(self) -> dict:
        data = load_queue(self.queue)
        jobs, by_id = data["jobs"], {j["id"]: j for j in data["jobs"]}
        why = {n.split(":", 1)[0]: n.split(":", 1)[1].strip() for n in self.notes if ":" in n}

        def base(j):
            return {k: v for k, v in {"id": j["id"], "exp_id": j.get("exp_id"), "resource": planner.job_resource(j), "thread": j.get("thread"),
                                      "title": j.get("thread_title"), "added": j.get("added_utc") or (j.get("submitted") or {}).get("utc"),
                                      "started": j.get("started_utc")}.items() if v}
        out: dict[str, Any] = {"running": [], "waiting": [], "held": [], "finished": [], "off": []}
        live = {j.get("exp_id") for j in jobs if j.get("status", "pending") in ("pending", *ACTIVE_STATUSES)}
        colab = _load(self.root / COLAB_STATUS, {})
        for j in jobs:
            st = j.get("status", "pending")
            if st in ACTIVE_STATUSES:
                parts = [e.get("state") for e in (j.get("shards_state") or {}).values()]
                n = int((j.get("kaggle") or {}).get("shards", 1)) if j.get("kaggle") else 0
                out["running"].append(base(j) | {"cap_h": j.get("wall_cap_h")} |
                                      ({"parts": f"{parts.count('collected')} of {n} in, {parts.count('running')} running"} if n else {}) |
                                      ({"colab": colab_lane(colab, j)} if "colab" in (j.get("uses") or []) else {}))
            elif st == "pending" and not j.get("approved"):
                reason = "; ".join(j.get("needs_approval") or []) or ("held by its author" if j.get("held_by_author") else "not approved")
                when = f"; approved for when {json.dumps(j['approve_when'])}" if j.get("approve_when") else ""
                out["held"].append(base(j) | {"why": reason + when})
            elif st == "pending":
                left = [d for d in j.get("depends_on", []) if by_id.get(d, {}).get("status") != "done"]
                out["waiting"].append(base(j) | {"why": f"after {', '.join(left)}" if left else why.get(j["id"], "ready")})
            elif st in ("skipped", "disabled") and ("submitted" in j or j.get("exp_id") in live):
                out["off"].append(base(j) | {"status": st, "why": str(j.get("skip_reason") or "no reason noted")[:200]})
            elif j.get("finished_utc") and st in TERMINAL_STATUSES:
                how = "ended the match" if j.get("look") and st == "done" and not (j.get("gate_result") or {}).get("passed", True) else st
                out["finished"].append(base(j) | {"status": how, "utc": j["finished_utc"]} | ({"why": why_failed(j, self.root)} if st == "failed" else {}))
        out["finished"] = sorted(out["finished"], key=lambda x: x["utc"])[-KEEP["finished"]:]
        out["off"] = out["off"][-KEEP["off"]:]
        ledger = sorted(_load(self.root / LEDGER, {}).values(), key=lambda a: a["ts"])[-KEEP["answers"]:]
        closed = self.closed() if self.cfg.get("submit", True) else "switched off"
        return out | {"takes_jobs": not closed, "closed": closed or "", "hold": self.hold,
                      "answers": [{k: v for k, v in a.items() if k not in ("blobs", "ts")} | {"blob": a["blobs"][-1]} for a in ledger],
                      "verdicts": looks.verdicts(self.root)[-KEEP["verdicts"]:], "events": _load(self.root / EVENTS, []),
                      "inputs": {k: {"sha256": v["sha256"], "mb": round(v["bytes"] / 1e6, 1)} for k, v in inputs.load(self.root).items()},
                      "budgets": budget.lines(data, archived_jobs(self.queue)) if data.get("experiments") else [], "speeds": self.speeds,
                      "built": at_commit.built(self.root), "usage": self.usage.table(), "left": self.left,
                      "code": {k: v[:10] if k in ("at", "new", "to") else v for k, v in self.code.items()}}

    def publish(self) -> None:
        b = json.loads(scrub(json.dumps(self.board())))
        steady = [r | {"colab": r["colab"].get("machine")} if "colab" in r else r for r in b["running"]]
        # progress, units and what changes with the clock go with the 10-minute publish
        digest = json.dumps({k: v for k, v in b.items() if k not in ("usage", "left", "code")} | {"running": steady}, sort_keys=True)
        now = self.clock()
        if now - self._pub < (PUBLISH_S if digest == self._digest else GAP_S):
            return

        def change(d):
            d.clear()
            d.update(b, version=1, ts=now, utc=utc_now())
        self.share.update(change)
        self._digest, self._pub = digest, now
        if now - self._copied >= COPY_S:           # so the plan survives the loss of the Mac
            d = load_queue(self.queue)
            keep = json.loads(scrub(json.dumps({"version": 1, "defaults": d.get("defaults", {}), "jobs": [
                {k: v for k, v in j.items() if k not in RUNTIME_FIELDS or k == "status"} for j in d["jobs"] if j.get("status", "pending") not in ("done", "disabled")]})))
            Share("mac", root=self.root, remote=self.share.remote, branch=self.share.branch, clock=self.clock, file=COPY).update(lambda x: x.update(keep))
            self._copied = now
