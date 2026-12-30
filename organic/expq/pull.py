"""Brings the Mac's own copy of the code up to the private repo's top/main (AUTOPILOT.md, "The Mac's copy").

Switch: `"pull": true` in QUEUE.json `defaults.autopilot`. Only ever a fast-forward, only while no job runs on the Mac and none is
starting, and never over anything local: git itself refuses when a changed, untracked or ignored file is in the way. Two kinds of
file the queue changes itself. experiments/INDEX.tsv is merged field by field; two different values for one field stop the pull.
In a report it writes only the sections of GENERATED: if nothing else in it differs, the finished report from top/main takes its
place and the Mac's version is kept in KEPT.
Not taken in: a version that changes the queue's own program (OWN). It decides what jobs may do, so a person on the Mac brings it in
and restarts the scheduler; until then the copy goes no further than the last version before it. By hand, with the same checks:

    cd organic && python3 -m expq.pull --with-queue-program        then: bash organic/expq/restart_runner.sh restart
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from . import sweep
from .planner import KAGGLE, MODAL, job_resource
from .store import ACTIVE_STATUSES, atomic_write, file_lock, load_history, load_queue

REF = "refs/expq/top-main"
OWN = ("organic/expq", "organic/exp_queue.py", "organic/heavy_guard.py", "organic/cloud", "experiments/run_logged.sh", "experiments/audit.py", "tools/docs_check.py")
INDEX = "experiments/INDEX.tsv"
MAIN = ("main", "top/main")
SAVED = "organic/runs/queue-v2/pull.json"          # the queue's own changes while git moves; there only if that was cut off
LOGGED = re.compile(r"- \d{4}-\d\d-\d\d \d\d:\d\d UTC: ")     # a run log line: added at the report's end, whatever section stands there
KEPT = "organic/runs/queue-v2/reports"
GENERATED = re.compile(r"^## (Auto run log|Automated queue evidence)\s*$")
QUEUES_OWN = {"planned", "queued", "running", "needs-writeup"}     # what the queue writes as an experiment's status


class Stopped(Exception):
    """Why the copy stays as it is."""


def git(root: Path, *args: str, ok: bool = True) -> str:
    r = subprocess.run(["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "core.hooksPath=/dev/null", *args], cwd=root, capture_output=True, text=True,
                       errors="replace", timeout=120, env=dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C"))
    if r.returncode and ok:
        raise Stopped(f"git {args[0]}: {' '.join((r.stderr or r.stdout).split()[-40:])}")     # whole words: a name cut in two isn't scrubbed
    return r.stdout


def look(root: Path, remote: str, last: dict, branch: str = "top/main") -> dict:
    """Fetch, and say how far the copy may go: {"at", "new", "to", "behind", "why"}. Slow: for the worker thread. last: what it said before."""
    git(root, "fetch", "-q", "--no-tags", "--no-write-fetch-head", remote, f"+refs/heads/{branch}:{REF}")
    at, new = git(root, "rev-parse", "HEAD").strip(), git(root, "rev-parse", REF).strip()
    if (at, new) == (last.get("at"), last.get("new")):
        return last
    out = {"at": at, "new": new, "to": "", "behind": int(git(root, "rev-list", "--count", f"HEAD..{REF}")), "why": ""}
    if not out["behind"]:
        return out
    if elsewhere(root):
        return out | {"why": elsewhere(root)}
    own = int(git(root, "rev-list", "--count", f"{REF}..HEAD"))
    if own:
        return out | {"why": f"the Mac's folder has {own} commits that top/main lacks; push them first"}
    for sha in git(root, "rev-list", "--first-parent", "--max-count=300", f"HEAD..{REF}").split():       # newest first
        if git(root, "merge-base", "HEAD", sha).strip() == at and not git(root, "diff", "--name-only", "HEAD", sha, "--", *OWN).strip():
            out["to"] = sha
            break
    if out["to"] != new:
        out["why"] = "top/main holds a new version of the queue's own program: someone on the Mac has to bring it in and restart the scheduler"
    return out


def elsewhere(root: Path) -> str:
    here = git(root, "symbolic-ref", "--short", "-q", "HEAD", ok=False).strip()
    return "" if here in MAIN else f"the Mac's folder is on {here or 'no branch'}, not on main"


def in_the_way(root: Path, queue: Path) -> str | None:
    """Why the files may not change now, or None. Asked with the queue's lock held, so no job can start meanwhile."""
    for j in load_queue(queue)["jobs"]:
        kaggle = job_resource(j) in KAGGLE
        if j.get("status") in ACTIVE_STATUSES and (not kaggle or any(e.get("state") == "pushing" for e in (j.get("shards_state") or {}).values())
                                                   or not j.get("shards_state")):
            return f"{j['id']} is " + ("being sent to Kaggle" if kaggle else "running")
        if j.get("status", "pending") == "pending" and "submitted" not in j and (j.get("approved") or j.get("approve_when")) \
                and (j.get("uses") or j.get("needs_approval") or j.get("approved_cost_usd") or job_resource(j) == "kaggle-gpu" or job_resource(j) in MODAL):
            return f"{j['id']} costs something, was approved with today's files and hasn't started"
    return sweep.in_the_way(root, queue)


