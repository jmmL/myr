#!/usr/bin/env python3
"""Exp 300's one L4 session (job 300-session, held), driven from the Mac by the queue: the profile and the test of
--compile together, on the setup to be used next (302 and 303 on), in place of jobs 300-profile and 300-compile.
colab_300p.py's wrapper of 300-colab's runner and closing safeguards, with run_300x.py on the machine.

About 31 minutes, 1.4 units, cap 1.9 in its own ledger (organic/runs/300-learner-ops/session/colab_units.json); the
other 300 tests' ledgers, 206's and the cap must fit in the 50 units approved for 206. Needs 206's box, its final
weights and 303's engine (organic/runs/303-avx512/box/engine303.tgz).
307's picking: EXTRA="--pick-rows 0.5 --pick-cap 20" (the flags go to every run).
  python organic/cloud/colab_300x.py check   # free, opens nothing
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_300p as b  # noqa: E402

m = b.m
LIMITS = dict(CAP=1.9, OPERATING=1.85, HARD_MIN=40, NEED_MIN=34, ARMS_MIN=22, UPLOAD_MIN=8,
              POLL_S=15, LOST_S=540)   # 300-colab gave a working machine up after three hung status calls; the machine still closes itself after 10 minutes without one


def configure():
    b.SCRIPT, b.OUTNAME, b.LIMITS, b.NEW_ENGINE = "run_300x.py", "session", LIMITS, True
    b.OTHERS = ("colab_units.json", "profile/colab_units.json", "compile/colab_units.json")
    b.ALSO = ("run_300p.py", "run_300c.py", "prof2_206.py", "check_compile_300.py")
    b.configure()


if __name__ == "__main__":
    configure()
    sys.exit(m.main())
