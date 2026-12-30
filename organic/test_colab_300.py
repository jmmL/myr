"""python organic/test_colab_300.py [name part]   (about three minutes; no Colab): colab_300.py's whole path on a stand-in
colab tool and machine, with the real run_300.py over a stand-in trainer. After every case nothing of the test's own is
open, and a machine that belongs to someone else still is."""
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
import colab_300 as m  # noqa: E402
import test_colab_206 as t6  # noqa: E402

c = m.c
REAL = {k: getattr(m, k) for k in ("HARD_MIN", "NEED_MIN", "ARMS_MIN", "UPLOAD_MIN", "COPY_MIN", "GUARD_S", "ALLOC_H", "RETRY_S", "LATE_S", "CHECK_S")}

ONLY, sys.argv = sys.argv[1] if len(sys.argv) > 1 else "", ["colab_300.py"]

# The colab tool: a list of machines, each with the ID it was asked for under. As in 0.8.1, "new" looks up what is open under
# the ID (GET) and asks for a machine (POST) only if nothing is; "stop" only knows names that a finished "new" has written down.
MAIN = r"""import json, os, shutil, signal, subprocess, sys, time, uuid
from pathlib import Path
W = Path(%(w)r); C = W / "content"; P = json.loads((W / "plan.json").read_text()); F = W / "machines.json"
def count(name):
    f = W / (name + ".count"); n = int(f.read_text()) if f.exists() else 0; f.write_text(str(n + 1)); return n
def main():
    a = [x for x in sys.argv[1:] if x != "--no-public-api"]; now = time.time()
    if P.get("offline") and (W / "offline").exists():   # the network goes P["offline"][0] seconds after our machine opened, for P["offline"][1] seconds
        gone = now - float((W / "offline").read_text()) - P["offline"][0]
        if 0 <= gone < P["offline"][1]: sys.exit("no network")
    ms = json.loads(F.read_text())
    def save(): F.with_suffix(".tmp").write_text(json.dumps(ms)); F.with_suffix(".tmp").replace(F)
    def end(x, t):
        x["end"] = t
        for p in C.glob("x300/pid"):
            try: os.killpg(int(p.read_text()), signal.SIGKILL)
            except OSError: pass
        subprocess.run(["pkill", "-9", "-f", str(C / "x300/contact")])   # a machine's guard goes with it
        shutil.rmtree(C, ignore_errors=True); save()
    if (W / "unassigned").exists():
        for x in ms:
            if x["id"] != "other" and not x["end"]: x["self"] = True; end(x, float((W / "unassigned").read_text()))
        (W / "unassigned").unlink()
    live = [x for x in ms if x["t"] <= now and not x["end"]]
    if a[0] == "usage":
        used = sum(max(0, (x["end"] or now) - x["t"]) for x in ms if x["id"] != "other") * P["per_s"]
        print(f"balance: {200 - used:.2f}\nrate: {P['rate'] if live else 0}\nassignments: {len(live)}"); return
    name = a[a.index("-s") + 1]
    if a[0] == "new":
        import types
        from colab_cli.client import Assignment, Client, GetAssignmentResponse
        from colab_cli.commands.session import assign_runtime
        def server(self, endpoint, method="GET", **k):
            ident = str(uuid.UUID(endpoint.split("nbh=")[1])); mine = [x for x in live if x["id"] == ident]
            if method == "GET": return Assignment.model_construct(x=mine[0]) if mine else GetAssignmentResponse.model_construct()
            (W / "asked").open("a").write(ident + "\n")
            if P.get("other_after") and not any(x["id"] == "other" for x in ms):   # counted from our first request, however slow the start was
                ms.insert(0, {"id": "other", "name": None, "t": now + P["other_after"], "end": None}); save()
            n = count("new"); how = P["new"][min(n, len(P["new"]) - 1)]
            if how == "503": sys.exit("[colab] Backend returned HTTP 503 while allocating L4.")
            ms.append({"id": ident, "name": None, "t": now + (float(how[5:]) if how != "ok" else 0), "end": None})
            C.mkdir(exist_ok=True); save()
            if P["other_too"]: ms.append({"id": "other", "name": None, "t": now, "end": None}); save()
            if how != "ok": sys.exit("[colab] Allocation request for L4 timed out.")
            if P.get("offline") and not (W / "offline").exists(): (W / "offline").write_text(str(now))
            return Assignment.model_construct(x=ms[-2 if P["other_too"] else -1])
        Client.server = server
        assign_runtime(Client(None, None), variant="GPU", accelerator="L4", shape=None).x["name"] = name; save(); return
    mine = [x for x in live if x["name"] == name]
    if not mine: sys.exit(f"[colab] Session '{name}' not found.")
    if a[0] == "stop": end(mine[0], now)
    elif a[0] == "upload":
        (W / "uploads").write_text("some"); time.sleep(P["upload_s"]); shutil.copy(a[3], str(C / Path(a[4]).name))
    elif a[0] == "download":
        if count("download") in P["bad_downloads"]: sys.exit("timed out")
        shutil.copy(C / Path(a[3]).name, a[4])
    elif a[0] == "exec":
        env = dict(os.environ, PATH=f"{W}:{os.environ['PATH']}", PYTHONPATH=str(W / "fake"), LD_LIBRARY_PATH=str(W / "driver"))
        if P["addr"]: env["TBE_RUNTIME_ADDR"] = P["addr"]
        for i, x in enumerate(a):
            if x == "--env": key, v = a[i + 1].split("=", 1); env[key] = v
        code = Path(a[a.index("-f") + 1]).read_text().replace("/content", str(C))
        done = subprocess.run([sys.executable, "-c", code], env=env).returncode
        if count("exec") in P.get("hang", []): time.sleep(3600)   # it ran, but the answer never comes
        sys.exit(done)
"""
CLIENT = """class Accelerator: L4 = "L4"
class Variant: GPU = "GPU"
class Assignment:
    @classmethod
    def model_construct(cls, **k): a = cls(); a.__dict__.update(k); return a
class GetAssignmentResponse(Assignment): pass
def uuid_to_web_safe_base64(u): return str(u)
class Client:
    def __init__(self, env, session): pass
    def _issue_request(self, endpoint, method="GET", **k): return self.server(endpoint, method, **k)
    def assign(self, h, variant=None, accelerator=None, shape=None):
        url = "https://x/assign?nbh=" + str(h)
        a = self._issue_request(url)
        return a if not isinstance(a, GetAssignmentResponse) else self._issue_request(url, method=POST)
"""
SESSION = """import uuid
def assign_runtime(client, *, variant, accelerator, shape):
    return client.assign(%s, variant=variant, accelerator=accelerator, shape=shape)
"""
TRAIN = r"""import json, os, sys, time
from pathlib import Path
a = sys.argv
get = lambda k: [a[i + 1] for i, x in enumerate(a) if x == k][-1]
run = Path(get("--run")); run.mkdir(parents=True, exist_ok=True)
assert Path(get("--init")).read_text() == "weights with optimizer state"
assert os.environ["CORES"] == str(max(1, os.cpu_count() - 2))
n = int(run.name.split("_")[0])
if os.environ.get("FAIL_ARM") == str(n): sys.exit("broken")
time.sleep(float(os.environ["ARM_S"]))
lean, wide, nice = (os.environ[k] for k in ("ORGANIC_LEANROW", "ORGANIC_AVX512", "PLAY_NICE"))
new = lean == wide == "1" and nice == "19" and "--embed-select" in a
assert new or (lean, wide, nice, "--embed-select" in a) == ("0", "0", "0", False)
sec = (22 if new else 26) + 0.1 * (n % 3)
sched = {"learner_queue_s": 1.0, **({"play_nice": [19]} if new else {})}
with open(run / "log.jsonl", "w") as f:
    for u in range(int(get("--updates"))):
        f.write(json.dumps({"update": u, "wall_h": u * sec / 3600, "train_s": sec - 1.0, "wait_s": 1.0, "rows": 300000,
                            "entropy": 0.25, "sched": sched, "build": {"leanrow": lean, "avx512": wide}}) + "\n")
"""
WATCH = """def export_net(pt):
    return pt.with_suffix(".orgw")
"""


