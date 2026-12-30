"""Hashes of files and folders git doesn't hold (engines, networks, card data), which submitted jobs name in `needs`.
A folder's hash covers every file's path and content. Results are cached by size and time of change."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from .store import atomic_write, file_lock

MAX_BYTES, MAX_FILES = 20e9, 200_000
CACHE = "organic/runs/queue-v2/hashes.json"


def _sha(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        while b := fh.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def _files(top: Path) -> list[str]:
    if top.is_file():
        return [""]
    return sorted(os.path.relpath(os.path.join(d, f), top) for d, _, fs in os.walk(top, followlinks=True) for f in fs if f != ".DS_Store")


def load(root: Path) -> dict:
    try:
        return json.loads((Path(root) / CACHE).read_text())
    except (OSError, ValueError):
        return {}


def digest(root: Path, rel: str) -> str | None:
    """sha256 of root/rel (a file or folder), or None if it isn't there. ValueError if it can't be hashed or is far too big."""
    top = Path(root) / rel
    if not top.exists():
        return None
    names = _files(top)
    try:
        stats = [(n, *(lambda s: (s.st_size, s.st_mtime_ns, s.st_ino))(os.stat(top / n))) for n in names]
    except OSError as exc:
        raise ValueError(f"{rel} can't be hashed: it holds a dead link or a file that can't be read ({Path(exc.filename or '').name})") from exc
    if len(names) > MAX_FILES or sum(s[1] for s in stats) > MAX_BYTES:
        raise ValueError(f"{rel} is too big to hash ({len(names)} files, {sum(s[1] for s in stats) / 1e9:.0f} GB); name the parts you need")
    sig = hashlib.sha256(json.dumps(stats).encode()).hexdigest()
    old = load(root).get(rel)
    if old and old["sig"] == sig:
        return old["sha256"]
    sha = _sha(str(top)) if top.is_file() else hashlib.sha256(
        "".join(f"{_sha(str(top / n))}  {n}\n" for n in names).encode()).hexdigest()
    path = Path(root) / CACHE
    with file_lock(path.with_name(path.name + ".lock")):
        cache = {k: v for k, v in load(root).items() if (Path(root) / k).exists()}
        cache[rel] = {"sig": sig, "sha256": sha, "bytes": sum(s[1] for s in stats)}
        atomic_write(path, json.dumps(cache, indent=1, sort_keys=True))
    return sha
