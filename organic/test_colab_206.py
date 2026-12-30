"""python organic/test_colab_206.py   (about a minute; no Colab): colab_206.py's whole path against a stand-in colab command,
a stand-in machine (a folder) and a stand-in supervisor that adds 100,000 games a second."""
import http.server
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

ORG = Path(__file__).resolve().parent
sys.path.insert(0, str(ORG / "cloud"))
import colab_206 as c

CLI = r"""#!%(py)s
import json, os, shutil, signal, subprocess, sys, time
from pathlib import Path
W = Path(%(w)r); C = W / "content"; P = json.loads((W / "plan.json").read_text())
a = [x for x in sys.argv[1:] if x != "--no-public-api"]
box = W / "machine.json"
m = json.loads(box.read_text()) if box.exists() else None
burnt = float((W / "burnt").read_text()) if (W / "burnt").exists() else 0.
shut = W / "unassigned"
if m and shut.exists(): m["end"] = float(shut.read_text())
live = (m.get("end", time.time()) - m["t"]) * P["per_s"] if m else 0.
n = W / "new.count"; k = int(n.read_text()) if n.exists() else 0
def end():
    global m
    for p in C.glob("x206/pid"):
        try: os.killpg(int(p.read_text()), signal.SIGKILL)
        except OSError: pass
    subprocess.run(["pkill", "-9", "-f", str(C / "x206/contact")])   # a machine's guard goes with it
    shut.unlink(missing_ok=True); (W / "burnt").write_text(str(burnt + live)); box.unlink(); shutil.rmtree(C); m = None
if m and (shut.exists() or m["lost"] and time.time() - m["t"] > m["lost"]): end(); live = 0.; burnt = float((W / "burnt").read_text())
c = a[0]
if (W / "offline").exists() and time.time() < float((W / "offline").read_text()): sys.exit("no network")
if c == "usage":
    print(f"balance: {200 - burnt - live:.2f}\nrate: {P['rate'] if m else 0}\nassignments: {int(bool(m))}"); sys.exit()
if c == "new":
    n.write_text(str(k + 1))
    if k < P["busy"]: sys.exit("HTTP 503 no capacity")
    C.mkdir(); lost = P["lost"].pop(0) if P["lost"] else 0
    (W / "plan.json").write_text(json.dumps(P)); box.write_text(json.dumps({"t": time.time(), "lost": lost})); sys.exit()
if not m: sys.exit("no such session")
if c == "upload":
    (W / "uploads").write_text("some"); f = W / ("tries." + Path(a[4]).name); t = int(f.read_text()) if f.exists() else 0
    f.write_text(str(t + 1))
    if t < P["upload_fails"]: sys.exit("The write operation timed out")
    shutil.copy(a[3], str(C / Path(a[4]).name))
elif c == "download": shutil.copy(C / Path(a[3]).name, a[4])
elif c == "stop":
    s = W / "stop.fails"
    if P["stop_fails"] > (int(s.read_text()) if s.exists() else 0): s.write_text("1"); sys.exit("timed out")
    end()
elif c == "exec":
    env = dict(os.environ, PATH=f"{W}:{os.environ['PATH']}", TBE_RUNTIME_ADDR=P["addr"], PYTHONPATH=str(W / "fake"),
               LD_LIBRARY_PATH="" if P["hidden"] else str(W / "driver"))   # as on Colab: the only pointer to the GPU driver
    for i, x in enumerate(a):
        if x == "--env": key, v = a[i + 1].split("=", 1); env[key] = v
    code = Path(a[a.index("-f") + 1]).read_text().replace("/content", str(C))
    sys.exit(subprocess.run([sys.executable, "-c", code], env=env).returncode)
"""


