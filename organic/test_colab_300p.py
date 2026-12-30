"""python organic/test_colab_300p.py   (about a minute; no Colab, no GPU): the follow-up's whole path, colab_300p.py on
test_colab_300.py's stand-in colab tool and machine, with the real run_300p.py, run_300.py and prof2_206.py over a
stand-in trainer and a stand-in nsys. The closing safeguards are colab_300.py's own, checked by test_colab_300.py."""
import http.server
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

ORG = Path(__file__).resolve().parent
sys.path.insert(0, str(ORG / "cloud"))
sys.path.insert(0, str(ORG))
import colab_300p as mp  # noqa: E402
import test_colab_206 as t6  # noqa: E402
import test_colab_300 as t3  # noqa: E402

m, c = mp.m, mp.m.c
TRAIN = r"""import json, os, sys, time
from pathlib import Path
a = sys.argv
get = lambda k: [a[i + 1] for i, x in enumerate(a) if x == k][-1]
run = Path(get("--run")); run.mkdir(parents=True, exist_ok=True)
assert Path(get("--init")).read_text() == "weights with optimizer state"
assert (os.environ["ORGANIC_LEANROW"], os.environ["ORGANIC_AVX512"], os.environ["PLAY_NICE"]) == ("0", "0", "0")
assert "--embed-select" not in a
if os.environ.get("FAIL_ARM") == run.name: sys.exit("broken")
sec = 1.0 if get("--len-chunks") == "4" else 1.25
with open(run / "log.jsonl", "w") as f:
    for u in range(int(get("--updates"))):
        time.sleep(.3)
        f.write(json.dumps({"update": u, "wall_h": u * sec / 3600, "train_s": .25, "wait_s": .05, "rows": 300000,
                            "entropy": 0.25, "sched": {}, "build": {}}) + "\n"); f.flush()
"""
NSYS = r"""#!%(py)s
import sqlite3, subprocess, sys, time
from pathlib import Path
a = sys.argv[1:]
out = next((x.split("=", 1)[1] for x in a if x.startswith("--output=")), None)
if a[0] == "profile":
    if "--capture-range=cudaProfilerApi" in a:   # the timeline: the recording and the range's end, no trainer
        Path(out).write_text("timeline")
        (Path(out).parent / "capture.ended").touch()
        sys.exit(137)
    prog = a[next(i for i, x in enumerate(a) if x == sys.argv[0] or x.endswith("python") or "/python" in x):]
    start = time.time_ns()
    subprocess.run(prog, check=True)
    Path(out).write_text(str(start))
elif a[0] == "export":
    rep = Path(a[-1]).read_text()
    if rep == "timeline": sys.exit("no timeline in the stand-in")
    Path(out).unlink(missing_ok=True)
    db = sqlite3.connect(out)
    db.execute("CREATE TABLE TARGET_INFO_SESSION_START_TIME (utcEpochNs)")
    db.execute("INSERT INTO TARGET_INFO_SESSION_START_TIME VALUES (?)", (int(rep),))
    db.execute("CREATE TABLE TARGET_INFO_GPU_METRICS (typeId, metricId, metricName)")
    db.execute("INSERT INTO TARGET_INFO_GPU_METRICS VALUES (1, 1, 'GR Active [Throughput %%]')")
    db.execute("CREATE TABLE GPU_METRICS (typeId, metricId, value, timestamp)")
    db.executemany("INSERT INTO GPU_METRICS VALUES (1, 1, 60, ?)", [(i * 10_000_000,) for i in range(2000)])
    db.commit()
"""


SCRIPTS, ENGINE = ("prof2_206.py",), None   # more files of organic/cloud in the tree; 303's engine's contents
CHECK = "import os, sys; sys.exit(int(os.environ.get('FAIL_CHECK', '0')))"


