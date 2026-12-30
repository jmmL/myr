#!/usr/bin/env python3
"""Give an engine (gorge) checkout its card data, .cards, from a ready-made copy when one fits exactly.

    python3 tools/engine_cards.py PATH_TO_GORGE [--rebuild] [--store DIR]

Replaces `make fetch-cards compile-cards dirac-tables` (about 80 s in a fresh cloud container). The copy is found by a key
over everything it was built from: the pinned card scripts, the Go version, and the contents of every source file compiled
into forgec (card compiler) and kgen (dirac's tables), uncommitted edits included. No copy with that key, or one that is
damaged, means a normal rebuild, which then saves its result. A .cards that is already there is used only if it
still matches, and is otherwise brought up to date by make, never replaced.

Copies live in the project's shared folder (private; card scripts are GPL-3.0, so keep them out of public repos). Without
that folder, as on the Mac, this is just the make command.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

STORE = Path(os.environ.get("ENGINE_CARDS_STORE", "shared/engine-cards"))
TOOLS = ["./cmd/forgec", "./dirac/cmd/kgen"]
BUILD = ["make", "fetch-cards", "compile-cards", "dirac-tables"]
FORMAT = "1"        # raise when what goes into a copy, or how it is checked, changes
KEEP = 6            # copies kept in the store, newest first (about 44 MB each)
STAMP = "engine-cards.json"


def make_var(root, name):
    m = re.search(rf"^{name}\s*\??:?=\s*(\S+)", (root / "Makefile").read_text(), re.M)
    if not m:
        raise SystemExit(f"engine_cards: no {name} in {root}/Makefile")
    # make reads these from the environment first (they are set with ?=)
    return os.environ.get(name) or m[1]


def go(root, *args):
    return subprocess.run(["go", *args], cwd=root, check=True, capture_output=True, text=True).stdout


def source_files(root, tools=TOOLS):
    """Every file of this module compiled or embedded into the tools."""
    out = go(root, "list", "-deps", "-json=Dir,Module,GoFiles,CgoFiles,CFiles,HFiles,SFiles,EmbedFiles", *tools)
    dec, i, files = json.JSONDecoder(), 0, {"go.mod"}
    while i < len(out.rstrip()):
        p, i = dec.raw_decode(out, i)
        i += len(out[i:]) - len(out[i:].lstrip())
        if (p.get("Module") or {}).get("Main"):
            d = Path(p["Dir"]).resolve().relative_to(root)
            files |= {str(d / f) for k, v in p.items() if k.endswith("Files") for f in v}
    if (root / "go.sum").exists():
        files.add("go.sum")
    return sorted(files)


def key_of(root, tools=TOOLS):
    h = hashlib.sha256()
    for part in (FORMAT, make_var(root, "FORGE_REPO"), make_var(root, "FORGE_REF"), go(root, "version").strip()):
        h.update(part.encode() + b"\0")
    for f in source_files(root, tools):
        h.update(f.encode() + b"\0" + hashlib.sha256((root / f).read_bytes()).digest())
    return h.hexdigest()


def contents(cards):
    """Names and sizes of the built files (not the 30,000 scripts, only their folders)."""
    out = {}
    for p in [*cards.glob("*"), *cards.glob("kernel-*tables/*"), *cards.glob("kernel-*tables/*/*")]:
        if p.name != STAMP and not p.name.endswith(".gob.gz.lock"):
            out[str(p.relative_to(cards))] = p.stat().st_size if p.is_file() else -1
    return out


def fits(cards, key, ref):
    """True if this .cards was built for key and nothing has changed it since."""
    try:
        s = json.loads((cards / STAMP).read_text())
        return s["key"] == key and json.loads((cards / "cards.lock").read_text())["ref"] == ref and s["contents"] == contents(cards)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def restore(root, store, key, ref):
    """Unpack the copy for key; None on success, else why not."""
    src, note = store / f"cards-{key}.tgz", store / f"cards-{key}.json"
    if not note.exists() or not src.exists():
        return "no ready-made copy for these versions"
    tmp = Path(tempfile.mkdtemp(prefix=".cards-new-", dir=root))
    try:
        shutil.copyfile(src, tmp / "a.tgz")     # read once, so the bytes checked are the bytes unpacked
        if digest(tmp / "a.tgz") != json.loads(note.read_text())["sha256"]:
            return "the ready-made copy is damaged"
        (tmp / "c").mkdir()
        subprocess.run(["tar", "-xzf", tmp / "a.tgz", "-C", tmp / "c"], check=True, capture_output=True)
        if not fits(tmp / "c", key, ref):
            return "the ready-made copy does not match its label"
        os.rename(tmp / "c", root / ".cards")
        return None
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as e:
        return f"the ready-made copy could not be used ({type(e).__name__})"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def save(root, store, key):
    store.mkdir(exist_ok=True)
    fd, name = tempfile.mkstemp(suffix=".tgz")
    os.close(fd)
    tmp, part = Path(name), store / f".part-{os.getpid()}-{key[:12]}"
    try:
        subprocess.run(["tar", "-czf", tmp, "-C", root / ".cards", "."], check=True, capture_output=True)
        shutil.copyfile(tmp, part)
        os.replace(part, store / f"cards-{key}.tgz")
        part.write_text(json.dumps({"sha256": digest(tmp), "made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
        os.replace(part, store / f"cards-{key}.json")      # last: a copy without its note is never used
    finally:
        tmp.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
    for old in sorted(store.glob("cards-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]:
        old.unlink(missing_ok=True)
        old.with_suffix(".tgz").unlink(missing_ok=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("engine", type=Path)
    ap.add_argument("--rebuild", action="store_true", help="ignore the ready-made copy and .cards' own label")
    ap.add_argument("--store", type=Path, default=STORE)
    a = ap.parse_args(argv)
    t0, root = time.time(), a.engine.resolve()
    cards, key, ref = root / ".cards", key_of(root), make_var(root, "FORGE_REF")

    def done(how):
        print(f"engine_cards: {how} in {time.time() - t0:.1f} s (key {key[:12]})")
        return 0

    fresh = not cards.exists() and not cards.is_symlink()
    if not a.rebuild and not fresh and fits(cards, key, ref):
        return done(".cards already up to date")
    if a.rebuild or not fresh:
        why = "asked to" if a.rebuild else ".cards is there but was not made for these versions"
    else:
        why = restore(root, a.store, key, ref)
        if why is None:
            return done("unpacked the ready-made copy")
    print(f"engine_cards: rebuilding: {why}", flush=True)
    if not cards.is_symlink():
        (cards / STAMP).unlink(missing_ok=True)
    rc = subprocess.run(BUILD, cwd=root).returncode
    if rc:
        return rc
    # Label and save only a clean build: started empty, with the sources unchanged by it (kgen may rewrite a stale ids.tsv).
    if fresh and not (root / "bin/.ids-rewritten").exists() and key_of(root) == key:
        (cards / STAMP).write_text(json.dumps({"key": key, "contents": contents(cards)}))
        if a.store.parent.is_dir():
            try:
                save(root, a.store, key)
            except (OSError, subprocess.CalledProcessError) as e:
                print(f"engine_cards: built, but the copy was not saved ({type(e).__name__})", file=sys.stderr)
    return done("rebuilt")


if __name__ == "__main__":
    sys.exit(main())
