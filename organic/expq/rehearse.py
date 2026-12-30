"""Would the job find its files? Lays out a job's checkout exactly as the Mac will (at_commit.lay_out), away from the real folders, and
looks there for every file that its command, its settings and its own script name. Runs nothing. 25 Dec: 338's jobs looked for
another experiment's networks, which are in the full folder but not in a job's checkout.

It reads names, so it can't see a path a script puts together from parts, nor inside a results folder, which the jobs before fill. It
doesn't look into the programs the script calls: they name dozens of old files as defaults that no job uses.
"""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from . import at_commit, submit

DATA = re.compile(r"(?:(?<![\w./$}-])|(?<=:-))(?:\./|\.\./)?((?:organic/runs|organic/liborganic|draft-zero/data|gorge-organic|runs|play)(?:[\w./+-]*))([$*{%]?)")


def comments_out(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def names(text: str) -> set[str]:
    """The data files and folders a text names. Where a variable or a pattern follows, the folder before it."""
    out = set()
    for m in DATA.finditer(text):
        p = m[1].rstrip(".")
        if p.startswith("runs/"):          # from inside organic/
            p = "organic/" + p
        if m[2]:
            p = p.rpartition("/")[0]
        p = p.rstrip("/")
        if p.count("/") >= 1 and p not in ("organic/runs", "draft-zero/data", "organic/liborganic") and ".." not in p:
            out.add(p)
    return out


def given(job: dict) -> list[str]:
    libs = job.get("builds_lib") or []
    return [job["results"], *(n["path"] for n in job.get("needs", [])), *([libs] if isinstance(libs, str) else libs)]


def within(p: str, have: list[str]) -> bool:
    return any(p == g or p.startswith(g + "/") or g.startswith((p + "/", p + ".")) for g in have)


def missing(ck: Path, job: dict) -> dict[str, str]:
    """{path: who names it} for what isn't in the checkout."""
    settings = " ".join(map(str, [*job.get("command", []), *(job.get("env") or {}).values()]))
    script, out = submit.own_script(job), {}
    texts = {"its command or env": settings, script: comments_out((ck / script).read_text(errors="replace"))}
    for who, text in texts.items():
        for p in names(text):
            if not (ck / p).exists() and not within(p, given(job)):
                out.setdefault(p, who)
    return out


def rehearse(repo: Path, data: dict, inputs: dict, built: dict) -> tuple[list[str], list[str], list[str]]:
    """(what is wrong for certain, what looks wrong, what may be fine). inputs, built: the board's hashes of files on the Mac.
    A script often has parts for several jobs: a file that another job of the same script does have may be meant for that one."""
    wrong, doubt, note = [], [], []
    lost: dict[tuple[str, str], list[str]] = {}
    mine = {j["id"]: j for j in data.get("jobs", [])}
    top = Path(tempfile.mkdtemp(prefix="rehearse-"))
    try:
        root = top / "root"
        at_commit.git(repo, "init", "-q", str(root))            # an empty repository that borrows this one's objects
        there = lambda name: Path(repo, at_commit.git(repo, "rev-parse", "--git-path", name).strip()).resolve()  # noqa: E731
        (root / ".git/objects/info/alternates").write_text(f"{there('objects')}\n")
        if there("shallow").exists():
            shutil.copy(there("shallow"), root / ".git/shallow")
        for j in mine.values():
            if "command" not in j:
                continue
            for n in j.get("needs", []):
                have = inputs.get(n["path"], {}).get("sha256")
                if "from" in n:
                    libs = mine.get(n["from"], {}).get("builds_lib") or []
                    if n["path"] not in ([libs] if isinstance(libs, str) else libs) and built.get(n["path"], {}).get("job") != n["from"]:
                        wrong.append(f"{j['id']}: {n['from']} doesn't build {n['path']}")
                elif have is None:
                    doubt.append(f"{j['id']}: the Mac hasn't confirmed {n['path']}: tools/queue hash {n['path']}")
                elif have != n["sha256"]:
                    wrong.append(f"{j['id']}: {n['path']} is another file on the Mac: its sha256 there was {have}")
            ck = root / at_commit.SRC / j["id"]
            try:
                at_commit.lay_out(root, {k: v for k, v in j.items() if k != "engine_source" or v == at_commit.HERE} | {"commit": data["commit"]}, ck)
                for p, who in missing(ck, j).items():
                    lost.setdefault((p, who), []).append(j["id"])
            except at_commit.Refused as exc:
                wrong.append(f"{j['id']}: {exc}")
            finally:
                at_commit.remove(root, ck)
    finally:
        shutil.rmtree(top, ignore_errors=True)
    for (p, who), ids in sorted(lost.items()):
        others = any(within(p, given(j)) for j in mine.values() if j["id"] not in ids)
        (note if others else doubt).append(f"{', '.join(ids)}: {p} (in {who}) won't be in the checkout" + ("" if others else ": name it in `needs`"))
    return wrong, doubt, note