def case(name, want, gpu="Tesla L4, 90, 5000", spent=40.0, other_spent=0.0, compile_spent=0.0, fail=None, minutes_needed=0.0, out="profile",
         script="run_300p.py", result="profile.json", conf=None, **limits):
    conf = conf or mp.configure
    if conf is mp.configure:
        mp.SCRIPT, mp.OUTNAME, mp.ALSO, mp.NEW_ENGINE = "run_300p.py", "profile", ("prof2_206.py",), False
    w = Path(tempfile.mkdtemp())
    srv = http.server.HTTPServer(("127.0.0.1", 0), t3.Management)
    srv.box = w
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    (w / "plan.json").write_text(json.dumps(dict(addr=f"127.0.0.1:{srv.server_port}", rate=2.73, per_s=0.001, new=["ok"],
                                                 other_too=False, upload_s=0, bad_downloads=[])))
    (w / "machines.json").write_text("[]")
    pkg = w / "pkg/colab_cli"
    for f, text in (("fake/torch.py", t6.TORCH), ("pkg/colab_cli/__init__.py", ""), ("pkg/colab_cli/commands/__init__.py", ""),
                    ("pkg/colab_cli/cli.py", t3.MAIN % dict(w=str(w))), ("pkg/colab_cli/client.py", t3.CLIENT.replace("POST", '"POST"')),
                    ("pkg/colab_cli/commands/session.py", t3.SESSION % "uuid.uuid4()")):
        (w / f).parent.mkdir(parents=True, exist_ok=True)
        (w / f).write_text(text)
    for f, text in (("colab", f"#!{sys.executable}\nfrom colab_cli.cli import main\nmain()\n"),
                    ("nvidia-smi", f"#!/bin/sh\necho '{gpu}'\n"), ("nsys", NSYS % dict(py=sys.executable))):
        (w / f).write_text(text)
        (w / f).chmod(0o755)
    os.environ.update(PYTHONPATH=str(pkg.parent), PROF2_NSYS=str(w / "nsys"), NEED_SCALE=str(minutes_needed))
    os.environ.pop("FAIL_ARM", None)
    if fail:
        os.environ["FAIL_ARM"] = fail
    c.COLAB = str(w / "colab")
    m.ROOT = w / "tree"
    m.BASE206, m.TREE = m.ROOT / "206", m.ROOT
    mp.LIMITS = dict(mp.LIMITS, **limits)
    conf()
    for k, v in dict(POLL_S=0.5, GUARD_S=20, LOST_S=4, RETRY_S=1, CHECK_S=0.2, LATE_S=1).items():
        setattr(m, k, v)
    for d in (m.BASE206 / "box/libs", m.BASE206 / "run", m.ROOT / "organic/cloud", m.ROOT / "organic/runs/300-learner-ops"):
        d.mkdir(parents=True)
    (m.ROOT / "organic/runs/300-learner-ops/colab_units.json").write_text(json.dumps({"used": other_spent}))
    (m.ROOT / "organic/runs/300-learner-ops/compile").mkdir(exist_ok=True)
    if compile_spent:
        (m.ROOT / "organic/runs/300-learner-ops/compile/colab_units.json").write_text(json.dumps({"used": compile_spent}))
    conf()   # reads those ledgers
    (m.BASE206 / "box/libs/liborganic.so").write_text("x")
    (m.BASE206 / "run/latest.pt").write_text("weights with optimizer state")
    (m.BASE206 / "colab_units.json").write_text(json.dumps({"used": spent}))
    for f, text in (("organic/env.py", t6.ENV.replace('== "x"', '.startswith(("x", "ORGANIC"))')),
                    ("organic/train_a4.py", TRAIN), ("organic/watch_206.py", t3.WATCH),
                    ("organic/cloud/run_300.py", (ORG / "cloud/run_300.py").read_text().replace("time.sleep(2)", "time.sleep(.2)")),
                    (f"organic/cloud/{script}", (ORG / "cloud" / script).read_text()),
                    *((f"organic/cloud/{x}", (ORG / "cloud" / x).read_text()) for x in SCRIPTS),
                    ("organic/cloud/check_compile_300.py", CHECK)):
        (m.ROOT / f).write_text(text)
    with tarfile.open(m.BASE206 / "box/box.tar.gz", "w:gz") as tf:
        i = tarfile.TarInfo("mtg-rl/draft-zero/data/gorge/pool.tsv")
        i.size = 6
        tf.addfile(i, io.BytesIO(b"id\nd1\n"))
    if ENGINE:
        m.ENGINE.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(m.ENGINE, "w:gz") as tf:
            i = tarfile.TarInfo("base/libs/liborganic.so")
            i.size = len(ENGINE)
            tf.addfile(i, io.BytesIO(ENGINE))
    argv, sys.argv = sys.argv, ["colab_300p.py"]
    try:
        code = m.main()
    except (RuntimeError, SystemExit) as ex:
        code = str(ex)
    finally:
        sys.argv = argv
    time.sleep(0.5)
    srv.shutdown()
    subprocess.run(["pkill", "-f", str(w / "content/x300/contact")])
    assert (code == want if isinstance(want, int) else want in str(code)), (name, code, sorted(map(str, m.OUT.glob("*"))))
    assert all(x["end"] for x in json.loads((w / "machines.json").read_text())), f"{name}: the machine is still open"
    assert m.OUT.parent.name == out, m.OUT
    res = json.loads((m.OUT / result).read_text()) if (m.OUT / result).exists() else None
    ledger = m.OUT.parent / "colab_units.json"
    units = json.loads(ledger.read_text())["used"] if ledger.exists() else 0.0
    assert units <= mp.LIMITS["CAP"], units
    print(f"PASS {name}: {units} units", flush=True)
    return res


