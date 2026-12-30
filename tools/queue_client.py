#!/usr/bin/env python3
"""tools/queue: see the Mac's queue and give it work, from any clone of the private repo (organic/expq/AUTOPILOT.md).

  tools/queue status [TEXT]          running, waiting, held, finished; only lines with TEXT
  tools/queue verdicts [TEXT]        what the planned looks at matches said
  tools/queue answer NAME            was my job file taken? every reason if not
  tools/queue hash PATH ...          sha256 of files on the Mac, as far as known; asks the Mac for the others
  tools/queue check FILE.json        the checks that need no Mac
  tools/queue rehearse FILE.json     lays out each job's checkout as the Mac will and looks for the files it names; submit does it too
  tools/queue idle                   hours a day the Mac and each Kaggle session had nothing to do
  tools/queue submit FILE.json       check, rehearse, commit as experiments/submit/NAME.json and push on this branch (claude/...)

submit fills in "commit" (the current commit, pushed with it) and any "sha256": "?" the board knows. The Mac looks every two
minutes while it is awake. `submit --anyway` goes on although the rehearsal missed files that the job in fact doesn't use. A name is used once; after a refusal the same name may be sent again.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "organic"))
from expq import rehearse, submit, usage  # noqa: E402
from expq.kshare import BOARD, BRANCH, Share, ShareError  # noqa: E402


def git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"git {args[0]}: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def remote_of(root: Path) -> str:
    have = git(root, "remote").split()
    return "private" if "private" in have else "origin"


def board(root: Path, remote: str) -> dict:
    try:
        b = Share("cloud", root=root, remote=remote, branch=BRANCH, file=BOARD).read()
    except ShareError as exc:
        sys.exit(f"can't read the board: {exc}")
    if not b.get("ts"):
        sys.exit("the Mac has not published a board yet (the autopilot is off)")
    return b


def ago(b: dict) -> str:
    m = (time.time() - b["ts"]) / 60
    return f"{m:.0f} min ago" if m < 120 else f"{m / 60:.0f} h ago: the Mac is asleep or off"


def status(b: dict, text: str) -> None:
    def has(x):
        return not text or text in json.dumps(x)
    def times(j):
        return "".join(f", {k} {j[k]}" for k in ("added", "started") if j.get(k))
    print(f"Mac last seen {ago(b)}. " + ("Takes job files." if b.get("takes_jobs") else f"Takes no job files: {b.get('closed')}.") +
          (f" New Mac jobs on hold: {b['hold']}." if b.get("hold") else ""))
    left, code = b.get("left") or {}, b.get("code") or {}
    for name in ("mac", "kaggle") if left and not text else ():
        h = left.get(name)
        print(usage.warning(name, h, left["could"][name]) + "." if h is not None and h < usage.SHORT_H else
              f"{usage.WHAT[name]} work for " + (f"about {h:.0f} hours" if h is not None else f"over {usage.FAR_H:.0f} hours") + " (an estimate).")
    if code.get("behind"):
        print(f"The Mac's copy of the code is {code['behind']} commits behind top/main: {code.get('why') or code.get('waits') or 'being brought up to date'}.")
    for part, show in (("running", lambda j: f"since {j.get('started')}" + (f", added {j['added']}" if j.get("added") else "") + (f", {j['parts']}" if "parts" in j else "")),
                       ("waiting", lambda j: j["why"]), ("held", lambda j: j["why"]),
                       ("off", lambda j: f"{j['status']}: {j['why']}"),
                       ("finished", lambda j: f"{j['status']} {j['utc']}" + times(j) + (f": {j['why']}" if j.get("why") else ""))):
        rows = [j for j in b.get(part, []) if has(j)]
        shown = rows[-15:] if part == "finished" and not text else rows[:25] if not text else rows
        print(f"\n{part} ({len(rows)})")
        for j in shown:
            print(f"  {j['id']} [{j['resource']}] {show(j)}")
        if len(shown) < len(rows):
            print(f"  ... {len(rows) - len(shown)} more: tools/queue status TEXT")


def idle(b: dict) -> None:
    print("hours by UTC day; Kaggle: the first session to the last; from the log: good to about ten minutes a job\n"
          "day         watched  Mac idle  Kaggle sessions idle")
    for day, x in (b.get("usage") or {}).items():
        print(f"{day}  {x['watched_h']:7.1f}  {x['mac_idle_h']:8.1f}  {' '.join(f'{h:5.1f}' for h in x['kaggle_idle_h'])}  ({x['from']})")


def fill(data: dict, root: Path, b: dict | None) -> list[str]:
    """Put in the commit and the hashes the board knows. Returns paths whose hash nobody knows yet."""
    unknown = []
    if data.get("jobs") and not data.get("commit"):
        data["commit"] = git(root, "rev-parse", "HEAD")
    known = (b or {}).get("inputs", {})
    for n in (n for j in data.get("jobs", []) for n in j.get("needs", []) if n.get("sha256") == "?"):
        if n["path"] in known:
            n["sha256"] = known[n["path"]]["sha256"]
        else:
            unknown.append(n["path"])
    return unknown


def push_file(root: Path, remote: str, name: str, data: dict) -> None:
    branch = git(root, "branch", "--show-current")
    if not branch.startswith("claude/"):
        sys.exit(f"job files go on a claude/... branch, not {branch or 'a detached commit'}")
    path = root / submit.DIR / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1) + "\n")
    rel = str(path.relative_to(root))
    git(root, "add", "--", rel)
    if git(root, "status", "--porcelain", "--", rel):
        git(root, "commit", "-q", "-m", f"Queue: submit {name}", "--", rel)
    git(root, "push", "-q", "-u", remote, branch)


def main(argv: list[str] | None = None, root: Path = HERE) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["status", "verdicts", "answer", "hash", "check", "rehearse", "idle", "submit"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--remote", default="")
    ap.add_argument("--json", action="store_true", help="status: the whole board")
    ap.add_argument("--anyway", action="store_true", help="submit: although the rehearsal missed files")
    a = ap.parse_args(argv)
    remote = a.remote or remote_of(root)
    if a.cmd == "status":
        b = board(root, remote)
        print(json.dumps(b, indent=1)) if a.json else status(b, a.args[0] if a.args else "")
        return 0
    if a.cmd == "idle":
        idle(board(root, remote))
        return 0
    if a.cmd == "verdicts":
        for v in board(root, remote).get("verdicts", []):
            if not a.args or a.args[0] in json.dumps(v):
                print(f"{v['utc']} {v['exp_id']} {v['job']} at {v['at']}: {v['verdict']} {json.dumps(v['numbers'])}"
                      + "".join(f"; {w.replace('_', ' ')}: {', '.join(v[w])}" for w in ("next", "called_off", "still_running") if v.get(w)))
        return 0
    if not a.args:
        ap.error(f"{a.cmd} needs an argument")
    if a.cmd == "answer":
        b = board(root, remote)
        x = next((x for x in b.get("answers", []) if x["name"] == a.args[0]), None)
        if not x:
            print(f"no answer yet to {a.args[0]}; Mac last seen {ago(b)}")
            return 1
        print(f"{x['name']}: {x['answer']}" + (" (this is about the first version; the later one was refused)" if x["answer"] == "accepted" and x.get("why") else ""))
        for w in x.get("why") or []:
            print(f"  refused because {w}")
        for i, w in (x.get("waits_for_approval") or {}).items():
            print(f"  {i} waits for approval: {'; '.join(w)}")
        for w in x.get("notes") or []:
            print(f"  {w}")
        return 0 if x["answer"] == "accepted" else 1
    if a.cmd == "hash":
        known = board(root, remote).get("inputs", {})
        ask = [p for p in a.args if p not in known]
        for p in a.args:
            print(f"{known[p]['sha256'] if p in known else 'not known yet':64}  {p}")
        if ask:
            name = f"hash-{int(time.time())}"
            data = {"thread": "cmsg_none", "title": "asks for hashes", "do": [{"hash": p} for p in ask]}
            bad, _ = submit.check_file(data, lambda sha: submit.Commit(root, sha))
            if bad:
                sys.exit("\n".join(bad))
            push_file(root, remote, name, data)
            print(f"asked the Mac; in a few minutes: tools/queue answer {name}")
        return 0

    path = Path(a.args[0])
    if not submit.NAME.fullmatch(path.stem):
        sys.exit("the file's name becomes the submission's name: letters, digits, dashes and underscores only")
    data = json.loads(path.read_text())
    needs = any(n.get("sha256") == "?" for j in data.get("jobs", []) for n in j.get("needs", []))
    b = board(root, remote) if needs or a.cmd in ("submit", "rehearse") else None
    unknown = fill(data, root, b)
    if unknown:
        sys.exit("their hashes on the Mac aren't known yet; run: tools/queue hash " + " ".join(unknown))
    bad, wait = submit.check_file(data, lambda sha: submit.Commit(root, sha))
    dirty = [ln[3:] for ln in git(root, "status", "--porcelain", "--untracked-files=no").splitlines()]
    if dirty:
        print(f"note: not in the commit, so the job won't see it: {', '.join(dirty[:5])}")
    for i, w in wait.items():
        print(f"{i} will wait for approval: {'; '.join(w)}")
    if bad:
        print("\n".join(f"refused: {x}" for x in bad))
        return 1
    if a.cmd == "check":
        print("ok as far as this can be checked without the Mac")
        return 0
    wrong, doubt, note = rehearse.rehearse(root, data, b.get("inputs", {}), b.get("built", {}))
    print("\n".join([f"wrong: {x}" for x in wrong] + [f"missing? {x}" for x in doubt] + [f"note: {x}; another job of the file has it" for x in note]) or "rehearsal: every file the jobs name is there")
    if a.cmd == "rehearse" or wrong or (doubt and not a.anyway):
        if a.cmd == "submit":
            print("not sent" + ("" if wrong else "; if the jobs don't use these files, send it with --anyway"))
        return 1 if wrong or doubt else 0
    if path.stem in {x["name"] for x in b.get("answers", []) if x["answer"] == "accepted"}:
        sys.exit(f"{path.stem} was accepted before; use a new name")
    if "usage" not in b:         # the Mac still runs the queue program from before `mem_from` and would refuse the field; its form was checked above
        data = data | {"jobs": [{k: v for k, v in j.items() if k != "mem_from"} for j in data.get("jobs", [])]}
        print("note: sent without mem_from, which the Mac's older queue program doesn't know; keep it in your own copy, a later one asks for it")
    push_file(root, remote, path.stem, data)
    print(f"pushed; the Mac looks every two minutes while it's awake: tools/queue answer {path.stem}" if b.get("takes_jobs") else
          f"pushed, but the Mac takes no job files now: {b.get('closed')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
