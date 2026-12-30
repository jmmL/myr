"""python organic/test_prof2_206.py   (about a minute; no GPU, no downloads): prof2_206.py with stand-ins for nsys, py-spy and
the trainer: everything works, tools missing, failing, hanging or not allowed, and nothing left running afterwards.
The stand-in recording has known times, so the numbers read from it are checked too."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ORG = Path(__file__).resolve().parent
sys.path.insert(0, str(ORG / "cloud"))
import prof2_206 as p2

NSYS = r"""#!%(py)s
import os, signal, sqlite3, subprocess, sys, time
from pathlib import Path
a, how = sys.argv[1:], os.environ.get("FAKE_NSYS", "ok").split(",")
val = lambda k: next((x.split("=", 1)[1] for x in a if x.startswith(k + "=")), None)
if a[0] == "--version": print("NVIDIA Nsight Systems version " + ("2025.1.1.103-1v0" if "old" in how else "2026.6.1.251-266139333969v0")); sys.exit()
if "hang" in how: time.sleep(600)
if a[0] == "status": print("Sampling Environment: Fail"); sys.exit()
if val("--gpu-metrics-devices") == "help": print("help" if "denied" not in how else "Insufficient privilege"); sys.exit()
if a[0] == "stats": Path(val("--output") or a[a.index("--output") + 1]).with_name("stats_x.csv").write_text("x"); sys.exit()
if a[0] == "export":
    c = sqlite3.connect(val("--output")); X = c.executescript
    X("CREATE TABLE StringIds (id INTEGER PRIMARY KEY, value TEXT); INSERT INTO StringIds VALUES (1, 'learn'), (2, 'pt_autograd_0');")
    if "counters" in a[-1]:
        X("CREATE TABLE GPU_METRICS (timestamp, typeId, metricId, value); CREATE TABLE TARGET_INFO_GPU_METRICS (typeId, metricId, metricName);"
          "INSERT INTO TARGET_INFO_GPU_METRICS VALUES (7, 1, 'SMs Active'); INSERT INTO GPU_METRICS VALUES (1, 7, 1, 40), (2, 7, 1, 60);")
        sys.exit()
    X("CREATE TABLE NVTX_EVENTS (start, end, eventType, text, globalTid, textId, domainId);"
      "CREATE TABLE CUPTI_ACTIVITY_KIND_KERNEL (start, end, correlationId); CREATE TABLE CUPTI_ACTIVITY_KIND_MEMCPY (start, end, correlationId);"
      "CREATE TABLE CUPTI_ACTIVITY_KIND_RUNTIME (start, end, correlationId, globalTid); CREATE TABLE SCHED_EVENTS (start, isSchedIn, globalTid);"
      "CREATE TABLE ThreadNames (nameId, globalTid); INSERT INTO ThreadNames VALUES (2, 12);")
    u = 10**6
    c.executemany("INSERT INTO NVTX_EVENTS VALUES (?,?,?,?,?,?,?)", [(0, 1000*u, 59, None, 11, 1, 0), (0, 500*u, 59, 'step 1', 11, None, 0),
        (0, None, 75, 'Python GIL', 11, None, 5), (210*u, 240*u, 59, 'Waiting for GIL', 11, None, 5), (240*u, 260*u, 59, 'Holding GIL', 11, None, 5)])
    c.executemany("INSERT INTO CUPTI_ACTIVITY_KIND_KERNEL VALUES (?,?,?)", [(100*u, 200*u, 1), (300*u, 400*u, 2), (350*u, 500*u, 3)])
    c.executemany("INSERT INTO CUPTI_ACTIVITY_KIND_MEMCPY VALUES (?,?,?)", [(600*u, 650*u, 4)])
    c.executemany("INSERT INTO CUPTI_ACTIVITY_KIND_RUNTIME VALUES (?,?,?,?)", [(50*u, 60*u, 1, 11), (250*u, 260*u, 2, 12), (270*u, 275*u, 3, 12), (590*u, 660*u, 4, 11)])
    c.executemany("INSERT INTO SCHED_EVENTS VALUES (?,?,?)", [(0, 1, 12), (205*u, 0, 12), (225*u, 1, 12)])
    c.commit(); sys.exit()
