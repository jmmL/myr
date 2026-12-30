"""python organic/test_colab_333.py   (under a minute; no Colab): colab_333.py's whole path on 325's test's stand-in colab
tool and machine; then run_333.py's parts with nothing real started: the flags of every run, and that the timeline
database comes back in parts that join to the same bytes."""
import hashlib
import lzma
import os
import sys
import tarfile
import types
from pathlib import Path

ORG = Path(__file__).resolve().parent
sys.path.insert(0, str(ORG / "cloud"))
sys.path.insert(0, str(ORG))
import test_colab_325 as t  # noqa: E402
import colab_331  # noqa: E402
import colab_333  # noqa: E402

k = colab_333.k
RUN = r"""import json, os
from pathlib import Path
assert os.environ["MINUTES"] and Path("nets/k2.pt").read_text() == "k2.pt"
assert Path("assets/p331-trace.so.xz").exists() and Path("gorge-organic/.cards/a.json").exists()
assert Path(os.environ["ORGANIC_LIB"]).read_bytes() == b"x"
out = Path("organic/runs/333-l4trace/out"); (out / "selfplay").mkdir(parents=True, exist_ok=True)
for name in ("profile.json", "selfplay/a.trace", "perf.data"):
    (out / name).write_text(name)
(out / "state.json").write_text(json.dumps({"phase": "done", "done": 3, "failed": int(os.environ.get("FAIL_ARM") or 0), "skipped": 0}))
"""


def tree(root: Path):
    k.ROOT, k.BASE, k.ASSETS = root, root / "organic/runs/333-l4trace", root / "organic/runs/331-colab/assets"
    old, sums = root / "organic/runs/325-profile/assets", {}
    for d in (k.ASSETS, old, k.BASE):
        d.mkdir(parents=True)
    for name in colab_331.OWN:
        (k.ASSETS / name).write_bytes(lzma.compress(b"x"))
        sums[name] = (k.ASSETS / name).read_bytes()
    for name, member in (("libs.tar.xz", "libopenblas.so.0"), ("cards303.tar.xz", "./a.json")):
        with tarfile.open(old / name, "w:xz") as tf:
            t.add(tf, member, b"{}")
        sums[name] = (old / name).read_bytes()
    data = sums["cards303.tar.xz"]   # still in its parts, as on a Mac where 325 never joined them
    (old / "cards303.tar.xz.part00").write_bytes(data[:40])
    (old / "cards303.tar.xz.part01").write_bytes(data[40:])
    (old / "cards303.tar.xz").unlink()
    (k.ASSETS / "SHA256SUMS").write_text("".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in sums.items()))
    for name, (path, _) in list(k.NETS.items()):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(name)
        k.NETS[name] = (path, hashlib.sha256(name.encode()).hexdigest())
    for x in k.POOLS:
        d = root / "draft-zero/data" / x
        (d / "decks").mkdir(parents=True)
        (d / "pool.tsv").write_text("id\tsplit\nd1\ttrain\nd2\ttest\n")
        (d / "decks/d1.json").write_text("{}")
    (root / "organic/cloud").mkdir(parents=True, exist_ok=True)
    (root / "organic/env.py").write_text(t.t6.ENV.replace('== "x"', '.startswith(("x", "ORGANIC"))'))
    (root / "organic/cloud/run_333.py").write_text(RUN)


def parts():
    """main() with stand-ins: what runs, with which flags; keep_db's parts join back."""
    import json
    import lzma as z
    import tempfile
    os.environ["CORES_REEXEC"] = "1"
    import run_333 as m
    r = m.r
    cmd = " ".join(r.command(Path("x"), 9))
    for flag in ("--compile", "--embed-select", "--sdpa", "--rounds 16", "--few-ops", "--sync-depth 2") if r.DEVICE != "cpu" else ():
        assert flag in cmd, (flag, cmd)
    d = Path(tempfile.mkdtemp())
    (d / "db").write_bytes(os.urandom(2500))
    m.PART = 1000
    m.keep_db(d / "db", d / "out")
    got = sorted((d / "out").glob("timeline-db-*.bin"))
    assert json.loads((d / "out/db-parts.json").read_text()) == [p.name for p in got]
    assert len(got) > 1 and z.decompress(b"".join(p.read_bytes() for p in got)) == (d / "db").read_bytes()
    ran, state = [], {}
    r.OUT = d / "run"
    m.b.setup = lambda: ran.append("setup")
    r.machine, r.get_tools = lambda: {}, lambda: r.TOOLS.update(nsys="nsys") or {}
    r.save = lambda out, *a: state.update(out)
    r.trainer = lambda name, n, **kw: ran.append(name) or ({"update_s": 1, "error": "no pyspy", "counters_learn": {}} if kw.get("profile") else {"update_s": 1})
    r.timeline = lambda out, deadline: ran.append("train-timeline") or {"mb": 1}
    os.environ["MINUTES"] = "22"
    m.main()
    assert ran == ["setup", "train-plain", "train-timeline", "train-profiled"] and state["failed"] == 0, (ran, state)
    ran.clear()
    os.environ["MINUTES"] = "6"
    m.main()
    assert "train-profiled" not in ran or "train-timeline" not in ran
    print("PASS parts")


def database():
    """The wrapped copy: parts come one at a time after the usual copy; a failed one costs nothing else and is tried again."""
    import json
    import tempfile
    m = colab_325 = k.m
    out, asked, broken = Path(tempfile.mkdtemp()), [], ["timeline-db-01.bin"]
    (out / "train-timeline").mkdir()
    (out / "train-timeline/db-parts.json").write_text(json.dumps(["timeline-db-00.bin", "timeline-db-01.bin"]))

    def cli(*a, **kw):
        asked.append(Path(a[3]).name)
        if Path(a[3]).name in broken:
            raise RuntimeError("slow")
        Path(a[4]).write_text("x")
    keep = colab_333._fetch, m.c.cli, m.OUT
    colab_333._fetch, m.c.cli, m.OUT = (lambda s, tries=1: True), cli, out
    try:
        s = types.SimpleNamespace(name="s")
        assert m.fetch(s) is True and m.fetch is colab_333.fetch
        broken.clear()
        assert m.fetch(s) is True and m.fetch(s) is True
        assert asked == ["timeline-db-00.bin", "timeline-db-01.bin", "timeline-db-01.bin"], asked
        assert sorted(p.name for p in (out / "train-timeline").glob("*.bin")) == ["timeline-db-00.bin", "timeline-db-01.bin"]
    finally:
        colab_333._fetch, m.c.cli, m.OUT = keep
    print("PASS database")


def main():
    t.tree, real = tree, k._remote_script
    nets = dict(k.NETS)
    assert real

    def run(*a, **kw):
        k.NETS.clear()
        k.NETS.update(nets)
        return t.case(*a, **kw)

    assert not run("check: every file is here, nothing is opened", 0, argv=("check",))[1]
    assert not run("a missing library: nothing is opened", 1, remove="organic/runs/331-colab/assets/liborganic331.so.xz")[1]
    assert not run("the cap is used up: nothing is opened", 2, used=0.5)[1]
    out, ms = run("the whole path", 0)
    assert len(ms) == 1
    got = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
    assert got == ["profile.json", "run.log", "selfplay/a.trace", "state.json"], got
    run("a part fails: exit 1, what there is comes back", 1, fail=1)
    run("wrong GPU", "asked for L4", gpu="Tesla T4, 0, 0")
    parts()
    database()
    print("ok")


if __name__ == "__main__":
    main()
