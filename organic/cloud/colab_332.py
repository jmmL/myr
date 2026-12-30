#!/usr/bin/env python3
"""Exp 332's one L4 session (job 332-colab), driven from the Mac by the queue: --few-ops --sync-depth 2 against today's fastest
setup (325's with 331's --rounds 16), and the same with plain matrix attention in place of PyTorch's built-in one (run_332.py on the machine).

colab_331.py's way of working, files and safeguards, with its own ledger (organic/runs/332-colab/colab_units.json). At most
CAP = 1.8 units over every try; about 25 minutes, 1.2 units. The machine closes itself HARD_MIN minutes after it was asked
for, or 10 minutes after this Mac last spoke to it. Needs what colab_331.py needs, where that left it (organic/runs/331-colab/assets).
  python organic/cloud/colab_332.py check    # free, opens nothing
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_331 as c  # noqa: E402

k = c.k
c.LIMITS.update(CAP=1.8, OPERATING=1.72, HARD_MIN=34, NEED_MIN=29, ARMS_MIN=20)
_script = k.remote_script


def remote_script(to: Path):
    _script(to)
    text = to.read_text()
    for old, new in (('"organic/cloud/run_331.py"]', '"organic/cloud/run_332.py"]'),
                     ('"organic/runs/331-colab/out"', '"organic/runs/332-colab/out"')):
        if text.count(old) != 1:
            raise RuntimeError(f"colab_331.py's machine side has changed: {old!r} is not there once")
        text = text.replace(old, new)
    to.write_text(text)


k.BASE = k.ROOT / "organic/runs/332-colab"   # the assets stay in 331's folder
k.remote_script = c.remote_script = remote_script

if __name__ == "__main__":
    sys.exit(k.main())
