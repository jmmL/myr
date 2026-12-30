#!/usr/bin/env python3
"""Open or close an experiment with one command, instead of by hand in five files.

  tools/exp new --slug quiet-search --name "Search without noise" --about "See if ... " --lane search-az \
                --hypothesis "..." --predicted "metric=...; value=0.51; ..." [--status idea]
      takes the next free number and pushes the INDEX.tsv row, the NAMES.json entry and a report from TEMPLATE.md to top/main at
      once. Two people at the same time get two numbers: the later push is refused, and takes the next number by itself.
  tools/exp next                      the next free number, without taking it
  tools/exp close 319 --verdict discard --observed "metric=...; value=0.498; ..."
      after the results are in and the report is written: sets the row's status and `observed`, the report's status line and the
      bid. Names the experiment's jobs that still wait. On the Mac, --jobs calls those off and archives what is over.

An experiment that has not run is closed only on an explicit request: close says so and wants --user-asked.
Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "experiments"), str(ROOT / "organic")]
VERDICTS = ("keep", "discard", "inconclusive", "diagnostic", "aborted", "crash", "done")
NOT_RUN = ("idea", "planned", "queued")
TRIES = 6


class Stop(Exception):
    """Something the person has to see; the message is all they need."""


def git(root: Path, *a: str, ok: bool = False) -> str:
    r = subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, errors="replace")
    if r.returncode and not ok:
        raise Stop(f"git {a[0]}: {(r.stderr or r.stdout).strip()[-600:]}")
    return r.stdout.strip() if r.returncode == 0 else ""


def remote_of(root: Path) -> str:
    return "private" if "private" in git(root, "remote").split() else "origin"


def rows_of(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE))


def numbers(index: str, names: str, files: list[str]) -> set[int]:
    """Every experiment number in use: rows, names, and reports or bids without a row yet."""
    seen = [r["exp_id"] for r in rows_of(index)] + [Path(f).name for f in files if f.startswith("experiments/2")]
    found = {int(m[1]) for x in seen if (m := re.match(r"\d{4}-\d\d-\d\d_(\d{3})", x))}
    found |= {int(k[:3]) for k in json.loads(names) if k[:3].isdigit()}
    return found | {int(m[1]) for f in files if (m := re.fullmatch(r"experiments/bids/(\d{3})[a-z]?\.json", f))}


def taken(root: Path, ref: str) -> set[int]:
    """Numbers used on top/main or in this folder, committed or not."""
    there = numbers(git(root, "show", f"{ref}:experiments/INDEX.tsv"), git(root, "show", f"{ref}:experiments/NAMES.json"),
                    git(root, "ls-tree", "--name-only", ref, "experiments/", "experiments/bids/").splitlines())
    exp = root / "experiments"
    return there | numbers((exp / "INDEX.tsv").read_text(), (exp / "NAMES.json").read_text(),
                           [str(p.relative_to(root)) for p in [*exp.glob("2*.md"), *exp.glob("bids/*.json")]])


def report(root: Path, exp_id: str, a: argparse.Namespace) -> str:
    text = (root / "experiments/TEMPLATE.md").read_text()
    for field, value in (("id", exp_id), ("date", exp_id[:10]), ("agent", a.agent), ("lane", a.lane), ("status", a.status)):
        text = re.sub(rf"(?m)^{field}: .*$", lambda _, f=field, v=value: f"{f}: {v}", text, count=1)
    text = text.replace("# Title", f"# {exp_id.split('_')[1]}: {a.name}\n\n{a.about}", 1)
    text = text.replace("- **Hypothesis:** ...", f"- **Hypothesis:** {a.hypothesis}", 1)
    return text.replace("- **Expected delta:** ...", f"- **Expected delta:** {a.predicted}", 1)


def add_name(path: Path, num: str, name: str, about: str) -> None:
    text = path.read_text().rstrip()
    if num in json.loads(text):
        raise Stop(f"{num} has a name already")
    entry = f'"{num}": ' + json.dumps({"name": name, "about": about}, ensure_ascii=False)
    path.write_text(text[:-1].rstrip() + ("," if len(json.loads(text)) else "") + f"\n    {entry}\n}}\n")


def register(tree: Path, num: int, a: argparse.Namespace) -> str:
    """Writes the three files in `tree`; returns the experiment's id."""
    exp_id = f"{a.date}_{num:03d}_{a.slug}"
    index = tree / "experiments/INDEX.tsv"
    text = index.read_text()
    row = {"exp_id": exp_id, "date": a.date, "agent": a.agent, "lane": a.lane, "status": a.status, "hypothesis": a.hypothesis,
           "primary_metric": a.metric, "predicted": a.predicted, "report_file": f"experiments/{exp_id}.md"}
    index.write_text(text + ("" if text.endswith("\n") else "\n") + "\t".join(row.get(h, "-") for h in text.split("\n", 1)[0].split("\t")) + "\n")
    add_name(tree / "experiments/NAMES.json", f"{num:03d}", a.name, a.about)
    (tree / f"experiments/{exp_id}.md").write_text(report(tree, exp_id, a))
    return exp_id