def main():
    base = dict(mp.LIMITS)
    res = case("every part", 0)
    parts = {x["name"]: x for x in res["parts"]}
    assert list(parts) == ["base", "timeline", "arm1", "arm2", "arm3", "arm4"] and not res["skipped"], res
    assert parts["base"]["updates"] == 6 and len(parts["base"]["spans"]) == 6, parts["base"]
    assert parts["arm2"]["learn_counters"]["GR Active [Throughput %]"] == 60, parts["arm2"]
    assert res["groups_8_against_4"]["update_x"] == 1.25 and "no timeline" in res["timeline_why"], res
    mp.LIMITS = dict(base)
    res = case("one run fails: the rest goes on, exit 1", 1, fail="arm2")
    assert [x["name"] for x in res["parts"] if "error" in x] == ["arm2"] and len(res["parts"]) == 6, res
    mp.LIMITS = dict(base)
    res = case("no time for the later parts: skipped, exit 1", 1, minutes_needed=5.0)
    assert res["skipped"] and res["parts"][0]["name"] == "base", res
    mp.LIMITS = dict(base)
    assert case("the follow-up counts the compile test's units too", 2, spent=47.0, compile_spent=1.8) is None
    mp.LIMITS = dict(base)
    assert case("206 and 300-colab have used too much", 2, spent=47.0, other_spent=1.8) is None
    case("wrong GPU", "asked for L4", gpu="Tesla T4, 0, 0")
    compiled()
    session()
    print("ok")