class Management(t6.Management):
    def do_GET(self):
        self.send_response(404)
        self.end_headers()


@t6.ending
def case(name, want, gpu="Tesla L4, 90, 5000", rate=2.73, per_s=0.001, spent=40.0, engine=b"ORGANIC_LEANROW ORGANIC_AVX512",
         offline=None, new=("ok",), other=None, other_too=False, addr=None, upload_s=0, bad_downloads=(), ledger=None,
         keeps_id=True, posts=True, hang=(), again=False, close_h=24, argv=(), fail_arm=None, arm_s=0, self_closed=False, **limits):
    """want: the exit code, or part of the error. other: someone else's machine opens so many seconds after our first request (0: it is open from the start). offline: the
    Mac's network goes so many seconds after our machine opened, for so many seconds. again: a second start
    follows once the network is back, and want is about that one."""
    if ONLY not in name:
        return None
    w = Path(tempfile.mkdtemp())
    srv = http.server.HTTPServer(("127.0.0.1", 0), Management)
    srv.box = w
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    t6.OPEN.append((srv, w))
    (w / "plan.json").write_text(json.dumps(dict(addr=f"127.0.0.1:{srv.server_port}" if addr is None else addr, rate=rate, per_s=per_s,
                                                 new=new, other_too=other_too, other_after=other, offline=offline, hang=hang, upload_s=upload_s, bad_downloads=bad_downloads)))
    machines = [{"id": "other", "name": None, "t": time.time(), "end": None}] if other == 0 else []
    if ledger and ledger.pop("still_open", False):
        s = ledger["sessions"][-1]
        machines.append({"id": s["id"], "name": s["name"], "t": time.time(), "end": None})
    (w / "machines.json").write_text(json.dumps(machines))
    pkg = w / "pkg/colab_cli"
    for f, text in (("fake/torch.py", t6.TORCH), ("pkg/colab_cli/__init__.py", ""), ("pkg/colab_cli/commands/__init__.py", ""),
                    ("pkg/colab_cli/cli.py", MAIN % dict(w=str(w))), ("pkg/colab_cli/client.py", CLIENT.replace("POST", '"POST"' if posts else '"GET"')),
                    ("pkg/colab_cli/commands/session.py", SESSION % ("uuid.uuid4()" if keeps_id else "uuid.uuid1()"))):
        (w / f).parent.mkdir(parents=True, exist_ok=True)
        (w / f).write_text(text)
    os.environ["PYTHONPATH"] = str(pkg.parent)
    os.environ.pop("FAIL_ARM", None)
    os.environ["ARM_S"] = str(arm_s)
    if fail_arm is not None:
        os.environ["FAIL_ARM"] = str(fail_arm)
    for f, text in (("colab", f"#!{sys.executable}\nfrom colab_cli.cli import main\nmain()\n"), ("nvidia-smi", f"#!/bin/sh\necho '{gpu}'\n")):
        (w / f).write_text(text)
        (w / f).chmod(0o755)
    c.COLAB, c.UP_WAIT_S = str(w / "colab"), 0.1
    c.CLOSE_WAIT_S, c.CLOSE_MAX_S, c.CLOSE_H = 0.1, 0.3, close_h
    m.ROOT = w / "tree"   # "missing ..." messages are relative to it
    m.BASE206, m.OUT, m.TREE, m.ENGINE = m.ROOT / "206", m.ROOT / "300/colab", m.ROOT, m.ROOT / "engine303.tgz"
    fast = dict(REAL, POLL_S=0.5, GUARD_S=4, LOST_S=2, RETRY_S=1, CHECK_S=0.2, LATE_S=3)
    for k, v in {**fast, **limits}.items():
        setattr(m, k, v)
    for d in (m.BASE206 / "box/libs", m.BASE206 / "run", m.ROOT / "organic/cloud", m.ROOT / "300"):
        d.mkdir(parents=True)
    if ledger:
        (m.ROOT / "300/colab_units.json").write_text(json.dumps(ledger))
    (m.BASE206 / "box/libs/liborganic.so").write_text("x")
    (m.BASE206 / "run/latest.pt").write_text("weights with optimizer state")
    (m.BASE206 / "colab_units.json").write_text(json.dumps({"used": spent}))
    for f, text in (("organic/env.py", t6.ENV.replace('== "x"', '.startswith(("x", "ORGANIC"))')),
                    ("organic/train_a4.py", TRAIN), ("organic/watch_206.py", WATCH),
                    ("organic/cloud/run_300.py", (ORG / "cloud/run_300.py").read_text().replace("time.sleep(2)", "time.sleep(.2)").replace("longest = 180.0", "longest = 0.0"))):
        (m.ROOT / f).write_text(text)
    with tarfile.open(m.BASE206 / "box/box.tar.gz", "w:gz") as tf:
        for f, text in (("draft-zero/data/gorge/pool.tsv", "id\nd1\n"),):
            i = tarfile.TarInfo(f"mtg-rl/{f}")
            i.size = len(text)
            tf.addfile(i, io.BytesIO(text.encode()))
    if engine:
        with tarfile.open(m.ENGINE, "w:gz") as tf:
            i = tarfile.TarInfo("base/libs/liborganic.so")
            i.size = len(engine)
            tf.addfile(i, io.BytesIO(engine))
    t = time.time()
    asked_in_close, close = [], m.Session.close
    posted = lambda: (w / "asked").read_text().split() if (w / "asked").exists() else []   # noqa: E731

    def watched(self, *a, **k):
        n = len(posted())
        try:
            return close(self, *a, **k)
        finally:
            asked_in_close.append(len(posted()) - n)
    m.Session.close, sys.argv[1:] = watched, argv
    try:
        if again:
            try:
                raise AssertionError(f"{name}: the first start ended with {m.main()}")
            except SystemExit as ex:
                assert "it keeps using units" in str(ex), ex
            assert [x["end"] for x in json.loads((w / "machines.json").read_text())] == [None], f"{name}: nothing was left open"
            time.sleep(max(0, float((w / "offline").read_text()) + sum(offline) - time.time()))
        code = m.main()
    except (RuntimeError, SystemExit, subprocess.TimeoutExpired) as ex:
        code = str(ex)
    finally:
        m.Session.close, sys.argv[1:] = close, []
    took = time.time() - t
    end = time.time() + 15
    while self_closed and not (w / "unassigned").exists() and time.time() < end and not all(
            x["end"] for x in json.loads((w / "machines.json").read_text())):
        time.sleep(0.2)
    time.sleep(0.5)
    srv.shutdown()
    subprocess.run(["pkill", "-f", str(w / "content/x300/contact")])   # the stand-in machine's guard
    p = m.OUT.parent / "colab_units.json"
    units = json.loads(p.read_text()) if p.exists() else {"used": 0.0, "sessions": []}
    ms = json.loads((w / "machines.json").read_text())
    if (w / "unassigned").exists():   # it closed itself and nobody has asked about it since
        for x in ms:
            if x["id"] != "other" and not x["end"]:
                x.update(end=float((w / "unassigned").read_text()), self=True)
    mine = [x for x in ms if x["id"] != "other"]
    assert (code == want if isinstance(want, int) else want in str(code)), (name, code)
    assert all(x["end"] for x in mine), f"{name}: a machine of ours is still open: {ms}"
    assert not any(x["end"] for x in ms if x["id"] == "other"), f"{name}: someone else's machine was closed"
    assert bool(self_closed) == any(x.get("self") for x in mine), (name, mine)
    assert "COULD NOT CLOSE" in str(code) or all(s["closed"] for s in units["sessions"]) and units["used"] == units.get("used_before", 0.0), (name, units)
    asked = posted()
    assert not any(asked_in_close), f"{name}: closing asked for a machine"
    assert not mine or asked_in_close, f"{name}: never closed"
    res = json.loads((m.OUT / "result.json").read_text()) if (m.OUT / "result.json").exists() else None
    print(f"PASS {name}: {units['used']} units, {took:.0f} s", flush=True)
    return dict(res=res, units=units["used"], asked=asked, machines=mine, uploaded=(w / "uploads").exists(), took=took)


