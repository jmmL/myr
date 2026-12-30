#!/usr/bin/env python3
"""What a build of the web version is made of, as version.json says it: the engine commit, the bots and this repository's part.

    python3 made.py
"""
import hashlib
import json
import subprocess
from pathlib import Path

PLAY = Path(__file__).resolve().parent.parent
PARTS = ("battlesphere.json", "botlist", "webapp", "decks-aline")


def made():
    names = subprocess.run(["git", "-C", PLAY, "ls-files", "-z", "--cached", "--others", "--exclude-standard", *PARTS],
                           check=True, capture_output=True, text=True).stdout
    h = hashlib.sha256()
    for n in sorted({n for n in names.split("\0") if n and (PLAY / n).is_file()}):
        if n.startswith("webapp/test/") or n.endswith(".md"):
            continue  # not in the build
        h.update(f"{n}\0{hashlib.sha256((PLAY / n).read_bytes()).hexdigest()}\n".encode())
    both = json.loads((PLAY / "battlesphere.json").read_text())
    return {"engine": both["engine"]["commit"][:12], "bots": [b["label"] for b in both["bots"]], "app": h.hexdigest()[:12]}


def nets():
    """Each card set's bot: its name, and its network by the start of the sha256."""
    both = json.loads((PLAY / "battlesphere.json").read_text())
    return {{"fdn": "fdn", "fdnblbmh3": "mh3"}[b["options"]["set"]]: {"name": b["label"], "net": b["sha256"]["gonet"][:12]} for b in both["bots"]}


if __name__ == "__main__":
    print(json.dumps(made()))