class Management(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.box.joinpath("unassigned").write_text(str(time.time())) if self.path == "/unassign" else None
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


TORCH = """import os
__version__ = "stand-in"
def ones(n, device):
    if not any(p.endswith("/driver") for p in os.environ.get("LD_LIBRARY_PATH", "").split(":")): raise RuntimeError("No CUDA GPUs are available")
    return type("T", (), {"sum": lambda s: n})()
"""
ENV = """import os
from pathlib import Path
assert Path(os.environ["ORGANIC_LIB"]).read_text() == "x", "bad library"
class Env:
    def __init__(self, decks, batch): pass
    cards = close = lambda s: None
"""
VM = r"""#!/bin/bash
$PY -c 'import torch; torch.ones(1, device="cuda")' || exit 1
exec $PY - "$VM_ARGS" <<'PYEOF'
import json, os, sys, time
from pathlib import Path
VM_ARGS = sys.argv[1]
R = Path("organic/runs/206-long-horizon/run"); (R / "curve").mkdir(exist_ok=True)
p = R / "progress.json"; g = json.loads(p.read_text())["games"] if p.exists() else 0
(R / "begun").write_text(str(g))
slow = (R / "progress.json").exists() and json.loads(p.read_text()).get("slow_at", 0)
cfg = json.loads(p.read_text()).get("config") if p.exists() else None
while g < 1_000_000:
    time.sleep(1); g += 100_000
    if (R / "PAUSE").exists():
        (R / "state.json").write_text(json.dumps({"phase": "stopped", "games": g, "goal": 1_000_000, "why": "asked to stop"})); raise SystemExit(3)
    (R / "latest.pt").write_text(str(g)); (R / "curve" / f"g{g:08d}.pt").write_text("x")
    p.write_text(json.dumps({"games": g, "config": cfg, "args": VM_ARGS, "copy": [os.environ.get("FAST_GATHER"), *("--fast-gather" in Path("organic", f).read_text() for f in ("train_a4.py", "watch_206.py") if Path("organic", f).exists())]}))
    (R / "state.json").write_text(json.dumps({"phase": "training", "games": g, "goal": 1_000_000, "rate": 250000., "restarts": [{"why": "slow"}] if slow and g >= slow else []}))
(R / "state.json").write_text(json.dumps({"phase": "done", "games": g, "goal": 1_000_000, "why": "done"}))
PYEOF
"""


GUARD = c.REMOTE.read_text().split('GUARD = r"""')[1].split('"""')[0]
OPEN = []   # (server, folder) of the cases under way


def ending(f):
    """f runs one case; whatever that started ends with it, also when it fails or is interrupted (24 Dec: 21 guards were left on the Mac)."""
    def case(*a, **k):
        n = len(OPEN)
        try:
            u = f(*a, **k)
            del OPEN[n:]
            return u
        finally:
            while len(OPEN) > n:
                srv, w = OPEN.pop()
                srv.shutdown()
                subprocess.run(["pkill", "-f", str(w)])
    return case


def interrupted(*_):
    raise KeyboardInterrupt   # so that `finally` runs; case() itself catches SystemExit


for _s in (signal.SIGTERM, signal.SIGHUP, signal.SIGALRM):
    signal.signal(_s, interrupted)


@ending
def guards():
    """The guard on its own: it closes a machine that is there, waits out a fault, and gives up on one that is gone."""
    def start(srv, quiet, up, contact=True, hard=1.0):
        w = Path(tempfile.mkdtemp())
        OPEN.append((srv, w))
        if contact:
            (w / "contact").touch()
        return w, subprocess.Popen([sys.executable, "-c", GUARD, str(w / "contact"), str(quiet), str(hard), str(up)], stdout=open(w / "log", "w"),
                                   stderr=subprocess.STDOUT, env=dict(os.environ, TBE_RUNTIME_ADDR=f"127.0.0.1:{srv.port}"), start_new_session=True)

    class Machine:   # a management address that can go away and come back
        def __init__(self, up=True, code=200):
            s = http.server.HTTPServer(("127.0.0.1", 0), Management)
            self.port, self.code, self.asked, self.s = s.server_port, code, [], None
            s.server_close()
            if up:
                self.up()

        def up(self):
            m = self

            class H(Management):
                def do_POST(self):
                    m.asked.append(self.path)
                    self.send_response(m.code)
                    self.end_headers()
            self.s = http.server.HTTPServer(("127.0.0.1", self.port), H)
            threading.Thread(target=self.s.serve_forever, daemon=True).start()

        def shutdown(self):
            if self.s:
                self.s.shutdown()
                self.s.server_close()
                self.s = None

    m = Machine(up=False)
    w, p = start(m, 0.5, 2)
    assert p.wait(15) == 0 and "gave up" in (w / "log").read_text(), "the machine is gone: the guard must end"
    m = Machine(up=False)
    w, p = start(m, 0.5, 8)
    time.sleep(4)
    assert p.poll() is None, "a fault shorter than the limit must not end the guard"
    m.up()
    end = time.time() + 10
    while not m.asked and time.time() < end:
        time.sleep(0.1)
    assert m.asked and set(m.asked) == {"/unassign"}, "after the fault the machine is closed"
    time.sleep(6)   # past the first 8 seconds: an answer starts the limit again
    assert p.poll() is None
    m.shutdown()
    assert p.wait(25) == 0
    m = Machine(code=500)
    w, p = start(m, 0.5, 2)
    time.sleep(5)
    assert p.poll() is None and len(m.asked) > 3, "a machine that answers with an error is still there: keep asking"
    m = Machine()
    w, p = start(m, 600, 5, contact=False)
    time.sleep(2)
    assert m.asked, "no contact file: close the machine"
    m = Machine()
    w, p = start(m, 600, 5)
    time.sleep(2)
    assert not m.asked and p.poll() is None, "in contact: leave the machine open"
    for srv, w in OPEN:
        srv.shutdown()
        subprocess.run(["pkill", "-f", str(w)])
    print("PASS the guard closes a lost machine, waits out a fault and gives up on one that is gone", flush=True)


@ending
def case(name, want, busy=0, lost=(), rate=2.73, per_s=0.01, gpu="Tesla L4, 90, 5000", stop_fails=0, games=1_000_000, slack=0, offline=None, run=None, hidden=False, lib="x", upload_fails=0, start=None):
    w = Path(tempfile.mkdtemp())
    srv = http.server.HTTPServer(("127.0.0.1", 0), Management)
    srv.box = w
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    OPEN.append((srv, w))
    if offline:   # (from, to) seconds: the Mac reaches nothing
        threading.Timer(offline[0], lambda: (w / "offline").write_text(str(time.time() + offline[1] - offline[0]))).start()
    (w / "plan.json").write_text(json.dumps(dict(addr=f"127.0.0.1:{srv.server_port}", busy=busy, lost=list(lost), rate=rate, per_s=per_s, stop_fails=stop_fails, hidden=hidden, upload_fails=upload_fails)))
    (w / "fake").mkdir()
    (w / "fake/torch.py").write_text(TORCH)
    for f, t in (("colab", CLI % dict(py=sys.executable, w=str(w))), ("nvidia-smi", f"#!/bin/sh\necho '{gpu}'\n"),
                 ("timeout", '#!/bin/sh\n[ -f "$PROF" ] && mkdir -p "$OUT/go" && echo {} > "$OUT/times.json" && echo x > "$OUT/go/cpu" && echo x >> "$(dirname "$0")/profiled"\nexit 1\n')):
        (w / f).write_text(t)
        (w / f).chmod(0o755)
    c.COLAB = str(w / "colab")
    c.BASE = w / "base"
    c.RUN, c.BOX, c.LEDGER, c.STATUS = c.BASE / "run", c.BASE / "box", c.BASE / "units.json", w / "status.json"
    (c.BOX / "libs").mkdir(parents=True)
    (c.BOX / "libs/liborganic.so").write_text(lib)
    c.RUN.mkdir()
    if start:   # files of an earlier machine
        (c.RUN / "progress.json").write_text(json.dumps(start))
        (c.RUN / "latest.pt").write_text("x")
    (c.BASE / "gate.json").write_text(json.dumps({"pass": True, "configs": 2}))
    with tarfile.open(c.BOX / "box.tar.gz", "w:gz") as tf:
        for f, t in (("organic/run_206.sh", VM), ("organic/env.py", ENV), ("draft-zero/data/gorge/pool.tsv", "id\nd1\n")):
            i = tarfile.TarInfo(f"mtg-rl/{f}")
            i.size = len(t)
            tf.addfile(i, io.BytesIO(t.encode()))
    c.RETRY_S, c.POLL_S, c.UNITS_S, c.SYNC_S, c.LOST_S = 0.2, 0.3, 0.5, 1, 1.5
    c.GUARD_S = 3
    c.view.clear()
    try:
        code = (run or c.main)()
    except (RuntimeError, SystemExit) as ex:
        code = str(ex)
    srv.shutdown()
    subprocess.run(["pkill", "-f", f"{w}/content/x206/contact"])   # the stand-in machine's guard
    units = json.loads(c.LEDGER.read_text()) if c.LEDGER.exists() else {"used": 0, "sessions": []}
    p = c.RUN / "progress.json"
    got = json.loads(p.read_text())["games"] if p.exists() else 0
    assert not (w / "machine.json").exists(), f"{name}: the machine is still open"
    assert (code == want if isinstance(want, int) else want in str(code)), (name, code)
    assert units["used"] <= c.CAP + slack and got >= games and (games or got == 0), (name, units, got)
    units["progress"] = json.loads(p.read_text()) if p.exists() else {}
    units["profiled"] = len((w / "profiled").read_text().split()) if (w / "profiled").exists() else 0
    units["kept"] = (c.RUN / "profile/times.json").exists() and (c.RUN / "profile/go/cpu").exists()
    units["uploaded"], units["pieces"] = (w / "uploads").exists(), len(list(w.glob("tries.*")))
    print(f"PASS {name}: {units['used']} units, {got} games, {len(units['sessions'])} machines", flush=True)
    return units


def main():
    guards()
    case("two full moments, then done", 0, busy=2)
    assert not case("wrong GPU", "asked for L4", gpu="Tesla T4, 0, 0", games=0)["uploaded"]
    u = case("torch can't see the GPU: closed before the upload", "can't use the GPU", hidden=True, games=0)
    assert not u["uploaded"] and len(u["sessions"]) == 1
    case("the game library doesn't load: closed", "bad library", lib="y", games=0)
    u = case("lost twice, goes on from the copy", 0, lost=[5, 6])
    assert len(u["sessions"]) >= 2
    u = case("units run out", 2, per_s=6.0, games=100_000, slack=12)   # a poll here costs 3 units, really 0.05
    assert u["used"] >= c.OPERATING
    u = case("the Mac sleeps: the machine closes itself, the run goes on", 0, offline=(4, 14), per_s=0.5)
    # About 8 units; 15 or more if the first machine had stayed open. The profile is made again when the first one was cut off before its copy.
    assert len(u["sessions"]) == 2 and u["used"] < 12 and u["profiled"] in (1, 2) and u["kept"], u
    t = c.Session.remote
    c.Session.remote = lambda s, a, **k: t(s, a, **dict(k, GUARD_S=1))
    case("self-test", 0, games=0, run=c.selftest)
    c.Session.remote = t
    case("closing fails once", 0, stop_fails=1)

    def leftover():   # a try that was cut off left its machine open
        w = c.BASE.parent
        (w / "content").mkdir()
        (w / "machine.json").write_text(json.dumps({"t": time.time() - 100, "lost": 0}))
        c.write(c.LEDGER, {"used_before": 0.0, "sessions": [{"name": "x206-old", "opened": c.now(), "balance": 200, "used": 0.0, "closed": None}]})
        return c.main()
    u = case("a try that was cut off left its machine open: closed and counted first", 0, run=leftover)
    assert [x["name"] == "x206-old" for x in u["sessions"]] == [True, False] and u["sessions"][0]["closed"] and u["sessions"][0]["used"] >= 1, u
    keep = c.PIECE, c.UP_WAIT_S
    c.PIECE, c.UP_WAIT_S = 200, 0.02
    assert case("every piece of the upload fails five times", 0, upload_fails=5)["pieces"] > 3
    case("the upload never gets through: closed", "timed out", upload_fails=99, games=0)
    c.PIECE, c.UP_WAIT_S = keep
    u = case("goes on from saved games with the agreed setting", 0, start={"games": 200_000})
    assert u["progress"]["config"] == c.SETTING and f"--target {c.TARGET}" in u["progress"]["args"].replace(",", " "), u
    assert u["profiled"] == 1 and u["kept"] and u["progress"]["copy"] == [""], u
    c.GATHER, c.GATHER_REV = 2, "HEAD"
    u = case("goes on with the faster copy, lost once", 0, start={"games": 200_000}, lost=[5])
    assert u["progress"]["copy"] == ["2", True, True] and len(u["sessions"]) == 2, u
    c.GATHER = 0
    u = case("too slow: stops at the first time", 3, start={"games": 200_000, "slow_at": 400_000}, games=400_000)
    assert u["progress"]["games"] < 900_000 and len(u["sessions"]) == 1, u
    print("ok")


if __name__ == "__main__":
    t = time.time()
    main()
    print(f"{time.time() - t:.0f} s")