def started(ago, **kw):
    return {"name": "x300-old", "id": "00000000-0000-0000-0000-00000000abcd", "balance": 100.0, "used": 0.0, "closed": None,
            "opened": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago)), **kw}


def marks():
    """run_300's marks one by one."""
    import run_300 as r
    row = lambda arm, sec, **k: {"arm": arm, "update_s": sec, "train_s": sec, "wait_s": 0, "rows": 3e5, "entropy": .25,   # noqa: E731
                                 "learner_queue_s": 1, "switches_ok": True, **k}
    today = [row("A", 25.4), row("A", 25.6), row("A", 25.8)]
    s = r.summary([*today, row("X", 23.5), row("X", 23.7), row("X", 23.9)])
    assert s["keep"] and s["update_x"] == 1.08 and s["update_x_95"][0] > 1.05, s
    keep = lambda *x: r.summary([*today, *(row("X", *a) if isinstance(a, tuple) else a for a in x)])["keep"]   # noqa: E731
    assert not keep((24.5,), (24.5,), (24.6,))                         # under 1.05x
    assert not keep((20,), (23,), (28,))                               # too uneven to tell from no gain
    assert not keep((23.5,), (23.5,))                                  # a run missing
    assert not keep((23.5,), (23.5,), row("X", 23.5, switches_ok=False))
    assert not keep(*[row("X", 23.5, rows=2.7e5)] * 3) and not keep(*[row("X", 23.5, entropy=.27)] * 3)
    on = {"build": {"leanrow": "1", "avx512": "1"}, "sched": {"play_nice": [19]}}
    assert r.switched(on, "X") and not r.switched(on, "A") and not r.switched({"build": {}, "sched": {}}, "X")
    assert r.switched({"build": {"leanrow": "", "avx512": "0"}, "sched": {}}, "A")
    print("PASS the marks", flush=True)


