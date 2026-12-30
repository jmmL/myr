#!/usr/bin/env python3
"""Exp 331's one L4 session (job 331-colab), driven from the Mac by the queue: --rounds 16 against 1, with 10 and with all
12 processor threads for the games (run_331.py on the machine). colab_325.py's way of working, and colab_300.py's runner
and everything that closes the machine, unchanged.

At most CAP = 1.8 units over every try, its own ledger (organic/runs/331-colab/colab_units.json). About 27 minutes, 1.2
units. The machine closes itself HARD_MIN minutes after it was asked for, or 10 minutes after this Mac last spoke to it.

Needs on the Mac: organic/runs/331-colab/assets/ (liborganic331.so.xz, p331-trace.so.xz, SHA256SUMS), 325's assets
(libs.tar.xz, cards303.tar.xz: used where they are), the two deck pools, and 301's final network.
  python organic/cloud/colab_331.py check    # free, opens nothing: files and the colab tool
  python organic/cloud/colab_331.py bundle F # free: writes the upload to F and says its size
"""
from __future__ import annotations

import lzma
import shutil
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_325 as k  # noqa: E402

m = k.m
OWN, SHARED = ("liborganic331.so.xz", "p331-trace.so.xz"), ("libs.tar.xz", "cards303.tar.xz")
LIMITS = dict(CAP=1.8, OPERATING=1.72, HARD_MIN=31, NEED_MIN=27, ARMS_MIN=18, UPLOAD_MIN=8, COPY_MIN=2, POLL_S=30, LOST_S=400)
_join, _script, _problems = k.join, k.remote_script, k.problems


def join():
    """The two files 325 brought are taken from its folder (put together from their parts there if need be)."""
    own, old = k.ASSETS, k.ROOT / "organic/runs/325-profile/assets"
    k.ASSETS = old
    try:
        _join()
    finally:
        k.ASSETS = own
    for name in SHARED:
        if own.exists() and not (own / name).exists() and (old / name).exists():
            shutil.copyfile(old / name, own / name)


def problems():
    return [x.replace("organic/runs/325-profile/assets", "organic/runs/331-colab/assets") for x in _problems()]


def make_box(box: Path):
    """The folder mtg-rl: code, both pools' train and eval decks, the network, the cards and the library with Go's trace."""
    with tarfile.open(box, "w:gz", compresslevel=4) as tf:
        for p in [*sorted((k.ROOT / "organic").glob("*.py")), *sorted((k.ROOT / "organic/cloud").glob("*.py"))]:
            tf.add(p, arcname=f"mtg-rl/{p.relative_to(k.ROOT)}")
        for x in k.POOLS:
            base = k.ROOT / f"draft-zero/data/{x}"
            head, *rows = (base / "pool.tsv").read_text().splitlines()
            rows = [r for r in rows if r.split("\t")[1] in ("train", "eval")]
            k.add_bytes(tf, f"mtg-rl/draft-zero/data/{x}/pool.tsv", "\n".join([head, *rows, ""]).encode())
            for r in rows:
                d = base / "decks" / f"{r.split(chr(9))[0]}.json"
                k.add_bytes(tf, f"mtg-rl/draft-zero/data/{x}/decks/{d.name}", d.read_bytes())
        for name, (path, _) in k.NETS.items():
            k.add_bytes(tf, f"mtg-rl/nets/{name}", (k.ROOT / path).read_bytes())
        tf.add(k.ASSETS / "p331-trace.so.xz", arcname="mtg-rl/assets/p331-trace.so.xz")
        with tarfile.open(k.ASSETS / "cards303.tar.xz") as c:
            for x in c.getmembers():
                if x.isfile():
                    k.add_bytes(tf, f"mtg-rl/gorge-organic/.cards/{x.name.removeprefix('./')}", c.extractfile(x).read())
    with tarfile.open(k.ASSETS / "libs.tar.xz") as t, lzma.open(k.ASSETS / "liborganic331.so.xz") as f:
        return {**{x.name: t.extractfile(x).read() for x in t.getmembers() if x.isfile()}, "liborganic.so": f.read()}


def remote_script(to: Path):
    _script(to)
    text = to.read_text()
    for old, new in (('"organic/cloud/run_325.py"]', '"organic/cloud/run_331.py"]'),
                     ('"organic/runs/325-profile/out"', '"organic/runs/331-colab/out"')):
        if text.count(old) != 1:
            raise RuntimeError(f"colab_325.py's machine side has changed: {old!r} is not there once")
        text = text.replace(old, new)
    to.write_text(text)


def configure():
    for x, v in LIMITS.items():
        setattr(m, x, v)
    m.OUT, m.TOTAL = k.BASE / "colab", 10**6   # its own cap; the 50 units of 206's work are not this run's
    m.NEEDS = [k.ASSETS / x for x in k.ASSET_FILES]
    m.BASE206 = k.BASE                         # where colab_300 looks for 206's ledger: here, this run's own
    m.remote_script, m.bundle = remote_script, k.bundle


k.BASE = k.ROOT / "organic/runs/331-colab"
k.ASSETS, k.ASSET_FILES = k.BASE / "assets", (*OWN, *SHARED)
k.NETS = {"k2.pt": k.NETS["k2.pt"]}
k.join, k.problems, k.make_box = join, problems, make_box
k.remote_script, k.configure = remote_script, configure

if __name__ == "__main__":
    sys.exit(k.main())