def _rows(text: str) -> tuple[list[str], dict[str, str]]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    out = {ln.split("\t", 1)[0]: ln for ln in lines}
    if len(out) != len(lines):
        raise Stopped(f"{INDEX} has an experiment twice")
    return list(out), out


def _cells(line: str | None) -> list[str] | None:
    try:
        return None if line is None else next(csv.reader([line], delimiter="\t"))
    except csv.Error as exc:
        raise Stopped(f"{INDEX} has a line that can't be read: {exc}") from None


def merge_index(base: str, mine: str, new: str, first: Callable[[str], str | None] = lambda e: None) -> str:
    """The register with both sides' changes. first(exp_id): the row as the queue first added it, for one that `base` lacks."""
    (_, b), (mine_ids, m), (ids, n) = _rows(base), _rows(mine), _rows(new)
    if not mine_ids or not ids or "status" not in _cells(n[ids[0]]):
        raise Stopped(f"{INDEX} is empty or has no status column")
    if mine_ids[:1] != ids[:1] or _cells(m[ids[0]]) != _cells(n[ids[0]]):
        raise Stopped(f"{INDEX} has other columns on the Mac than on top/main")
    status = _cells(n[ids[0]]).index("status")
    out = []
    for e in [*ids, *(i for i in mine_ids if i not in n)]:
        was, here, there = b.get(e), m.get(e), n.get(e)
        if was is None and there is None:        # the queue added it from a thread's branch that isn't merged yet
            out.append(here)
            continue
        if was is None and here is not None:
            was = first(e)
        w, h, t = _cells(was), _cells(here), _cells(there)
        if h == t or h == w:                 # the same, or changed only there
            keep = there
        elif t == w:                         # changed only here
            keep = here
        elif h is None or t is None or w is None or not len(h) == len(t) == len(w):
            raise Stopped(f"the Mac and top/main both changed {e} in {INDEX}")
        else:
            row, raw_h, raw_t = [], here.split("\t"), there.split("\t")        # compared as read, kept as written: quotes and all
            if not len(raw_h) == len(raw_t) == len(h):
                raise Stopped(f"the Mac and top/main both changed {e} in {INDEX}")
            for i, (x, y, z) in enumerate(zip(w, h, t)):
                if y == z or y == x:
                    row.append(raw_t[i])
                elif z == x:
                    row.append(raw_h[i])
                elif i == status and y in QUEUES_OWN:         # the queue's own mark; the thread's word on it is the newer
                    row.append(raw_t[i])
                else:
                    raise Stopped(f"the Mac and top/main both changed the {_cells(n[ids[0]])[i]} of {e} in {INDEX}")
            keep = "\t".join(row)
        if keep is not None:
            out.append(keep)
    return "\n".join(out) + "\n"


def by_hand(text: str) -> list[str]:
    """A report without the sections the queue writes, and without empty lines."""
    out, skip = [], False
    for ln in text.splitlines():
        if re.match(r"#{1,2} ", ln):
            skip = bool(GENERATED.match(ln))
        if ln.strip() and not skip and not LOGGED.match(ln):
            out.append(ln.rstrip())
    return out


def reports(root: Path, to: str) -> dict[str, str]:
    """{report: the Mac's text} for those the update changes too and in which the Mac changed only what the queue writes."""
    def changed(*args: str) -> set[str]:
        return {x for x in git(root, "diff", "--name-only", "--no-renames", "-z", *args, "--", "experiments").split("\0") if x}
    out = {}
    for name in sorted(changed("HEAD") & changed("HEAD", to)):
        path = root / name
        if re.fullmatch(r"experiments/[^/]+\.md", name) and path.is_file() and not path.is_symlink():
            text = path.read_text()
            if by_hand(text) == by_hand(git(root, "show", f"HEAD:{name}")):
                out[name] = text
    return out


def put_back(root: Path) -> str | None:
    """At every tick; next to nothing when the last pull ended well. What a person should know, if anything."""
    if not (root / SAVED).exists():
        return None
    with file_lock(root / "experiments/.audit.lock"):
        return recover(root)