def main():
    marks()
    r = case("all six runs", 0)
    if r:
        s = r["res"]["summary"]
        assert "".join(a["arm"] for a in r["res"]["arms"]) == "AXXAAX" and r["res"]["phase"] == "done", r["res"]
        assert s["keep"] and 1.17 < s["update_x"] < 1.19 and len(r["asked"]) == 1, s
    case("wrong GPU", "asked for L4", gpu="Tesla T4, 0, 0")
    # 1. the machine is guarded before anything is uploaded, and the upload has a deadline
    r = case("a slow upload is cut off", "did not finish in", upload_s=30, UPLOAD_MIN=0.05, GUARD_S=600)
    assert not r or r["took"] < 15, r
    r = case("the Mac dies during the upload: closes itself", "it closes itself", upload_s=60, offline=(2, 25), self_closed=True, UPLOAD_MIN=0.1)
    assert not r or r["machines"][0]["end"] - r["machines"][0]["t"] < 9, r
    r = case("the hard limit holds without the Mac", "it closes itself", offline=(2.5, 25), arm_s=5, self_closed=True, GUARD_S=30, HARD_MIN=0.15, NEED_MIN=0, ARMS_MIN=0, COPY_MIN=0)
    assert not r or r["machines"][0]["end"] - r["machines"][0]["t"] < 16, r
    # the network goes after the machine opened and before it was guarded: nothing but this controller can close it
    r = case("no network before the guard is set, for longer than eight tries: closed by the controller", "no network", offline=(0, 12))
    assert not r or not r["uploaded"] and 12 <= r["machines"][0]["end"] - r["machines"][0]["t"] < 16, r
    r = case("the same, until the controller gives up: the next start closes it first", 0, offline=(0, 8), close_h=0.001, again=True)
    assert not r or len(r["machines"]) == 2 and r["machines"][0]["end"] <= r["machines"][1]["t"], r
    slow = dict(GUARD_S=600, LOST_S=200, CALL_S={"guard": 1, "check": 1, "start": 1})
    r = case("the first guard, check and start calls hang: the test still runs", 0, hang=[0, 2, 4], **slow)
    case("the guard call hangs every time: closed, nothing uploaded", "timed out", hang=[0, 1, 2], **slow)
    case("no time left for every arm: not started", "set-up took too long", ARMS_MIN=41)
    # 2. a machine that opens although its request failed
    r = case("opens late, is taken and used", 0, new=["late:0.5"])
    assert not r or len(r["machines"]) == 1 and len(r["asked"]) == 1, r
    r = case("opens after the last request: found and closed", 2, new=["late:1.5"], ALLOC_H=0)
    assert not r or len(r["machines"]) == 1 and not r["uploaded"], r
    r = case("no L4 free, nothing opens", 2, new=["503"], ALLOC_H=0.0006)
    assert not r or not r["machines"] and r["units"] == 0, r
    r = case("no L4 free, and someone else's opens: left alone", 2, new=["503"], ALLOC_H=0.0006, other=1.5)
    assert not r or not r["machines"], r
    case("someone else's opens as the request fails: only ours is closed", 2, new=["late:0.5"], ALLOC_H=0, other=0.5)
    r = case("the same, with L4s free again while closing: closing opens nothing", 2, new=["late:2", "ok"], ALLOC_H=0, other=0.3)
    assert not r or len(r["machines"]) == len(r["asked"]) == 1, r
    r = case("our request failed for good, someone else's is open, L4s are free: closing opens nothing", 2, new=["503", "ok"], ALLOC_H=0, other=0.3)
    assert not r or not r["machines"] and len(r["asked"]) == 1, r
    case("someone else's opens together with ours: only ours is closed", "at the same time", other_too=True)
    r = case("someone else's is open already: nothing is asked for", "another Colab machine is open", other=0)
    assert not r or not r["asked"], r
    for how in ({"keeps_id": False}, {"posts": False}):
        r = case(f"the colab tool has changed {how}: nothing is asked for", "has changed", **how)
        assert not r or not r["asked"], r
    for argv, want in ((["check"], 0), (["chekc"], 1), (["check", "x"], 1), (["selftest"], 1)):
        r = case(f"arguments {argv}: nothing is asked for", want, argv=argv)
        assert not r or not r["asked"], r
    # 3. a machine that can't close itself
    for why, addr in (("no management address", ""), ("doesn't answer", "127.0.0.1:9")):
        r = case(f"can't close itself ({why}): closed, nothing uploaded", why, addr=addr)
        assert not r or not r["uploaded"], r
    # 4. every try counts under the one cap
    r = case("a second run after 1 unit: refused", 2, ledger={"used": 1.0, "used_before": 1.0, "sessions": [started(9000, used=1.0, closed="x")]})
    assert not r or not r["asked"] and r["units"] == 1.0, r
    r = case("a second run after 0.4 units", 0, ledger={"used": 0.4, "used_before": 0.4, "sessions": [started(9000, used=0.4, closed="x")]})
    assert not r or 0.4 <= r["units"] < 0.5, r
    r = case("a try cut off an hour ago: counted in full, refused", 2, ledger={"used": 0.0, "used_before": 0.0, "sessions": [started(3600)]})
    assert not r or not r["asked"] and r["units"] == 1.91, r
    r = case("a try cut off 5 minutes ago, still open: closed, counted", 0, ledger={"used": 0.0, "used_before": 0.0, "sessions": [started(300)], "still_open": True})
    assert not r or len(r["machines"]) == 2 and 0.22 < r["units"] < 0.4, r
    r = case("units run out: closed, what was measured kept", 2, per_s=0.4, arm_s=1.5)
    assert not r or m.OPERATING - 0.01 <= r["units"] < m.OPERATING + 0.8, r   # a poll here costs 0.2 units, really 0.02
    case("206 has used too much", 2, spent=48.5)
    # the rest
    r = case("the first run fails: the test ends, failure", 1, fail_arm=0)
    assert not r or len(r["res"]["arms"]) == 1 and not r["res"]["summary"]["keep"], r
    case("a later run fails: failure", 1, fail_arm=3)
    case("the last copy fails three times, then works", 0, bad_downloads=[0, 1, 2], POLL_S=5, GUARD_S=600)
    case("nothing can be copied: failure", 1, bad_downloads=list(range(99)), GUARD_S=600)   # as above: four tries take longer than the 4-s guard on a busy machine
    for r in (case("303's engine is missing", 1, engine=None),
              case("302's engine instead of 303's", "no ORGANIC_AVX512", engine=b"ORGANIC_LEANROW")):
        assert not r or not r["asked"], r   # found out before a machine is open
    case("the Mac goes quiet: the machine closes itself", "it closes itself", arm_s=5, offline=(3, 20), self_closed=True)
    print("ok")


if __name__ == "__main__":
    t = time.time()
    main()
    print(f"{time.time() - t:.0f} s")
