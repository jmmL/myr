#!/usr/bin/env python3
"""Exp 300's L4 test of --compile (job 300-compile, held), driven from the Mac by the queue: colab_300p.py's wrapper of
300-colab's runner and closing safeguards, with run_300c.py on the machine.

About 22 minutes, 1.0 units, cap 1.5 in its own ledger (organic/runs/300-learner-ops/compile/colab_units.json); 206's,
300-colab's and the follow-up's ledgers plus the cap must fit in the 50 units approved for 206.
EXTRA adds trainer flags to both arms (run_300c.py), e.g. EXTRA="--pick-rows 0.5 --pick-cap 20".
  python organic/cloud/colab_300c.py check   # free, opens nothing
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_300p as b  # noqa: E402

m = b.m
LIMITS = dict(CAP=1.5, OPERATING=1.45, HARD_MIN=32, NEED_MIN=25, ARMS_MIN=16, UPLOAD_MIN=8)


def configure():
    b.SCRIPT, b.OUTNAME, b.LIMITS = "run_300c.py", "compile", LIMITS
    b.OTHERS = ("colab_units.json", "profile/colab_units.json", "session/colab_units.json")
    b.ALSO = ("check_compile_300.py",)
    b.configure()


if __name__ == "__main__":
    configure()
    sys.exit(m.main())
