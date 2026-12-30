"""Hourly cloud check: keeps Kaggle going while the Mac is asleep, offline or shut down.

    python3 -m expq.kcloud [--dry-run] [--out DIR]          (from organic/; organic/cloud/kaggle/cloud_check.sh sets it up)

One short pass, then exit. It reads the shared record (kshare.py). If the Mac's scheduler wrote to it within
MAC_FRESH_S, the Mac is in charge and the check only tidies up after itself. Otherwise it reports finished shards
(downloading them only if Kaggle lets it) and hands out free sessions with the scheduler's own planner and push code, so queue order, approvals and dependencies hold.
It never starts a shard whose slug already exists on Kaggle, and never runs gates or unlocks dependants: those wait for
the Mac, which downloads every shard for itself.

The last line is `RESULT: quiet` (nothing to tell), `RESULT: news` or `RESULT: problem` (exit code 0, 0, 1).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from . import planner, watch
from .interfaces import Allocation, Capacities, JobView, QueueState
from .kaggle import BUSY_RE, KaggleAdapter, parse_kernel_status
from .kshare import BOARD, KAGGLE_RES, RETAKE_S, Share, ShareError, code_digest, killed_in
from .store import ROOT, RUNTIME_FIELDS, is_foreign, utc_now

MAC_FRESH_S = 25 * 60.0       # the Mac writes at least every 10 min
FINISHED = ("complete", "error")
HELD = ("running", "unknown", "offline")     # no clear answer counts as holding a session


class CloudAdapter(KaggleAdapter):
    """Kaggle refuses its list and download calls from the cloud for long stretches (429, 22 Dec 2026) while status and
    push work, so this side needs neither: `_exists` asks for a kernel that surely exists instead of the list."""
    RETRY_S = (12.0, 25.0)
    known = ""

    def _run(self, args: list, env: dict, timeout: float) -> tuple[int, str]:
        rc, out = super()._run(args, env, timeout)
        for wait in self.RETRY_S if args[0] == "status" else ():       # never repeats a push
            if not rc or not BUSY_RE.search(out):
                break
            time.sleep(wait)
            rc, out = super()._run(args, env, timeout)
        return rc, out

    def _exists(self, slug: str, env: dict) -> tuple[Optional[bool], str]:
        """The status of our own kernels is always readable with a working login. So: a known one answers, and this one
        is denied before and after that. Anything else: can't tell."""
        if not self.known or self.known == slug:
            return None, "no known kernel to compare with"
        for name, want in ((self.known, ("running", "complete", "error")), (slug, ("denied", "missing"))):
            got = parse_kernel_status(*self._run(["status", name], env, self.status_timeout_s))
            if got not in want:
                return None, f"{name} answered {got}"
        return False, ""