def new(root: Path, a: argparse.Namespace) -> str:
    from expq.writeup import good_name
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", a.slug) or len(a.slug) > 50:
        raise Stop("--slug is lower-case words with dashes, like quiet-search")
    if not good_name({"name": a.name, "about": a.about}):
        raise Stop("--name is at most 60 characters and --about one line of at most 200")
    if any("\t" in v or "\n" in v for v in (a.hypothesis, a.predicted, a.metric, a.agent, a.lane)):
        raise Stop("no tabs or line breaks: these go in a table")
    remote = remote_of(root)
    for _ in range(TRIES):
        git(root, "fetch", "-q", remote, "+refs/heads/top/main:refs/remotes/" + remote + "/top/main")
        ref = f"refs/remotes/{remote}/top/main"
        with tempfile.TemporaryDirectory(prefix="exp-new-") as tmp:
            tree = Path(tmp) / "tree"
            git(root, "worktree", "add", "-q", "--detach", str(tree), ref)
            try:
                exp_id = register(tree, max(taken(root, ref)) + 1, a)
                git(tree, "add", "experiments")
                git(tree, "commit", "-q", "-m", f"Register {exp_id}: {a.name}")
                r = subprocess.run(["git", "push", "-q", remote, "HEAD:refs/heads/top/main"], cwd=tree, capture_output=True, text=True)
                if r.returncode == 0:
                    git(root, "fetch", "-q", remote, "+refs/heads/top/main:refs/remotes/" + remote + "/top/main")
                    return exp_id
                said = r.stdout + r.stderr
                if not re.search(r"fetch first|non-fast-forward|cannot lock ref|remote rejected.*(lock|reference)", said):
                    raise Stop(f"the push was refused, so no number is taken:\n{said.strip()[-1500:]}")
            finally:
                git(root, "worktree", "remove", "--force", str(tree), ok=True)
    raise Stop(f"top/main moved {TRIES} times in a row; try again")


# ---------------------------------------------------------------- closing
def waiting(root: Path, exp_id: str) -> tuple[list[str], list[str]]:
    """(its own waiting jobs, other experiments' jobs that wait for one of those, directly or not), from the Mac's queue file."""
    path = root / "experiments/QUEUE.json"
    if not path.is_file():
        return [], []
    jobs = json.loads(path.read_text())["jobs"]
    live = [j for j in jobs if j.get("status", "pending") == "pending"]
    own = [j["id"] for j in live if j.get("exp_id") == exp_id]
    behind, more = set(own), True
    while more:
        more = {j["id"] for j in live if j["id"] not in behind and behind & set(j.get("depends_on") or [])}
        behind |= more
    return own, [j["id"] for j in live if j["id"] in behind and j["id"] not in own]


