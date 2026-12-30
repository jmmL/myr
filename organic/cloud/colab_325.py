#!/usr/bin/env python3
"""Exp 325's one L4 session (job 325-profile), driven from the Mac by the queue: a profile of the fastest setup with
run_325.py on the machine. colab_300.py's runner and everything that closes the machine, unchanged.

At most CAP = 3 units over every try, its own ledger (organic/runs/325-profile/colab_units.json). About 45 minutes,
2.2 units. The machine closes itself HARD_MIN minutes after it was asked for, or 10 minutes after this Mac last spoke to
it (also if the Mac sleeps, dies or loses the network).

Needs on the Mac: organic/runs/325-profile/assets/ (p303.so.xz, p297.so.xz, libs.tar.xz, cards303.tar.xz,
cards297-extra.tar.xz), the two deck pools, and the networks in NETS below. No engine file or box from earlier runs.
  python organic/cloud/colab_325.py check    # free, opens nothing: files and the colab tool
  python organic/cloud/colab_325.py bundle F # free: writes the upload to F and says its size
"""
from __future__ import annotations

import hashlib
import io
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_300 as m  # noqa: E402

ROOT = m.ROOT
BASE = ROOT / "organic/runs/325-profile"
ASSETS = BASE / "assets"
NETS = {  # on the machine -> on the Mac, sha256 (nets/README.md on top/claude/nets-1223)
    "k2.pt": ("organic/runs/301-mh3-joint-more/K2/final.pt", "6eab72c74c057738ea8a3b21245dcc45b5ad6b42af480e7cd995758c5f337f86"),
    "a9.orgw": ("organic/runs/305-crown-206/final/net.orgw", "b44552489923048783a5e63c3952a776d78cd3587f1604ee00724f58016e791c"),
    "a9-open_rule.json": ("organic/runs/305-crown-206/final/open_rule_23bb195e9fd2.json",
                          "23bb195e9fd200e77f3e3ee35fac1669617b0db51c78d03869dbc31271348d06"),
    "a9-bottom_rule.json": ("organic/runs/200-mulligan/bottom_fit/bottom_rule.json",
                            "0193ebe86bd87ce5a85214f55aea9b4230cf39bbfe46e75ef0bce8d0f69bd68d"),
}
ASSET_FILES = ("p303.so.xz", "p297.so.xz", "libs.tar.xz", "cards303.tar.xz", "cards297-extra.tar.xz")
POOLS = ("gorge", "gorge-mh3")


def join():
    """A file over 25 MB travels to the Mac in parts (NAME.part00, ...): puts it together."""
    for name in ASSET_FILES:
        parts = sorted(ASSETS.glob(f"{name}.part*"))
        if parts and not (ASSETS / name).exists():
            (ASSETS / name).write_bytes(b"".join(p.read_bytes() for p in parts))


def problems():
    join()
    out = [f"missing organic/runs/325-profile/assets/{x}" for x in ASSET_FILES if not (ASSETS / x).exists()]
    sums = ASSETS / "SHA256SUMS"
    if sums.exists():
        for ln in sums.read_text().splitlines():
            h, name = ln.split()
            p = ASSETS / name
            if p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() != h:
                out.append(f"assets/{name} is not the file that was made (sha256)")
    else:
        out.append("missing assets/SHA256SUMS")
    for name, (path, h) in NETS.items():
        p = ROOT / path
        if not p.exists():
            out.append(f"missing {path}")
        elif not hashlib.sha256(p.read_bytes()).hexdigest().startswith(h[:60]):
            out.append(f"{path} is not {name} (sha256)")
    out += [f"missing draft-zero/data/{x}/pool.tsv" for x in POOLS if not (ROOT / f"draft-zero/data/{x}/pool.tsv").exists()]
    return out


def add_bytes(tf, name, data, mode=0o644):
    info = tarfile.TarInfo(name)
    info.size, info.mode = len(data), mode
    tf.addfile(info, io.BytesIO(data))


