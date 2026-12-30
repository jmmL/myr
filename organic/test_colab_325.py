"""python organic/test_colab_325.py   (under a minute; no Colab): colab_325.py's whole path on test_colab_300.py's
stand-in colab tool and machine, with the real remote script and a stand-in run_325.py. The closing of machines is
colab_300.py's and is tested there; this covers what 325 changes: the files it needs, the upload, the script it starts,
what is copied back, and the unit cap."""
import hashlib
import http.server
import io
import json
import lzma
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

ORG = Path(__file__).resolve().parent
sys.path.insert(0, str(ORG))
sys.path.insert(0, str(ORG / "cloud"))
import test_colab_300 as t3  # noqa: E402
import test_colab_206 as t6  # noqa: E402
import colab_325 as k  # noqa: E402

m, c = k.m, k.m.c
REAL = {x: getattr(m, x) for x in ("remote_script", "bundle")}

# The machine side's stand-in: says what run_325.py says, and leaves one file of each kind that must come back.
RUN = r"""import json, os, sys, time
from pathlib import Path
import torch
assert os.environ["MINUTES"] and Path("nets/k2.pt").read_text() == "k2.pt"
assert Path("assets/p297.so.xz").exists() and Path("gorge-organic/.cards/a.json").exists()
assert Path(os.environ["ORGANIC_LIB"]).read_bytes() == b"x"
out = Path("organic/runs/325-profile/out"); (out / "search-fdn").mkdir(parents=True, exist_ok=True)
for name in ("profile.json", "search-fdn/a.txt", "search-fdn/cpu.pprof", "search-fdn/x.trace", "gpu.csv", "perf.data"):
    (out / name).write_text(name)
(out / "state.json").write_text(json.dumps({"phase": "done", "done": 3, "failed": int(os.environ.get("FAIL_ARM") or 0), "skipped": 0}))
"""


def add(tf, name, data):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tf.addfile(info, io.BytesIO(data))


def tree(root: Path):
    """The files the Mac must have, in miniature."""
    k.ROOT, k.BASE, k.ASSETS = root, root / "organic/runs/325-profile", root / "organic/runs/325-profile/assets"
    k.ASSETS.mkdir(parents=True)
    for name in ("p303.so.xz", "p297.so.xz"):
        (k.ASSETS / name).write_bytes(lzma.compress(b"x"))
    for name, member in (("libs.tar.xz", "libopenblas.so.0"), ("cards303.tar.xz", "./a.json"), ("cards297-extra.tar.xz", "b.json")):
        with tarfile.open(k.ASSETS / name, "w:xz") as tf:
            add(tf, member, b"{}")
    # one asset travels in parts, as the big ones do
    big = (k.ASSETS / "cards303.tar.xz")
    data = big.read_bytes()
    big.with_name(big.name + ".part00").write_bytes(data[:40])
    big.with_name(big.name + ".part01").write_bytes(data[40:])
    big.unlink()
    (k.ASSETS / "SHA256SUMS").write_text("".join(f"{hashlib.sha256((k.ASSETS / x).read_bytes() if x != big.name else data).hexdigest()}  {x}\n"
                                                 for x in k.ASSET_FILES))
    for name, (path, _) in list(k.NETS.items()):
        p = root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name)
        k.NETS[name] = (path, hashlib.sha256(name.encode()).hexdigest())
    for x in k.POOLS:
        d = root / "draft-zero/data" / x
        (d / "decks").mkdir(parents=True)
        (d / "pool.tsv").write_text("id\tsplit\nd1\ttrain\nd2\ttest\n")
        (d / "decks/d1.json").write_text("{}")
    (root / "organic/cloud").mkdir(parents=True, exist_ok=True)
    (root / "organic/env.py").write_text(t6.ENV.replace('== "x"', '.startswith(("x", "ORGANIC"))'))
    (root / "organic/cloud/run_325.py").write_text(RUN)


