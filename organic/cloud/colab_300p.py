#!/usr/bin/env python3
"""Exp 300's L4 follow-up (job 300-profile, held), driven from the Mac by the queue: colab_300.py's runner and everything
that closes the machine, unchanged, with run_300p.py on the machine instead of run_300.py.

colab_300c.py reuses this wrapper (SCRIPT, OUTNAME, OTHERS).
At most CAP = 1.5 units, its own ledger (organic/runs/300-learner-ops/profile/colab_units.json). 206's and 300-colab's
ledgers plus CAP must fit in the 50 units approved for 206. The machine closes itself HARD_MIN minutes after the request.
It uses 206's box and libraries as the live run does (no 303 engine) and 206's final weights.
  python organic/cloud/colab_300p.py check   # free, opens nothing
"""
from __future__ import annotations

import io
import json
import os
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_300 as m  # noqa: E402

HERE = m.HERE
LIMITS = dict(CAP=1.5, OPERATING=1.45, HARD_MIN=32, NEED_MIN=30, ARMS_MIN=18, UPLOAD_MIN=8)
_remote_script = m.remote_script
SCRIPT, OUTNAME = "run_300p.py", "profile"   # colab_300c.py and colab_300x.py set their own
ALSO, NEW_ENGINE = ("prof2_206.py",), False   # more files of organic/cloud; 303's engine instead of the box's
OTHERS = ("colab_units.json", "compile/colab_units.json", "session/colab_units.json")   # other ledgers whose units count against 206's 50


def remote_script(to: Path):
    """300-colab's machine side, starting SCRIPT and copying its tables (and a small enough timeline) back."""
    _remote_script(to)
    text = to.read_text()
    for old, new in (('"organic/cloud/run_300.py"]', f'"organic/cloud/{SCRIPT}"]'),
                     ("env = dict(trainer_env(), MINUTES=os.environ[\"MINUTES\"])",
                      f"env = dict(trainer_env(), MINUTES=os.environ[\"MINUTES\"], EXTRA={os.environ.get('EXTRA', '')!r})"),
                     ('p.suffix in (".json", ".jsonl", ".log")]',
                      'p.suffix in (".json", ".jsonl", ".log", ".csv", ".txt")\n'
                      '          or p.name == "timeline.nsys-rep" and (OUTDIR / "send_timeline").exists()]')):
        if text.count(old) != 1:
            raise RuntimeError(f"colab_300_remote.py has changed: {old!r} is not there once")
        text = text.replace(old, new)
    to.write_text(text)


def bundle(tar: Path):
    with tarfile.open(tar, "w:gz", compresslevel=6) as tf:
        tf.add(m.BASE206 / "box/box.tar.gz", arcname="box.tar.gz")
        for p in sorted((m.BASE206 / "box/libs").iterdir()):
            if p.name != "liborganic-torch.so" and not (NEW_ENGINE and p.name == "liborganic.so"):
                tf.add(p, arcname=f"libs/{p.name}")
        if NEW_ENGINE:
            with tarfile.open(m.ENGINE) as e:
                data = e.extractfile("base/libs/liborganic.so").read()
            for switch in (b"ORGANIC_LEANROW", b"ORGANIC_AVX512"):
                if switch not in data:
                    raise RuntimeError(f"{m.ENGINE} has no {switch.decode()}")
            info = tarfile.TarInfo("libs/liborganic.so")
            info.size, info.mode = len(data), 0o755
            tf.addfile(info, io.BytesIO(data))
        cloud = m.TREE / "organic/cloud"
        for p in [*sorted((m.TREE / "organic").glob("*.py")), cloud / "run_300.py", cloud / SCRIPT,
                  *(cloud / x for x in ALSO)]:
            tf.add(p, arcname=f"new/{p.relative_to(m.TREE)}")
        tf.add(m.BASE206 / "run/latest.pt", arcname="new/organic/runs/206-long-horizon/run/latest.pt")


def configure():
    for k, v in LIMITS.items():
        setattr(m, k, v)
    m.OUT = m.ROOT / f"organic/runs/300-learner-ops/{OUTNAME}/colab"
    # without NEW_ENGINE only checked for being there: the box's own library is used
    m.ENGINE = m.ROOT / "organic/runs/303-avx512/box/engine303.tgz" if NEW_ENGINE else m.BASE206 / "box/libs/liborganic.so"
    m.remote_script, m.bundle = remote_script, bundle
    # the other 300 tests' units count against 206's 50 too
    others = [m.ROOT / "organic/runs/300-learner-ops" / x for x in OTHERS]
    m.TOTAL = 50.0 - sum(json.loads(x.read_text())["used"] for x in others if x.exists())


if __name__ == "__main__":
    configure()
    sys.exit(m.main())