def make_box(box: Path):
    """The folder mtg-rl: code, both pools' train and eval decks, networks and cards."""
    import lzma
    with tarfile.open(box, "w:gz", compresslevel=4) as tf:
        code = [*sorted((ROOT / "organic").glob("*.py")), *sorted((ROOT / "organic/cloud").glob("*.py"))]
        for p in code:
            tf.add(p, arcname=f"mtg-rl/{p.relative_to(ROOT)}")
        for x in POOLS:
            base = ROOT / f"draft-zero/data/{x}"
            head, *rows = (base / "pool.tsv").read_text().splitlines()
            rows = [r for r in rows if r.split("\t")[1] in ("train", "eval")]
            add_bytes(tf, f"mtg-rl/draft-zero/data/{x}/pool.tsv", "\n".join([head, *rows, ""]).encode())
            for r in rows:
                d = base / "decks" / f"{r.split(chr(9))[0]}.json"
                add_bytes(tf, f"mtg-rl/draft-zero/data/{x}/decks/{d.name}", d.read_bytes())
        sealed = ROOT / "organic/runs/280-searched-anchors/crown_decks.tsv"
        if sealed.exists():
            tf.add(sealed, arcname=f"mtg-rl/{sealed.relative_to(ROOT)}")
        for name, (path, _) in NETS.items():
            add_bytes(tf, f"mtg-rl/nets/{name}", (ROOT / path).read_bytes())
        for name in ("p297.so.xz", "cards297-extra.tar.xz"):
            tf.add(ASSETS / name, arcname=f"mtg-rl/assets/{name}")
        with tarfile.open(ASSETS / "cards303.tar.xz") as c:
            for x in c.getmembers():
                if x.isfile():
                    add_bytes(tf, f"mtg-rl/gorge-organic/.cards/{x.name.removeprefix('./')}", c.extractfile(x).read())
    with tarfile.open(ASSETS / "libs.tar.xz") as t, lzma.open(ASSETS / "p303.so.xz") as f:
        libs = {x.name: t.extractfile(x).read() for x in t.getmembers() if x.isfile()}
        libs["liborganic.so"] = f.read()
    return libs


def bundle(tar: Path):
    box = tar.with_name("box325.tar.gz")
    libs = make_box(box)
    with tarfile.open(tar, "w:gz", compresslevel=1) as tf:
        tf.add(box, arcname="box.tar.gz")
        for name, data in libs.items():
            add_bytes(tf, f"libs/{name}", data, 0o755)
    box.unlink()


def remote_script(to: Path):
    """300's machine side, starting run_325.py and copying its tables, profiles and traces back."""
    _remote_script(to)
    text = to.read_text()
    for old, new in (('"organic/cloud/run_300.py"]', '"organic/cloud/run_325.py"]'),
                     ('OUTDIR = WORK / "organic/runs/300-learner-ops/colab"', 'OUTDIR = WORK / "organic/runs/325-profile/out"'),
                     ('p.suffix in (".json", ".jsonl", ".log")]',
                      'p.suffix in (".json", ".jsonl", ".log", ".csv", ".txt", ".pprof", ".trace", ".nsys-rep")\n'
                      '          and p.stat().st_size < 40e6]')):
        if text.count(old) != 1:
            raise RuntimeError(f"colab_300_remote.py has changed: {old!r} is not there once")
        text = text.replace(old, new)
    to.write_text(text)


_remote_script = m.remote_script


def configure():
    for k, v in dict(CAP=3.0, OPERATING=2.8, HARD_MIN=62, NEED_MIN=40, ARMS_MIN=28, UPLOAD_MIN=10, COPY_MIN=3,
                     POLL_S=30, LOST_S=540).items():
        setattr(m, k, v)
    m.OUT, m.TOTAL = BASE / "colab", 10**6   # its own cap; the 50 units of 206's work are not this run's
    m.NEEDS = [ASSETS / x for x in ASSET_FILES]
    m.BASE206 = BASE                         # where colab_300 looks for 206's ledger: here, this run's own
    m.remote_script, m.bundle = remote_script, bundle


def main():
    configure()
    missing = problems()
    if sys.argv[1:] == ["check"]:
        m.create_works()
        for x in missing:
            m.log(x)
        m.log("check: the colab tool is as expected" + ("" if missing else ", and every file is here"))
        return 1 if missing else 0
    if sys.argv[1:2] == ["bundle"]:
        bundle(Path(sys.argv[2]))
        m.log(f"upload: {Path(sys.argv[2]).stat().st_size / 1e6:.0f} MB")
        return 0
    if sys.argv[1:]:
        return m.main()   # says the arguments are unknown and opens nothing
    if missing:
        for x in missing:
            m.log(x)
        return 1
    out = BASE / "colab"
    if (out / "profile.json").exists():   # an earlier try's: set aside, or the two would mix
        aside = out.with_name(f"colab_{int((out / 'profile.json').stat().st_mtime)}")
        out.rename(aside)
        m.log(f"an earlier try's results are now in {aside.name}")
    return m.main()


if __name__ == "__main__":
    sys.exit(main())