@t6.ending
def case(name, want, argv=(), gpu="Tesla L4, 90, 5000", used=0.0, remove=None, fail=None):
    w = Path(tempfile.mkdtemp())
    srv = http.server.HTTPServer(("127.0.0.1", 0), t3.Management)
    srv.box = w
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    t6.OPEN.append((srv, w))
    (w / "plan.json").write_text(json.dumps(dict(addr=f"127.0.0.1:{srv.server_port}", rate=2.73, per_s=0.001, new=["ok"],
                                                 other_too=False, upload_s=0, bad_downloads=[])))
    (w / "machines.json").write_text("[]")
    pkg = w / "pkg/colab_cli"
    for f, text in (("fake/torch.py", t6.TORCH), ("pkg/colab_cli/__init__.py", ""), ("pkg/colab_cli/commands/__init__.py", ""),
                    ("pkg/colab_cli/cli.py", t3.MAIN % dict(w=str(w))), ("pkg/colab_cli/client.py", t3.CLIENT.replace("POST", '"POST"')),
                    ("pkg/colab_cli/commands/session.py", t3.SESSION % "uuid.uuid4()")):
        (w / f).parent.mkdir(parents=True, exist_ok=True)
        (w / f).write_text(text)
    for f, text in (("colab", f"#!{sys.executable}\nfrom colab_cli.cli import main\nmain()\n"), ("nvidia-smi", f"#!/bin/sh\necho '{gpu}'\n")):
        (w / f).write_text(text)
        (w / f).chmod(0o755)
    os.environ["PYTHONPATH"] = str(pkg.parent)
    os.environ.pop("FAIL_ARM", None)
    if fail is not None:
        os.environ["FAIL_ARM"] = str(fail)
    c.COLAB, c.UP_WAIT_S = str(w / "colab"), 0.1
    c.CLOSE_WAIT_S, c.CLOSE_MAX_S, c.CLOSE_H = 0.1, 0.3, 24
    for x, v in REAL.items():
        setattr(m, x, v)
    k._remote_script = REAL["remote_script"]
    m.ROOT = m.TREE = w / "tree"
    tree(w / "tree")
    if used:
        (k.BASE / "colab_units.json").write_text(json.dumps({"used": used, "used_before": used, "sessions": []}))
    if remove:
        (k.ROOT / remove).unlink()
    configure = k.configure

    def fast():
        configure()
        for x, v in dict(POLL_S=0.5, GUARD_S=20, LOST_S=4, RETRY_S=1, CHECK_S=0.2, LATE_S=1).items():
            setattr(m, x, v)
    k.configure = fast
    old, sys.argv = sys.argv, ["colab_325.py", *argv]
    try:
        code = k.main()
    except (RuntimeError, SystemExit) as ex:
        code = str(ex)
    finally:
        sys.argv, k.configure = old, configure
    time.sleep(0.5)
    srv.shutdown()
    subprocess.run(["pkill", "-f", str(w / "content/x300/contact")])
    assert (code == want if isinstance(want, int) else want in str(code)), (name, code)
    machines = json.loads((w / "machines.json").read_text())
    assert all(x["end"] for x in machines), f"{name}: the machine is still open"
    print(f"PASS {name}", flush=True)
    return k.BASE / "colab", machines


def main():
    nets = dict(k.NETS)

    def run(*a, **kw):
        k.NETS.clear()
        k.NETS.update(nets)
        return case(*a, **kw)

    _, ms = run("check: every file is here, nothing is opened", 0, argv=("check",))
    assert not ms
    _, ms = run("a missing network: nothing is opened", 1, remove=nets["k2.pt"][0])
    assert not ms
    _, ms = run("unknown arguments: nothing is opened", 1, argv=("chekc",))
    assert not ms
    _, ms = run("the cap is used up: nothing is opened", 2, used=2.5)
    assert not ms
    out, ms = run("the whole path", 0)
    assert len(ms) == 1
    got = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
    assert got == ["gpu.csv", "profile.json", "run.log", "search-fdn/a.txt", "search-fdn/cpu.pprof", "search-fdn/x.trace",
                   "state.json"], got
    run("a part fails: exit 1, what there is comes back", 1, fail=1)
    run("wrong GPU", "asked for L4", gpu="Tesla T4, 0, 0")
    print("ok")


if __name__ == "__main__":
    main()
