#!/usr/bin/env python3
"""Exp 333's one L4 session (job 333-l4trace), driven from the Mac by the queue: a trace of the learning step with
today's settings (run_333.py on the machine). Approved 25 Dec: about 1 unit, cap 1.5.

colab_331.py's way of working, files and safeguards, with its own ledger (organic/runs/333-l4trace/colab_units.json).
At most CAP = 1.5 units over every try; about 22 minutes. The machine closes itself HARD_MIN minutes after it was asked
for, or 10 minutes after this Mac last spoke to it. Needs what colab_331.py needs, where that left it (organic/runs/331-colab/assets).
  python organic/cloud/colab_333.py check    # free, opens nothing
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_331 as c  # noqa: E402

k = c.k
c.LIMITS.update(CAP=1.5, OPERATING=1.42, HARD_MIN=30, NEED_MIN=23, ARMS_MIN=16)
_script = k.remote_script


def remote_script(to: Path):
    _script(to)
    text = to.read_text()
    for old, new in (('"organic/cloud/run_331.py"]', '"organic/cloud/run_333.py"]'),
                     ('"organic/runs/331-colab/out"', '"organic/runs/333-l4trace/out"')):
        if text.count(old) != 1:
            raise RuntimeError(f"colab_331.py's machine side has changed: {old!r} is not there once")
        text = text.replace(old, new)
    to.write_text(text)


_fetch = k.m.fetch
FAR = "/content/x300/mtg-rl/organic/runs/333-l4trace/out/train-timeline"   # where run_333.py leaves the database's parts


def fetch(s, tries=1):
    """The usual copy (numbers and logs), then the timeline database's parts one at a time, so that a slow or failed
    download of them costs nothing else. A part already here is not asked for again; a missed one is tried at the next copy."""
    ok = _fetch(s, tries)
    here = k.m.OUT / "train-timeline"
    if ok and (here / "db-parts.json").exists():
        for name in json.loads((here / "db-parts.json").read_text()):
            if (here / name).exists():
                continue
            try:
                k.m.c.cli("download", "-s", s.name, f"{FAR}/{name}", str(here / f"{name}.tmp"), timeout=90)
                (here / f"{name}.tmp").replace(here / name)
                k.m.log(f"copied {name}")
            except Exception as ex:   # noqa: BLE001
                k.m.log(f"copy of {name}: {str(ex)[-200:]}")
                break
    return ok


k.m.fetch = fetch
k.BASE = k.ROOT / "organic/runs/333-l4trace"   # the assets stay in 331's folder
k.remote_script = c.remote_script = remote_script

if __name__ == "__main__":
    sys.exit(k.main())