rep, app = Path(val("--output")), a[next(i for i, x in enumerate(a) if i and not x.startswith("-")):]
line = "--capture-range=cudaProfilerApi" in a
if line and "refuse" in how or line and "refuse-full" in how and "python-gil" in val("--trace"): sys.exit("this machine does not allow that")
if not line and "denied" in how: sys.exit("Insufficient privilege, see https://developer.nvidia.com/ERR_NVGPUCTRPERM")
subprocess.Popen(["sleep", "300"] if sys.platform == "linux" else [sys.executable, "-c", "import time; time.sleep(300)"], start_new_session=True)   # an agent that stays
p = subprocess.Popen(app)
if line and "hang-capture" in how: time.sleep(600)
while p.poll() is None and not (line and (rep.parent / "capture.ended").exists()): time.sleep(0.02)
if p.poll() is None: p.send_signal(signal.SIGKILL if val("--kill") == "sigkill" else signal.SIGTERM)
rep.write_text("raw"); sys.exit(137 if line else 0)
"""
SPY = r"""#!%(py)s
import os, signal, sys, time
how, a = os.environ.get("FAKE_SPY", "ok"), sys.argv
if how == "fail": sys.exit("Error: Permission Denied: Try running again with elevated permissions")
on = [True]; signal.signal(signal.SIGINT, lambda *_: on.clear())
if how == "hang": time.sleep(600)
os.kill(int(a[a.index("--pid") + 1]), 0)
print("Sampling process 100 times a second. Press Control-C to exit.", flush=True)
while on: time.sleep(0.02)
open(a[a.index("--output") + 1], "w").write("thread (0x1): MainThread;update (train_a4.py:1);forward (model.py:2) 30\nthread (0x2): c0;run (train_a4.py:3) 10\n")
"""
WATCH = """import argparse, os, subprocess, sys
CONFIGS = [{}]
def export_net(p): pass
class Run:
    def __init__(self, a): self.a = a
    def launch(self, goal, cfg): subprocess.Popen([sys.executable, "organic/train_a4.py", "--updates", str(goal // self.a.games)], env=dict(os.environ))
"""
TRAIN = """import sys, threading, time
from torch.optim.optimizer import post, pre
def gather_update(): time.sleep(.1)
def gae(): pass
def DeviceRows(): time.sleep(.02)
def _part_loss(): time.sleep(.02)
def _run_parts(): _part_loss()
def export(): pass
def update():
    DeviceRows()
    for _ in range(4): _run_parts(); [f() for f in pre]; [f() for f in post]
def main():
    export()
    for _ in range(int(sys.argv[2])): gather_update(); gae(); update(); export()
"""
OPT = """pre, post = [], []
register_optimizer_step_pre_hook, register_optimizer_step_post_hook = pre.append, post.append
"""
CORES = "def active(e): return False\n"


def case(name, tools=("nsys", "py-spy"), limit=60, code=TRAIN, **env):
    w = Path(tempfile.mkdtemp())
    for f, t in (("watch_206.py", WATCH), ("train_a4.py", code), ("cores.py", CORES), ("torch/__init__.py", "class cuda:\n    is_available = staticmethod(lambda: False)\n"),
                 ("torch/optim/__init__.py", ""), ("torch/optim/optimizer.py", OPT)):
        (w / "mtg-rl/organic" / f).parent.mkdir(parents=True, exist_ok=True)
        (w / "mtg-rl/organic" / f).write_text(t)
    (w / "bin").mkdir()
    for f, t in (("nsys", NSYS), ("py-spy", SPY)):
        if f in tools:
            (w / "bin" / f).write_text(t % {"py": sys.executable})
            (w / "bin" / f).chmod(0o755)
    (w / "weights.pt").write_text("x")
    t, out = time.time(), w / "profile2"
    r = subprocess.run([sys.executable, str(ORG / "cloud/prof2_206.py"), str(out)], cwd=w / "mtg-rl", capture_output=True, text=True, timeout=limit + 30,
                       env=dict(os.environ, PATH=f"{w / 'bin'}:/usr/bin:/bin", PROF2_LIMIT=str(limit), TMPDIR=str(w), PROF_INIT=str(w / "weights.pt"), **env))
    took = time.time() - t
    assert r.returncode == 0, (name, r.stdout, r.stderr)
    assert took < limit + 5, (name, took)
    assert not p2.tagged(), (name, "still running", p2.tagged())
    assert not list(w.glob("prof2_206.*")), (name, "temporary files left")
    s = json.loads((out / "summary.json").read_text())
    s["text"], s["out"] = (out / "summary.txt").read_text(), out
    s["tool"] = {t["name"]: t for t in s.get("tools", [])}
    s["what"] = [u["what"] for u in s.get("times", {}).get("main", []) if u["seconds"]]
    print(f"PASS {name} ({took:.0f} s): " + "; ".join(f"{k}: {str(v['result'])[:70]}" for k, v in s["parts"].items() if k in ("tools", "timeline", "main")), flush=True)
    return s


def fetching():
    """--fetch with files from this disk in place of the two downloads, and a stand-in dpkg-deb."""
    import hashlib
    import zipfile
    w, keep = Path(tempfile.mkdtemp()), (p2.NSYS, p2.PYSPY, os.environ["PATH"])
    (w / "x.deb").write_text(NSYS % {"py": sys.executable})
    with zipfile.ZipFile(w / "y.whl", "w") as z:
        z.writestr("py_spy-0.data/scripts/py-spy", f"#!{sys.executable}\nprint('py-spy 0.4.4')\n")
    (w / "dpkg-deb").write_text('#!/bin/sh\nd="$3/opt/nvidia/nsight-systems-cli/1/target-linux-x64"; mkdir -p "$d" "$3/bin" && cp "$2" "$d/nsys" && chmod +x "$d/nsys"\n')
    (w / "dpkg-deb").chmod(0o755)
    os.environ["PATH"] = f"{w}:{keep[2]}"
    p2.NSYS, p2.PYSPY = ((f"file://{w / f}", hashlib.sha256((w / f).read_bytes()).hexdigest()) for f in ("x.deb", "y.whl"))
    try:
        assert p2.fetch(w / "tools") == 0
        got = json.loads((w / "tools/tools.json").read_text())
        assert p2.version(got["nsys"]) == (2026, 6, 1) and Path(got["py-spy"]).exists() and not (w / "tools/nsys.deb").exists()
        p2.NSYS = (p2.NSYS[0], "0" * 64)
        assert p2.fetch(w / "tools2") == 1 and list(json.loads((w / "tools2/tools.json").read_text())) == ["py-spy"]
    finally:
        p2.NSYS, p2.PYSPY, os.environ["PATH"] = keep
    print("PASS --fetch: both tools; a file with another SHA-256 is refused", flush=True)
    return got


def refusals():
    w = Path(tempfile.mkdtemp())
    (w / "run/profile2").mkdir(parents=True)
    (w / "run/progress.json").write_text("{}")
    (w / "other").mkdir()
    (w / "other/file").write_text("x")
    for out in ("run", "run/profile2", "other"):
        r = subprocess.run([sys.executable, str(ORG / "cloud/prof2_206.py"), str(w / out)], capture_output=True, text=True, env=dict(os.environ, PROF_INIT=__file__))
        assert r.returncode == 1 and (w / "run/progress.json").exists() and (w / "other/file").exists(), (out, r)
    # --sweep: only what carries the mark
    code = [sys.executable, "-c", "import time; time.sleep(60)"]
    mine, other = (subprocess.Popen(code, env=dict(os.environ, **e), start_new_session=True) for e in ({p2.TAG: "1"}, {p2.TAG + "X": "1", "X" + p2.TAG: "1"}))
    time.sleep(0.3)
    subprocess.run([sys.executable, str(ORG / "cloud/prof2_206.py"), "--sweep"], env=dict(os.environ, TMPDIR=str(w)), check=True, stdout=subprocess.DEVNULL)
    time.sleep(0.2)
    assert mine.poll() is not None and other.poll() is None
    other.kill()
    print("PASS a run's folder is refused; --sweep ends only what this script started", flush=True)


def main():
    got = fetching()
    refusals()
    s = case("the tools --fetch got, named in the environment", tools=(), PROF2_NSYS=got["nsys"], PROF2_SPY=got["py-spy"], FAST_GATHER="2")
    assert "nsys 2026.6.1, py-spy" in s["parts"]["tools"]["result"] and "timeline" in s, s["parts"]
    s = case("numbers left for later", PROF2_READ="later")
    assert "timeline" not in s
    subprocess.run([sys.executable, str(ORG / "cloud/prof2_206.py"), "--read", str(s["out"])], check=True, stdout=subprocess.DEVNULL,
                   env=dict(os.environ, PROF2_NSYS=str(s["out"].parent / "bin/nsys")))
    assert json.loads((s["out"] / "summary.json").read_text())["timeline"]["stages"]["learn"]["kernels"] == 3
    s = case("everything works")
    assert s["what"] == ["warm-up", "plain", "counters", "py-spy"] and all(t["ok"] for t in s["tools"]), s["text"]
    w = s["timeline"]["stages"]["learn"]
    g = w["while_the_gpu_is_idle"]
    assert (w["kernels"], w["kernels_busy_ms"], w["gpu_busy_ms"], w["kernels_busy_share"]) == (3, 300, 350, 0.3), w
    # idle 0-100 (asked at 50), 200-300 (250), 500-600 (590), 650-1000 (never)
    assert (g["idle_ms"], g["nothing_asked_for_ms"], g["asked_for_but_not_started_ms"]) == (650, 540, 110), g
    assert g["nothing_asked_while_main_waits_for_gil_ms"] == 30 and g["nothing_asked_while_the_starting_thread_is_off_the_cpu_ms"] == 20, g
    assert w["started_by"] == {"main": 1, "pt_autograd_0:12": 2} and w["main_waits_for_gil_ms"] == 30, w
    assert s["counters"]["mean"]["SMs Active"]["update"] == 50 and s["pyspy"]["samples"] == 40, s
    assert s["parts"]["timeline"]["result"].startswith("recorded") and "--trace=cuda,nvtx,python-gil" in s["timeline_cmd"]
    assert s["left_behind"] == 0 and (s["out"] / "timeline.nsys-rep").exists() and s["text"].count("recorded") >= 4, s["text"]
    s = case("no tools on the machine", tools=())
    assert s["what"] == ["warm-up", "plain"] and not any(t["ok"] for t in s["tools"]) and "no nsys" in s["parts"]["tools"]["result"]
    assert "not usable" in case("an nsys too old for these options", FAKE_NSYS="old")["parts"]["tools"]["result"]
    s = case("counters not allowed: the error is kept", FAKE_NSYS="denied")
    assert "ERR_NVGPUCTRPERM" in s["tool"]["counters"]["why"] and s["tool"]["py-spy"]["ok"] and "timeline" in s and s["what"] == ["warm-up", "plain", "py-spy"]
    s = case("the full timeline refused: the smaller one", FAKE_NSYS="refuse-full", limit=400)
    assert "second try" in s["parts"]["timeline"]["result"] and "python-gil" not in s["timeline_cmd"]
    s = case("nsys always fails", FAKE_NSYS="refuse,denied")
    assert s["parts"]["timeline"]["result"].startswith("failed") and s["what"][-1] == "py-spy" and "timeline" not in s
    s = case("nsys hangs with the recording: ended, the rest still runs", FAKE_NSYS="hang-capture", PROF2_TIMELINE="8")
    assert "too long" in s["parts"]["timeline"]["result"] and s["what"][-1] == "py-spy", s["parts"]
    s = case("the time limit ends everything", FAKE_NSYS="hang-capture", limit=30)
    assert "SIGALRM" in s.get("stopped", "") or s["seconds"] <= 30, s
    s = case("nsys hangs at once", FAKE_NSYS="hang")
    assert "not usable" in s["parts"]["tools"]["result"] and s["what"][-1] == "py-spy", s["parts"]
    s = case("py-spy may not look into the trainer", FAKE_SPY="fail")
    assert "Permission Denied" in s["tool"]["py-spy"]["why"] and s["tool"]["counters"]["ok"]
    s = case("the trainer crashes", code=TRAIN.replace("def gae(): pass", "def gae(): raise RuntimeError('boom')"))
    assert "boom" in s["parts"]["main"]["result"] and s["parts"]["timeline"]["result"].startswith("failed")
    print("ok")


if __name__ == "__main__":
    t = time.time()
    main()
    print(f"{time.time() - t:.0f} s")