def recover(root: Path) -> str | None:
    """After a pull, or one that was cut off: the queue's own changes go back into git's versions of the files."""
    saved = root / SAVED
    if not saved.exists():
        return None
    d = json.loads(saved.read_text())
    at, index, say = git(root, "rev-parse", "HEAD").strip(), root / INDEX, None
    theirs = {k: git(root, "show", f"{d[k]}:{INDEX}", ok=False) for k in ("from", "to")}
    now = index.read_text() if index.exists() else ""
    if at == d["from"] and now == theirs["from"]:
        for name, text in d.get("reports", {}).items():
            if (root / name).exists() and (root / name).read_text() == git(root, "show", f"HEAD:{name}"):
                atomic_write(root / name, text)
        atomic_write(index, d["mine"])        # last: it is what tells a second go that all is back
    elif at == d["to"] and now == theirs["to"]:
        atomic_write(index, d["merged"])
    elif at == d["from"] and now == theirs["to"]:
        atomic_write(index, d["merged"])
        say = f"git was cut off while it brought the Mac's folder to {d['to'][:10]}: some files are new and some old. {INDEX} is whole. Someone on the Mac has to look at `git status` and finish it"
    elif now not in (d["mine"], d["merged"]):
        aside = saved.with_name(f"pull-{d['to'][:10]}-{time.time_ns()}.json")
        saved.rename(aside)               # someone went on from there: nothing is overwritten, nothing lost
        return f"{INDEX} changed while the queue brought in {d['to'][:10]}, so the queue's own rows weren't put back: they are in {aside.relative_to(root)} under \"merged\""
    saved.unlink()
    return say


def first_row(root: Path, queue: Path, exp_id: str) -> str | None:
    """An experiment's row as the queue added it (Autopilot.register): from the commit of its first submitted job."""
    for j in sorted(load_history(queue)["jobs"], key=lambda j: str((j.get("submitted") or {}).get("utc"))):
        if j.get("exp_id") == exp_id and "submitted" in j and j.get("commit"):
            rows = git(root, "show", f"{j['commit']}:{INDEX}", ok=False).splitlines()
            return next((ln for ln in rows if ln.startswith(exp_id + "\t")), None)
    return None


def pull(root: Path, queue: Path, to: str, at: str) -> str | None:
    """Move the copy from commit `at`, where `look` saw it, to commit `to`. None if done, a reason to try again later, or Stopped.
    On the scheduler's own thread: it starts nothing meanwhile."""
    with file_lock(queue.with_name(queue.name + ".lock")):
        why = in_the_way(root, queue)
        if why:
            return why
        with file_lock(root / "experiments/.audit.lock"):
            lost = recover(root)
            if lost:
                raise Stopped(lost)
            if git(root, "rev-parse", "HEAD").strip() != at:
                return "someone moved the Mac's folder to another commit just now"
            if elsewhere(root):
                raise Stopped(elsewhere(root))
            if git(root, "diff", "--cached", "--name-only").strip():
                raise Stopped("someone has changes staged in the Mac's folder")
            index = root / INDEX
            base, mine, own = git(root, "show", f"HEAD:{INDEX}"), index.read_text(), reports(root, to)
            merged = merge_index(base, mine, git(root, "show", f"{to}:{INDEX}"), lambda e: first_row(root, queue, e)) if mine != base else ""
            for name, text in own.items():
                atomic_write(root / KEPT / f"{Path(name).stem}-{to[:10]}.md", text)
            heads = {name: git(root, "show", f"HEAD:{name}") for name in own}
            if index.read_text() != mine or any((root / name).read_text() != text for name, text in own.items()):
                return "someone is writing in experiments/ just now"
            wrong = []
            try:
                if mine != base or own:
                    atomic_write(root / SAVED, json.dumps({"from": at, "to": to, "mine": mine, "merged": merged or git(root, "show", f"{to}:{INDEX}"), "reports": own}))
                    atomic_write(index, base)
                    for name, text in heads.items():
                        atomic_write(root / name, text)
                git(root, "merge", "-q", "--ff-only", "--no-overwrite-ignore", to)
            except (Stopped, OSError, subprocess.SubprocessError) as exc:
                wrong.append(str(exc))
            lost = recover(root)
            if wrong or lost:
                raise Stopped("; ".join([*wrong, *([lost] if lost else [])]))
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Bring the Mac's copy up to top/main, by hand.")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2], help="the project folder, if this file is run from another checkout")
    ap.add_argument("--remote", default="private")
    ap.add_argument("--with-queue-program", action="store_true", help="also a new version of the queue's own program; restart the scheduler right after")
    a = ap.parse_args()
    root = a.root.resolve()
    try:
        c = look(root, a.remote, {})
        own = a.with_queue_program and git(root, "merge-base", "HEAD", REF).strip() == c["at"]
        to = c["new"] if own else c["to"]
        wait = pull(root, root / "experiments/QUEUE.json", to, c["at"]) if to else c["why"] or "nothing new"
    except (Stopped, OSError, ValueError, subprocess.SubprocessError) as exc:
        wait = str(exc)
    print(f"nothing changed: {wait}" if wait else f"the copy is now at {to[:10]}")
    return 1 if wait else 0


if __name__ == "__main__":
    sys.exit(main())