def close(root: Path, a: argparse.Namespace) -> list[str]:
    import audit
    audit.ROOT, audit.EXP = root, root / "experiments"
    hit = [r for r in rows_of((root / "experiments/INDEX.tsv").read_text()) if a.exp in (r["exp_id"], *r["exp_id"].split("_")[1:2])]
    if len(hit) != 1:
        raise Stop(f"{len(hit)} experiments match {a.exp}" + (": give the whole id" if hit else ""))
    row = hit[0]
    exp_id, num = row["exp_id"], row["exp_id"].split("_")[1]
    if row["status"] in NOT_RUN and not a.user_asked:
        raise Stop(f"{exp_id} is {row['status']}: it never ran. Closing such an experiment needs an explicit request; if there is one, add --user-asked")
    md = root / f"experiments/{exp_id}.md"
    if not md.is_file():
        raise Stop(f"write experiments/{exp_id}.md first (python3 organic/expq/writeup.py {num})")
    busy = [j["id"] for j in _jobs(root) if j.get("exp_id") == exp_id and str(j.get("status")).startswith("running")]
    if busy:
        raise Stop(f"still running: {', '.join(busy)}")
    own, others = waiting(root, exp_id)
    if a.jobs and others:
        raise Stop(f"calling off its jobs would also stop other experiments' jobs that wait for them: {', '.join(others)}. "
                   "Free those first (exp_queue.py edit ID depends_on=[...]), or close without --jobs")
    if audit.set_fields(exp_id, [f"observed={a.observed}", f"status={a.verdict}"]):
        raise Stop("nothing was changed")
    text = md.read_text()
    md.write_text(re.sub(r"(?m)^status: .*$", f"status: {a.verdict}", text, count=1) if text.startswith("---") else text)
    said = [f"{exp_id}: {a.verdict}, in INDEX.tsv and in the report"]
    bid = root / f"experiments/bids/{num}.json"
    if bid.is_file() and (b := json.loads(bid.read_text())).get("status") in ("open", "approved") and not b.get("next_step"):
        bid.write_text(re.sub(r'("status":\s*)"[a-z]+"', r'\1"done"', bid.read_text(), count=1))
        said.append(f"its bid was {b['status']}, now done; add how the forecast came out: tools/bid record")
    if a.jobs and (root / "experiments/QUEUE.json").is_file():
        from expq.archive import archive_jobs
        from expq.store import disable_job
        for j in own:
            said.append(f"{disable_job(root / 'experiments/QUEUE.json', j, f'{num} is closed: {a.verdict}')} {j}")
        said.append(archive_jobs(root / "experiments/QUEUE.json", root, apply=True))
    elif own:
        said.append(f"still waiting in the queue: {', '.join(own)}. Call them off with --jobs")
    elif not (root / "experiments/QUEUE.json").is_file():
        said.append(f"the queue is on the Mac: see tools/queue status {num}, and call off what still waits with \"do\": [{{\"disable\": ID, \"reason\": ...}}] in a job file")
    if others:
        said.append(f"other experiments' jobs wait for them: {', '.join(others)}")
    return said


def _jobs(root: Path) -> list[dict]:
    path = root / "experiments/QUEUE.json"
    return json.loads(path.read_text())["jobs"] if path.is_file() else []


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new")
    for f in ("slug", "name", "about", "lane", "hypothesis", "predicted"):
        s.add_argument(f"--{f}", required=True)
    s.add_argument("--metric", default="-", help="what decides it")
    s.add_argument("--agent", default="Claude")
    s.add_argument("--status", choices=("idea", "planned", "queued"), default="planned")
    s.add_argument("--date", default=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"))
    sub.add_parser("next")
    s = sub.add_parser("close")
    s.add_argument("exp")
    s.add_argument("--verdict", choices=VERDICTS, required=True)
    s.add_argument("--observed", required=True, help="what happened, with the same label as the forecast")
    s.add_argument("--jobs", action="store_true", help="on the Mac: call off its waiting jobs and archive what is over")
    s.add_argument("--user-asked", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "new":
            exp_id = new(root, a)
            print(f"{exp_id} is on top/main. Get it here with: git merge {remote_of(root)}/top/main; then fill in experiments/{exp_id}.md")
        elif a.cmd == "next":
            remote = remote_of(root)
            git(root, "fetch", "-q", remote, f"+refs/heads/top/main:refs/remotes/{remote}/top/main")
            print(f"{max(taken(root, f'refs/remotes/{remote}/top/main')) + 1:03d}")
        else:
            print("\n".join(close(root, a)))
    except Stop as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
