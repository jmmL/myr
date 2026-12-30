#!/usr/bin/env python3
"""Exp 369's one L4 session, driven from a cloud session (or the Mac): the learning step timed with each untested speed-up
(run_369.py on the machine). colab_300.py's runner and everything that closes the machine, unchanged. No engine goes along.

Approved 27 Dec: L4 only, about 1.5 units. At most CAP units over every try, in this run's own ledger, which is
also copied to MIRROR. The machine closes itself HARD_MIN minutes after it was asked for, or 10 minutes after it was last spoken to.
Sign in first (colab_signin.py). Keep this program running to the end: it copies the results and closes the machine.
  python organic/cloud/colab_369.py check       # free, opens nothing: files and the colab tool
  python organic/cloud/colab_369.py bundle F    # free: writes the upload to F and says its size
  python organic/cloud/colab_369.py             # the session
Needs organic/runs/369-l4-learning-speedups/inputs/ with SHA256SUMS (arm_369.py says what is in it).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tarfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_300 as m  # noqa: E402

ROOT = m.ROOT
BASE = ROOT / "organic/runs/369-l4-learning-speedups"
INPUTS = BASE / "inputs"
FILES = ("rows.npz", "held.npz", "spec.pkl", "start.pt", "wide96.pt", "model_packed.py")
MIRROR = Path(os.environ.get("MIRROR", "shared/colab/369"))
LIMITS = dict(CAP=1.8, OPERATING=1.72, HARD_MIN=37, NEED_MIN=30, ARMS_MIN=20, UPLOAD_MIN=8, COPY_MIN=3, POLL_S=20, LOST_S=400, ALLOC_H=0.5)
FAR = "/content/x300/mtg-rl/organic/runs/369-l4-learning-speedups/out"
_script, _fetch = m.remote_script, m.fetch


def problems():
    sums = INPUTS / "SHA256SUMS"
    if not sums.exists():
        return [f"missing {sums.relative_to(ROOT)}"]
    want = {name: h for h, name in (ln.split() for ln in sums.read_text().splitlines())}
    return [f"inputs/{x} is missing or is not the file that was made" for x in FILES
            if not (INPUTS / x).exists() or hashlib.sha256((INPUTS / x).read_bytes()).hexdigest() != want.get(x)]


def bundle(tar: Path):
    box = tar.with_name("box369.tar.gz")
    with tarfile.open(box, "w:gz", compresslevel=6) as tf:
        for p in [*sorted((ROOT / "organic").glob("*.py")), *(ROOT / f"organic/cloud/{x}_369.py" for x in ("run", "arm", "answers"))]:
            tf.add(p, arcname=f"mtg-rl/{p.relative_to(ROOT)}")
        for x in FILES:
            tf.add((INPUTS / x).resolve(), arcname=f"mtg-rl/inputs369/{x}")
    with tarfile.open(tar, "w") as tf:
        tf.add(box, arcname="box.tar.gz")
    box.unlink()


def remote_script(to: Path):
    """300's machine side, starting run_369.py; the check before it needs the card only, not the engine."""
    _script(to)
    text = to.read_text()
    for old, new in (('"organic/cloud/run_300.py"]', '"organic/cloud/run_369.py"]'),
                     ('OUTDIR = WORK / "organic/runs/300-learner-ops/colab"', 'OUTDIR = WORK / "organic/runs/369-l4-learning-speedups/out"'),
                     ('fresh(ENGINE_CHECK, WORK)\n    if not ok:\n        return out(ok=False, why=f"the trainer\'s environment doesn\'t work: {said}")\n    OUTDIR',
                      'fresh(GPU_CHECK, WORK)\n    if not ok:\n        return out(ok=False, why=f"the trainer\'s environment doesn\'t work: {said}")\n    OUTDIR'),
                     ('with open(OUTDIR / "run.log", "a") as log:', 'with open(TOP / "run.log", "a") as log:'),   # run_369.py clears OUTDIR
                     ('env = dict(trainer_env(), MINUTES=os.environ["MINUTES"])', 'env = dict(trainer_env(), MINUTES=os.environ["MINUTES"], RUN_LOG=str(TOP / "run.log"))'),
                     ('(OUTDIR / "run.log").read_text()', '(TOP / "run.log").read_text()'),
                     ('p.suffix in (".json", ".jsonl", ".log")]', 'p.suffix in (".json", ".jsonl", ".log", ".csv", ".txt")]')):
        if text.count(old) != 1:
            raise RuntimeError(f"colab_300_remote.py has changed: {old!r} is not there once")
        text = text.replace(old, new)
    to.write_text(text)


def fetch(s, tries=1):
    """The usual copy, then the trace's parts one at a time: a slow or failed download of them costs nothing else."""
    ok = _fetch(s, tries)
    here, end = m.OUT / "trace", time.time() + 240   # the machine closes itself after 600 s without a status call
    if ok and (here / "parts.json").exists():
        for name in json.loads((here / "parts.json").read_text()):
            if (here / name).exists():
                continue
            if m.units_over() or time.time() > end:
                break
            try:
                m.c.cli("download", "-s", s.name, f"{FAR}/trace/{name}", str(here / f"{name}.tmp"), timeout=90)
                (here / f"{name}.tmp").replace(here / name)
            except Exception as ex:   # noqa: BLE001
                m.log(f"copy of {name}: {str(ex)[-200:]}")
                break
    return ok


class Units(m.Units):
    """The ledger, with a copy that outlives this container."""

    def save(self):
        super().save()
        try:
            MIRROR.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(m.c.LEDGER, MIRROR / "colab_units.json")
        except OSError as ex:   # never in the way of closing a machine
            m.log(f"mirror: {ex}")


def configure():
    for k, v in LIMITS.items():
        setattr(m, k, v)
    m.OUT, m.TOTAL, m.BASE206 = BASE / "colab", 10**6, BASE   # its own cap and ledger; 206's 50 units are not this run's
    m.NEEDS = [INPUTS / x for x in FILES]
    m.remote_script, m.bundle, m.fetch, m.Units = remote_script, bundle, fetch, Units


def main():
    configure()
    missing = problems()
    if sys.argv[1:2] == ["bundle"] and not missing:
        bundle(Path(sys.argv[2]))
        m.log(f"upload: {Path(sys.argv[2]).stat().st_size / 1e6:.0f} MB")
        return 0
    if sys.argv[1:] == ["check"]:
        m.create_works()
    for x in missing:
        m.log(x)
    if missing or sys.argv[1:]:
        m.log(f"check: {'not ready' if missing else 'the colab tool is as expected and every file is here'}")
        return int(bool(missing) or sys.argv[1:] != ["check"])
    ledger, copy = BASE / "colab_units.json", MIRROR / "colab_units.json"
    if copy.exists() and not ledger.exists():   # an earlier container's try counts too
        BASE.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(copy, ledger)
    if (m.OUT / "state.json").exists():   # an earlier try's results: set aside
        m.OUT.rename(m.OUT.with_name(f"colab_{int(time.time())}"))
    return m.main()


if __name__ == "__main__":
    sys.exit(main())
