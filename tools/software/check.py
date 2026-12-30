#!/usr/bin/env python3
"""Is our software declared in one place, and is it current? Rules: docs/software.md. Standard library only.

    python3 tools/software/check.py             pixi.toml, exceptions.json and the generated files agree; no file names a version itself
    python3 tools/software/check.py --write     writes the generated files again after `pixi update`
    python3 tools/software/check.py --latest    also asks PyPI and conda-forge for anything newer than pixi.lock (needs pixi)
"""
import argparse
import datetime
import fnmatch
import json
import re
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIST, LOCK, REQS = "pixi.toml", "pixi.lock", "requirements-lock.txt"
TORCH = "organic/torch216.py"
HEAD = "# Generated from pixi.lock by tools/software/check.py --write, for the security scanners. Install nothing from it: use pixi.\n"
LOOK_IN = ("organic", "play", "tools", "exploit", ".github", ".claude")
SKIP = ("organic/archive/*", "organic/patches/*", "tools/upgrade/*", "tools/software/*", "tools/test_*.py", "*.md", TORCH)
NAMES_ONE = re.compile(r"\b(?:torch|numpy|duckdb|pyyaml|scipy|pyarrow|modal|kaggle)==\d|\bgo1\.\d+\.\d+|go\.dev/dl|pip3? install|pip_install|apt(?:-get\b.*|_)install"
                       r"|uv run .*--with\b|npm install -g|\bgo install ")
STABLE = re.compile(r"\d+(\.\d+)*")


def num(v):
    return tuple(int(x) for x in v.split("."))


def tables(node, key):
    """Every table called key, in any feature or target."""
    for k, v in node.items():
        if isinstance(v, dict):
            if k == key:
                yield v
            else:
                yield from tables(v, key)


def declared(text):
    """name -> (kind, limit or None) for everything pixi.toml asks for."""
    doc, out = tomllib.loads(text), {}
    for kind, key in (("conda", "dependencies"), ("pypi", "pypi-dependencies")):
        for t in tables(doc, key):
            for name, spec in t.items():
                v = spec if isinstance(spec, str) else spec.get("version", "*")
                out[name] = (kind, None if v == "*" else v)
    return out


def locked(text):
    """name -> the versions in pixi.lock (one, unless the platforms differ)."""
    out = {}
    for m in re.finditer(r"^- pypi: \S+\n  name: (\S+)\n  version: '?([^\s']+)'?", text, re.M):
        out.setdefault(m[1].lower(), set()).add(m[2])
    for m in re.finditer(r"^- conda: \S+/([^/\s]+)-([^-/\s]+)-[^-/\s]+\.(?:conda|tar\.bz2)$", text, re.M):
        out.setdefault(m[1], set()).add(m[2])
    return out


def requirements(text):
    rows = sorted({f"{m[1].lower()}=={m[2]}" for m in re.finditer(r"^- pypi: \S+\n  name: (\S+)\n  version: '?([^\s']+)'?", text, re.M)})
    return HEAD + "\n".join(rows) + "\n"


def torch_pin(source, version):
    return re.sub(r'^VERSION = "[^"]+"', f'VERSION = "{version}"', source, count=1, flags=re.M)


def generated(root):
    """path -> what it should hold."""
    lock = (root / LOCK).read_text()
    torch = max(locked(lock)["torch"], key=num)
    return {REQS: requirements(lock), TORCH: torch_pin((root / TORCH).read_text(), torch)}


def own_versions(files, allowed):
    """Lines of tracked files that name a version or install something themselves: (path, line number, line)."""
    out = []
    for path, text in files:
        if any(fnmatch.fnmatch(path, p) for p in (*SKIP, *allowed)):
            continue
        out += [(path, n, ln.strip()) for n, ln in enumerate(text.splitlines(), 1) if NAMES_ONE.search(ln)]
    return out


def tracked(root):
    names = subprocess.run(["git", "ls-files", "-z", "--", *LOOK_IN], cwd=root, capture_output=True, text=True, check=True).stdout.split("\0")
    for n in names:
        if n.endswith((".py", ".sh", ".yml", ".yaml", ".toml", ".txt")) and (root / n).is_file():
            yield n, (root / n).read_text(errors="replace")


def notes(root, today):
    """Worth knowing, but no reason to stop somebody else's push."""
    exc = json.loads((root / "tools/software/exceptions.json").read_text())
    have = locked((root / LOCK).read_text())
    out = [f"{name} has {len(have[name.lower()])} versions in {LOCK}, one platform is behind: {', '.join(sorted(have[name.lower()]))}"
           for name in declared((root / LIST).read_text()) if len(have.get(name.lower(), ())) > 1]
    return out + [f"the exception for {what} was to be looked at again by {e['look_again']}"
                  for what, e in [*exc["limits"].items(), *((", ".join(f["paths"][:2]), f) for f in exc["files"])]
                  if e["look_again"] and datetime.date.fromisoformat(e["look_again"]) < today]


def problems(root):
    """What stops a push."""
    out = []
    want, exc = declared((root / LIST).read_text()), json.loads((root / "tools/software/exceptions.json").read_text())
    have = locked((root / LOCK).read_text())
    for name, (_, limit) in want.items():
        if limit and name not in exc["limits"]:
            out.append(f"{LIST} limits {name} to {limit}, but exceptions.json gives no reason")
        if name.lower() not in have:
            out.append(f"{name} is in {LIST} and not in {LOCK}: run `pixi lock`")
    for path, text in generated(root).items():
        if not (root / path).exists() or (root / path).read_text() != text:
            out.append(f"{path} doesn't match {LOCK}: run `python3 tools/software/check.py --write`")
    allowed = [p for f in exc["files"] for p in f["paths"]]
    out += [f"{p}:{n} names a version or installs something itself (use pixi, or say why in exceptions.json): {ln[:100]}"
            for p, n, ln in own_versions(tracked(root), allowed)]
    return out


def newest_pypi(name):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=60) as r:
        rel = json.load(r)["releases"]
    return max((v for v, files in rel.items() if STABLE.fullmatch(v) and any(not f["yanked"] for f in files)), key=num)


def newest_conda(name, platform):
    r = subprocess.run(["pixi", "search", name, "--json", "--platform", platform], capture_output=True, text=True, check=True, cwd=ROOT)
    return max((p["version"] for rows in json.loads(r.stdout).values() for p in rows if p["name"] == name and STABLE.fullmatch(p["version"])), key=num)


def behind(root):
    """(name, locked, newest) for whatever pixi.toml asks for and is not on its newest stable release, limits aside."""
    have, out = locked((root / LOCK).read_text()), []
    for name, (kind, limit) in declared((root / LIST).read_text()).items():
        if limit:
            continue
        new = newest_pypi(name) if kind == "pypi" else newest_conda(name, "linux-64")
        old = min(have[name.lower()], key=num)
        if num(old) < num(new):
            out.append((name, old, new))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--latest", action="store_true")
    a = ap.parse_args()
    if a.write:
        for path, text in generated(ROOT).items():
            (ROOT / path).write_text(text)
        return 0
    bad = problems(ROOT) + notes(ROOT, datetime.date.today())
    if a.latest:
        bad += [f"{n}: {old} is installed, {new} is out" for n, old, new in behind(ROOT)]
    print("\n".join(bad) or "software: one list, no unexplained exception" + (", everything current" if a.latest else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
