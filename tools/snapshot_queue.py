#!/usr/bin/env python3
"""Copy the live queue to experiments/QUEUE.snapshot.json, without personal names, accounts or home path.

The live file (experiments/QUEUE.json) is not in git; this copy is, so the plan survives the loss of the Mac.
Run it about once a day, then commit and push: python3 tools/snapshot_queue.py
"""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def out(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


text = (ROOT / "experiments/QUEUE.json").read_text()
json.loads(text)   # a half-written file stops here
home = str(Path.home())
name = out("git", "config", "user.name")
logins = {Path.home().name, out("git", "config", "user.email").split("@")[0]}
logins |= set(re.findall(r"github\.com[:/]([^/]+)/", out("git", "remote", "-v")))
text = text.replace(home, "~")
for w in sorted({w for w in logins if len(w) > 2}, key=len, reverse=True):
    text = re.sub(re.escape(w), "OWNER", text, flags=re.I)
for w in [name, *name.split()]:
    if len(w) > 2:
        text = re.sub(rf"\b{re.escape(w)}\b", "the user", text, flags=re.I)
jobs = json.loads(text)["jobs"]
(ROOT / "experiments/QUEUE.snapshot.json").write_text(text)
print(f"{len(jobs)} jobs written to experiments/QUEUE.snapshot.json")
