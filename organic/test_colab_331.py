"""python organic/test_colab_331.py   (under a minute; no Colab): colab_331.py's whole path on 325's test's stand-in colab
tool and machine: the files it needs (two of them taken from 325's folder), the upload, the script that is started, what
comes back, the unit cap, and that no machine stays open. Then run_331.py's verdict on made-up numbers."""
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

k = t.k
RUN = r"""import json, os
from pathlib import Path
assert os.environ["MINUTES"] and Path("nets/k2.pt").read_text() == "k2.pt"
assert Path("assets/p331-trace.so.xz").exists() and Path("gorge-organic/.cards/a.json").exists()
assert Path(os.environ["ORGANIC_LIB"]).read_bytes() == b"x"
out = Path("organic/runs/331-colab/out"); (out / "selfplay").mkdir(parents=True, exist_ok=True)
for name in ("profile.json", "selfplay/a.trace", "perf.data"):
    (out / name).write_text(name)
(out / "state.json").write_text(json.dumps({"phase": "done", "done": 3, "failed": int(os.environ.get("FAIL_ARM") or 0), "skipped": 0}))
"""


def tree(root: Path):
    k.ROOT, k.BASE, k.ASSETS = root, root / "organic/runs/331-colab", root / "organic/runs/331-colab/assets"
    old, sums = root / "organic/runs/325-profile/assets", {}
    for d in (k.ASSETS, old):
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
    (root / "organic/cloud/run_331.py").write_text(RUN)


def verdicts():
    os.environ["CORES_REEXEC"] = "1"
    import run_331
    run = lambda arm, s, **x: {"arm": arm, "update_s": s, "rows": 100, "entropy": 1, "v_loss": 1, "kl": 1, "clip": 1, **x}   # noqa: E731
    sp = {f"{a}_1": {"hash": "h", "rows_a_second": 1} for a in run_331.ARMS}
    two = {"selfplay": sp, "train-a": run("k1", 13.0), "train-b": run("k1", 13.4), "train-c": run("k16", 12.0), "train-d": run("k16", 12.0),
           "train-e": run("k16-all", 12.0, entropy=1.06), "train-f": run("k16-all", 12.0, entropy=1.06), "train-g": {"error": "x"}}
    v = run_331.verdict(two)
    assert v["k16"]["times_as_fast"] == 1.1 and v["k16"]["keep"] is True and v["k16-all"]["keep"] is False, v
    assert v["k16"]["runs"] == v["k16"]["runs_k1"] == 2, v
    for gone in ("train-b", "train-d"):   # one run on either side: the ratio is given, but no verdict
        v = run_331.verdict({n: p for n, p in two.items() if n != gone})
        assert v["k16"]["times_as_fast"] > 1 and "not judged" in v["k16"]["keep"], v
    sp["k16_1"]["hash"] = "other"
    v = run_331.verdict(two)
    assert not v["same_rows"] and v["k16"]["keep"] is False, v
    assert "k16" not in run_331.verdict({"train-c": run("k16", 12.0)})
    print("PASS verdict")


def messages():
    said = k.problems()   # nothing of 331's is in this container
    assert any("331-colab/assets" in x for x in said) and not any("325-profile" in x for x in said), said
    print("PASS a missing file is named where it belongs")


def main():
    if not k.ASSETS.exists():
        messages()
    t.tree, real = tree, k._remote_script
    nets = dict(k.NETS)
    assert isinstance(colab_331.LIMITS, dict) and isinstance(k, types.ModuleType) and real

    def run(*a, **kw):
        k.NETS.clear()
        k.NETS.update(nets)
        return t.case(*a, **kw)

    assert not run("check: every file is here, nothing is opened", 0, argv=("check",))[1]
    assert not run("a missing network: nothing is opened", 1, remove=nets["k2.pt"][0])[1]
    assert not run("a missing library: nothing is opened", 1, remove="organic/runs/331-colab/assets/liborganic331.so.xz")[1]
    assert not run("unknown arguments: nothing is opened", 1, argv=("chekc",))[1]
    assert not run("the cap is used up: nothing is opened", 2, used=0.7)[1]
    out, ms = run("the whole path", 0)
    assert len(ms) == 1
    got = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
    assert got == ["profile.json", "run.log", "selfplay/a.trace", "state.json"], got
    run("a part fails: exit 1, what there is comes back", 1, fail=1)
    run("wrong GPU", "asked for L4", gpu="Tesla T4, 0, 0")
    verdicts()
    print("ok")


if __name__ == "__main__":
    main()