def session():
    """colab_300x.py: the one combined session, with 303's engine and its switches on."""
    global TRAIN, SCRIPTS, ENGINE
    import colab_300x
    keep = TRAIN, SCRIPTS
    SCRIPTS, ENGINE = ("run_300p.py", "run_300c.py", "prof2_206.py"), b"ORGANIC_LEANROW ORGANIC_AVX512"
    TRAIN = r"""import json, os, sys, time
from pathlib import Path
a = sys.argv
get = lambda k: [a[i + 1] for i, x in enumerate(a) if x == k][-1]
run = Path(get("--run")); run.mkdir(parents=True, exist_ok=True)
assert (os.environ["ORGANIC_LEANROW"], os.environ["ORGANIC_AVX512"], os.environ["PLAY_NICE"]) == ("1", "1", "0")
assert get("--pick-rows") == "0.5" and get("--pick-cap") == "20"
new = "--compile" in a
sec = 20 if new else 26
with open(run / "log.jsonl", "w") as f:
    for u in range(int(get("--updates"))):
        time.sleep(.3)
        f.write(json.dumps({"update": u, "wall_h": u * sec / 3600, "train_s": .25 - (.1 if new else 0), "wait_s": .05,
                            "rows": 300000, "entropy": 0.25, "sched": {}, "build": {"leanrow": "1", "avx512": "1"},
                            **({"compile": {"compiled": 30, "eager": 0, "graphs": 0}} if new else {})}) + "\n"); f.flush()
"""
    os.environ["EXTRA"] = "--pick-rows 0.5 --pick-cap 20"
    kw = dict(out="session", script="run_300x.py", result="profile.json", conf=colab_300x.configure)
    try:
        res = case("the one session", 0, **kw)
        assert [x["name"] for x in res["parts"]] == ["check", "timeline", "run1", "run2", "run3", "run4"], res
        assert [x["arm"] for x in res["parts"][2:]] == list("ACCA") and res["summary"]["update_x"] == 1.3, res
        assert res["parts"][3]["learn_counters"] and res["parts"][3]["outside"] == 0, res
        os.environ["FAIL_CHECK"] = "1"
        res = case("the one session, check fails: only the A runs", 1, **kw)
        assert [x["name"] for x in res["parts"]] == ["check", "timeline", "run1", "run4"] and res["skipped"] == ["run2", "run3"], res
    finally:
        TRAIN, SCRIPTS = keep
        ENGINE = None
        os.environ.pop("EXTRA", None)
        os.environ.pop("FAIL_CHECK", None)


def compiled():
    """colab_300c.py: the same wrapper with run_300c.py, over a stand-in trainer that knows --compile."""
    global TRAIN
    import colab_300c
    keep = TRAIN
    TRAIN = r"""import json, os, sys
from pathlib import Path
a = sys.argv
get = lambda k: [a[i + 1] for i, x in enumerate(a) if x == k][-1]
run = Path(get("--run")); run.mkdir(parents=True, exist_ok=True)
assert get("--pick-rows") == "0.5" and get("--pick-cap") == "20"
new = "--compile" in a
sec = 20 if new else 26
with open(run / "log.jsonl", "w") as f:
    for u in range(int(get("--updates"))):
        f.write(json.dumps({"update": u, "wall_h": u * sec / 3600, "train_s": sec - 1.0 - (3 if new else 0), "wait_s": 1.0,
                            "rows": 300000, "entropy": 0.25, "sched": {}, "build": {},
                            **({"compile": {"compiled": 30, "eager": 0, "graphs": 3 if u == 0 else 0}} if new else {})}) + "\n")
"""
    os.environ["EXTRA"] = "--pick-rows 0.5 --pick-cap 20"
    compiled_train = TRAIN
    try:
        res = case("the compiled step's test", 0, out="compile", script="run_300c.py", result="result.json",
                   conf=colab_300c.configure)
    finally:
        TRAIN = keep
        del os.environ["EXTRA"]
    assert [x["arm"] for x in res["arms"]] == list("ACCA") and res["summary"]["keep"], res
    assert res["summary"]["update_x"] == 1.3, res
    TRAIN, os.environ["EXTRA"], os.environ["FAIL_CHECK"] = compiled_train, "--pick-rows 0.5 --pick-cap 20", "1"
    try:
        res = case("the gradient check fails: no runs", 1, out="compile", script="run_300c.py", result="result.json",
                   conf=colab_300c.configure)
    finally:
        TRAIN = keep
        del os.environ["EXTRA"], os.environ["FAIL_CHECK"]
    assert [x["arm"] for x in res["arms"]] == ["check"], res


if __name__ == "__main__":
    t = time.time()
    main()
    print(f"{time.time() - t:.0f} s")