class Check:
    def __init__(self, share: Share, adapter: KaggleAdapter, out_dir: Path, clock: Callable[[], float] = time.time,
                 pause_s: float = 4.0, dry_run: bool = False, say: Callable[[str], None] = print, board: Share | None = None):
        self.board = board
        self.share, self.ad, self.out_dir, self.clock = share, adapter, Path(out_dir), clock
        self.pause_s, self.dry, self.say = pause_s, dry_run, say
        self.news = self.problems = 0
        self._status: dict[str, str] = {}

    def tell(self, text: str) -> None:
        self.news += 1
        self.say(f"NEWS: {text}")

    def problem(self, text: str) -> None:
        self.problems += 1
        self.say(f"PROBLEM: {text}")

    def status(self, slug: str) -> str:
        if slug not in self._status:
            if self._status:
                time.sleep(self.pause_s)      # Kaggle limits the rate of calls
            rc, out = self.ad._run(["status", slug], dict(os.environ), self.ad.status_timeout_s)
            st = parse_kernel_status(rc, out)
            if st == "denied":               # never proof by itself that a name is new
                st = "missing" if self.ad._exists(slug, dict(os.environ))[0] is False else "unknown"
            self._status[slug] = st
        return self._status[slug]

    # ---- steps ----------------------------------------------------------------------------------------------------
    def tidy(self, data: dict[str, Any]) -> None:
        """Settle cloud pushes whose outcome was never recorded (this container died, or Kaggle's reply was lost)."""
        for slug, c in list(data["claims"].items()):
            if c["by"] != "cloud" or c["state"] == "pushed" or self.clock() - c["ts"] < RETAKE_S:
                continue
            st = self.status(slug)
            if st == "running" or st in FINISHED:
                new: Any = "pushed"
            elif st == "missing":
                new = None
            else:
                continue
            self.say(f"tidy: {slug} {'is on Kaggle' if new else 'never started; free to start again'}")
            if not self.dry:
                self.share.settle(slug, new, who=c["who"])
            if new:
                c["state"] = new
            else:
                del data["claims"][slug]

    def view(self, data: dict[str, Any]) -> tuple[list[dict], dict[str, dict[int, str]]]:
        """The Mac's jobs with what happened since: a shard counts as handed out if the Mac recorded it as pushed, if
        anyone holds its claim, or if its slug exists on Kaggle. Returns the jobs and each job's {shard: status}."""
        done = (data.get("cloud") or {}).get("finished") or {}
        jobs, state = [], {}
        for j in data["mac"]["jobs"]:
            j = dict(j)
            jobs.append(j)
            if killed_in(data, j):        # planned as killed, so that it takes no free session from other jobs
                j.update(kill_requested=j.get("kill_requested") or "recorded", approved=False)
            if j.get("resource") not in KAGGLE_RES or not j.get("kaggle") or is_foreign(j):
                continue
            old = j.get("shards_state") or {}
            shards: dict[int, str] = {}
            for i in range(int(j["kaggle"].get("shards", 1))):
                slug, e = self.ad._slug(j, i), old.get(str(i)) or {}
                if e.get("state") in ("collected", "error"):
                    shards[i] = "settled"
                elif slug in done:
                    shards[i] = done[slug]["state"]
                elif e.get("state") or slug in data["claims"]:
                    st, c = self.status(slug), data["claims"].get(slug)
                    pushed = e.get("state") in ("running", "complete") or (c or {}).get("state") in ("pushed", "maybe")
                    if st == "missing" and not pushed and not c:
                        continue                                   # handed out on the Mac but never pushed
                    # a finished kernel that nobody pushed is an older run of the same slug: the Mac's to replay
                    shards[i] = "reserved" if st == "missing" or (st in FINISHED and not pushed) else st
            state[j["id"]] = shards
        return jobs, state

    def collect(self, data: dict[str, Any], jobs: list[dict], state: dict[str, dict[int, str]]) -> None:
        done = (data.get("cloud") or {}).get("finished") or {}
        reported = (data.get("cloud") or {}).get("reported") or []
        new: dict[str, dict] = {}
        refused = False
        for j in jobs:
            shards = state.get(j["id"], {})
            for i, st in shards.items():
                slug = self.ad._slug(j, i) if st in FINISHED else ""
                if not slug or done.get(slug, {}).get("files"):
                    continue
                if self.dry:
                    self.say(f"would download {slug} ({st})")
                    continue
                if refused:                  # one refused download a check is enough
                    rc, out = 1, "rate limited"
                else:
                    time.sleep(self.pause_s)
                    rc, out = self.ad._run(["output", str(self.out_dir / slug), slug], self.ad._env(j),
                                           self.ad.output_timeout_s)
                    refused = bool(rc and BUSY_RE.search(out))
                note = "error" if st == "error" else "complete"
                if rc:
                    (self.say if BUSY_RE.search(out) else self.problem)(
                        f"{slug}: download failed, trying again next time: {out.strip()[-200:]}")
                    note = "ended early, reason not known yet" if st == "error" else note
                elif st == "error":
                    try:
                        cs = json.loads((self.out_dir / slug / "command_status.json").read_text())
                        note = "time limit" if cs.get("stopped_at_deadline") else note
                    except (OSError, ValueError):
                        pass
                new[slug] = {"state": st, "note": note, "utc": utc_now(), "files": not rc}
                if slug in done and note == done[slug].get("note"):
                    continue                                       # told before; only the files were missing
                (self.problem if note == "error" else self.tell)(
                    f"{j['id']} part {i + 1} of {int(j['kaggle'].get('shards', 1))} finished ({note}); files "
                    + ("not downloaded yet" if rc else f"in {self.out_dir / slug}"))
        full = []
        for j in jobs:
            shards = state.get(j["id"], {})
            n = int((j.get("kaggle") or {}).get("shards", 1))
            if j["id"] in state and j["id"] not in reported and len(shards) == n and all(
                    s == "settled" or (s in FINISHED and self.ad._slug(j, i) in {**done, **new})
                    for i, s in shards.items()):
                full.append(j["id"])
                self.tell(f"JOB FINISHED {j['id']} ({j.get('exp_id', '')}): all {n} parts are in")
        if (new or full) and not self.dry:
            def change(d: dict[str, Any]) -> None:
                c = d.setdefault("cloud", {})
                c.setdefault("finished", {}).update(new)
                c["reported"] = sorted(set(c.get("reported") or []) | set(full))
                c["utc"] = utc_now()
            self.share.update(change)

    def start(self, data: dict[str, Any], jobs: list[dict], state: dict[str, dict[int, str]]) -> None:
        if data["mac"].get("code") != code_digest(self.ad.root):
            self.problem("the Mac's Kaggle scripts differ from this copy of the repo, so nothing was started")
            return
        caps = Capacities(**data["mac"].get("capacities", {}))
        by_id = {j["id"]: j for j in jobs}
        full: set[str] = set()
        for _ in range(10):                  # plan again only when a part turned out not to be free
            again = False
            plan = self.plan(caps, jobs, state)
            for s in plan.starts:
                j, n = by_id[s.job_id], int(by_id[s.job_id]["kaggle"].get("shards", 1))
                for i in s.shards:
                    if j["resource"] in full:
                        break
                    slug = self.ad._slug(j, i)
                    if self.dry:
                        self.say(f"would start {slug}")
                        continue
                    time.sleep(self.pause_s)
                    tag, out = self.ad._task_push(j, i, slug, self.ad._env(j))
                    if tag == "pushed":
                        state[j["id"]][i] = "running"
                        self.tell(f"started {j['id']} part {i + 1} of {n} ({slug})")
                    elif tag == "live":
                        state[j["id"]][i] = "running"
                    elif tag == "cap" or "429" in out:
                        self.say(f"{slug}: not now, waiting for the next check: {out.strip()[-160:]}")
                        full.add(j["resource"])
                    elif tag == "killed":
                        state[j["id"]][i] = "reserved"
                        again = True
                        self.say(f"{slug}: {j['id']} was killed or has left the queue; not started")
                    elif tag in ("theirs", "exists"):
                        state[j["id"]][i] = "reserved"
                        again = True
                        self.say(f"{slug}: {'taken by the Mac' if tag == 'theirs' else 'already on Kaggle'}; left alone")
                    else:
                        state[j["id"]][i] = "unknown"
                        self.problem(f"{slug} did not start ({tag}): {out.strip()[-200:]}")
            if not again or self.dry:
                break
        for note in plan.notes:
            self.say(f"note: {note}")

    def plan(self, caps: Capacities, jobs: list[dict], state: dict[str, dict[int, str]]) -> Any:
        views, running, foreign = [], [], []
        for k, j in enumerate(jobs):
            shards = state.get(j["id"]) or {}
            if j["id"] in state:
                j["shards_state"] = {str(i): {"state": "running" if s in HELD else "collected"}
                                     for i, s in shards.items()}
            if shards:
                j.update(status="running", attempt_id=j.get("attempt_id") or "cloud")
            stop = bool(j.get("kill_requested"))
            views.append(JobView(id=j["id"], order=k, spec={x: v for x, v in j.items() if x not in RUNTIME_FIELDS},
                                 runtime={x: v for x, v in j.items() if x in RUNTIME_FIELDS and not (
                                     stop and x == "attempt_id")}))      # being stopped: no more parts
            if j.get("status") != "running" or j.get("resource") not in KAGGLE_RES:
                continue
            if is_foreign(j):
                foreign.append(Allocation(job_id=j["id"], resource=j["resource"], foreign=True))
            else:
                running.append(Allocation(job_id=j["id"], resource=j["resource"],
                                          slots=sum(s in HELD for s in shards.values())))
        return planner.plan(QueueState(jobs=tuple(views), capacities=caps, running=tuple(running),
                                       foreign=tuple(foreign)), self.clock())

    def run(self) -> int:
        try:
            data = self.share.read()
            mac = data.get("mac")
            if not mac:
                self.say("the Mac has not written to the shared record yet; nothing to do")
            else:
                self.ad.known = mac.get("known") or ""
                self.tidy(data)
                age = self.clock() - float(mac["ts"])
                if not mac.get("enabled"):
                    self.say("sharing is switched off on the Mac; nothing to do")
                elif age < MAC_FRESH_S:
                    self.say(f"the Mac is running the queue (last sign {age / 60:.0f} min ago); nothing to do")
                else:
                    self.say(f"the Mac was last seen {age / 60:.0f} min ago; the cloud check takes over")
                    jobs, state = self.view(data)
                    if self._status and all(s in ("unknown", "offline") for s in self._status.values()):
                        self.problem("Kaggle gave no usable answer about any part")
                    self.collect(data, jobs, state)
                    self.start(data, jobs, state)
        except ShareError as exc:
            self.problem(f"{exc}; nothing more was started")
        if self.board is not None:
            try:
                for line in watch.check(self.board, self.share, self.clock(), self.dry):
                    self.news += 1
                    self.say(line)
            except ShareError as exc:
                self.problem(f"the queue's board could not be read: {exc}")
        self.say("RESULT: " + ("problem" if self.problems else "news" if self.news else "quiet"))
        return 1 if self.problems else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="say what it would do; start, download and record nothing")
    ap.add_argument("--out", default="shared/kaggle-cloud", help="where finished parts are saved")
    ap.add_argument("--remote", default="origin")
    a = ap.parse_args(argv)
    share = Share("cloud", root=ROOT, remote=a.remote, who=f"cloud-{uuid.uuid4().hex[:12]}")
    return Check(share, CloudAdapter(root=ROOT, share=share), Path(a.out), dry_run=a.dry_run,
                 board=Share("cloud", root=ROOT, remote=a.remote, file=BOARD)).run()


if __name__ == "__main__":
    sys.exit(main())
