"""python organic/test_334.py [part of a case's name]   (two minutes, or run several cases side by side; no engine, GPU or Colab): exp 334's supervisor on a stand-in trainer,
its controller on 300's stand-in colab tool with the real machine side, its scoring plan and its reading."""
import argparse
import calendar
import hashlib
import http.server
import io
import json
import os
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

ORG = Path(__file__).resolve().parent
ONLY, sys.argv = sys.argv[1] if len(sys.argv) > 1 else "", ["test_334.py"]
sys.path.insert(0, str(ORG))
sys.path.insert(0, str(ORG / "cloud"))
import read_334 as rd  # noqa: E402
import test_colab_300 as t3  # noqa: E402
import test_watch_206 as t2  # noqa: E402
import watch_334 as w  # noqa: E402
import colab_334 as k  # noqa: E402

t6, m, c, w2 = t3.t6, t3.m, t3.c, w.w
BUILD = {"build": {"lib_sha": "abc", "gonet": "vec", "leanrow": "1", "avx512": "1"}}


def row(few=True, **x):
    return {**BUILD, "compile": {"few_ops": few}, **x}


MATCHES = []   # what the last run played


def go(plans, goal=1000, gate=0, scores=(0.6, 0.6), floor=0.0, hours=1, out=None, gradients=True, flat=0, late=0.51, curve=()):
    d = Path(out or tempfile.mkdtemp())
    a = argparse.Namespace(out=str(d), init=str(d / "init.pt"), device="cpu", goal=goal, target=floor / w2.SLOW, gate=gate, gate_min=0.505, gate_pairs=10,
                           games=10, play_threads=1, seed=1, poll=0.02, hours=hours, lib_sha="abc", minibatch=0, fdn_pool="", save_every=1,
                           flat=flat, flat_min=0.503, flat_pairs=5, curve=100)
    Path(a.init).write_text("the start")
    w2.CURVE = list(curve)
    r, used = w.Run(a), []
    matches = MATCHES
    matches.clear()
    r.export = lambda pt: Path("x")
    r.gradients = lambda: gradients

    def command(seg, init, go_, updates):
        used.append(dict(r.cfg))
        return [sys.executable, "-c", t2.FAKE, str(seg), json.dumps(plans[len(used) - 1]), str(updates)]
    r.command = command
    real = subprocess.run

    def played(cmd, **kw):   # the check's two matches
        if cmd[:2] != ["bash", "organic/raw_match.sh"]:
            return real(cmd, **kw)
        s = scores[cmd[2] == "gate-mh3"] if cmd[2].startswith("gate") else late
        assert (kw["env"]["MATCH_DECK_POOL"] == w.MH3) == cmd[2].endswith("mh3") and Path(cmd[3]).exists() and Path(cmd[4]).exists(), cmd
        matches.append((cmd[2], Path(cmd[3]).stem, Path(cmd[4]).stem, cmd[6]))
        (d / "match").mkdir(exist_ok=True)
        (d / "match" / f"{cmd[2]}_s{cmd[6]}.json").write_text(json.dumps({"score": s, "ci95": 0.003, "pairs": 10}))
    w.subprocess.run = played
    try:
        code = r.main()
    finally:
        w.subprocess.run = real
        if r.child and r.child.poll() is None:
            os.killpg(r.child.pid, signal.SIGKILL)
    return code, r.st, json.loads((d / "progress.json").read_text()), used


def supervisor():
    w2.MIN_UPD, w2.MIN_S, w2.WINDOW_S, w2.STALL_S = 3, 0.1, 0.4, 1.0
    ok = [[.01, 10, row()]]
    plain = [[.01, 10, row(few=False)]]
    dies = [[.01, 10, row()]] * 20 + [["no", 10, {}]]   # sleep("no") ends the trainer after 200 games
    dies_plain = [[.01, 10, row(few=False)]] * 20 + [["no", 10, {}]]
    x, s, p, u = go([ok])
    assert (x, s["phase"], p["games"], u[0]["few"]) == (0, "done", 1000, True), (x, s)
    x, s, p, u = go([dies, ok])
    assert (x, p["games"], [z["few"] for z in u]) == (0, 1000, [True, True]) and p["faults"][0]["games"] == 200, (s, p)
    x, s, p, u = go([dies, dies, plain])
    assert (x, p["games"], [z["few"] for z in u]) == (0, 1000, [True, True, False]) and len(p["faults"]) == 2, (s, p)
    d = tempfile.mkdtemp()
    x, s, p, u = go([dies, dies, dies_plain], out=d)
    assert (x, s["phase"], p["games"]) == (3, "stopped", 600), (s, p)
    x, s, p, u = go([[[60, 10, row()]], ok])   # hangs
    assert x == 0 and p["faults"][0]["why"] == "stall", s
    x, s, p, u = go([[[.05, 10, row()]]], floor=1.8e6)
    assert (x, s["phase"], len(u)) == (3, "too slow", 1), s
    for bad, why in ((row(few=False), "wrong learner"), ({**row(), "build": {**BUILD["build"], "lib_sha": "other"}}, "wrong engine"),
                     ({**row(), "build": {**BUILD["build"], "avx512": "0"}}, "avx512"), (row(v_loss=float("nan")), "v_loss"), (row(entropy=.5), "entropy")):
        x, s, p, u = go([[[.01, 10, row()]] * 10 + [[.01, 10, bad]]])
        assert x == 3 and why in s["why"], (why, s)
    x, s, p, u = go([ok, ok], gate=500)
    assert (x, p["games"], len(u)) == (0, 1000, 2) and p["gate"]["games"] == 500, s
    for scores in ((0.504, 0.505), (0.489, 0.6)):   # the average, then one set
        d = tempfile.mkdtemp()
        x, s, p, u = go([ok], gate=500, scores=scores, out=d)
        assert (x, p["games"]) == (3, 500) and "check at" in s["why"], s
    assert go([ok, ok], gate=500, scores=(0.495, 0.516))[0] == 0
    pr = json.loads((Path(d) / "progress.json").read_text())   # a machine lost during the check: the next one plays it first
    del pr["gate"]
    (Path(d) / "progress.json").write_text(json.dumps(pr))
    x, s, p, u = go([ok], gate=500, out=d)
    assert (x, p["games"], len(u)) == (0, 1000, 1) and p["gate"]["games"] == 500, s
    grid = range(100, 1100, 100)   # the check whether the saves still improve: 800 and 700 games against 400 and 300
    d = tempfile.mkdtemp()
    x, s, p, u = go([ok, ok], flat=800, curve=grid, out=d)
    f = p["flat"]
    near = [abs(g - want) for z, w_ in zip(("fdn0", "mh30", "fdn1", "mh31"), [(800, 400)] * 2 + [(700, 300)] * 2) for g, want in zip(f[z]["saves"], w_)]
    assert (x, p["games"], len(u)) == (0, 1000, 2) and max(near) <= 40, (s, f)
    assert [z[1] == "latest" for z in MATCHES] == [True, True, False, False] and len({z[3] for z in MATCHES}) == 4, MATCHES
    x, s, p, u = go([ok], flat=800, curve=grid, late=0.5025)
    assert (x, p["games"]) == (3, 800) and "stopped improving" in s["why"], s
    assert go([ok, ok], flat=800, curve=grid, late=0.5035)[0] == 0
    x, s, p, u = go([ok, ok], flat=800)   # no saves: said, not guessed
    assert x == 0 and p["flat"]["skipped"], p
    x, s, p, u = go([ok] * 3, gate=500, flat=800, curve=grid)
    assert (x, len(u), len(MATCHES)) == (0, 3, 6), s
    assert go([ok], gradients=False)[1]["why"].startswith("the gradient check failed")
    x, s, p, u = go([ok], goal=10 ** 6, hours=1.5 / 3600)
    assert x == 3 and s["why"] == "out of time", s
    print("PASS the supervisor", flush=True)


def reading():
    d = Path(tempfile.mkdtemp())
    (d / "run/curve").mkdir(parents=True)
    for i in range(1, 33):
        (d / f"run/curve/g{250_000 * i + 700:08d}.pt").write_text("")
    (d / "run/curve/gate02000700.pt").write_text("")
    rd.plan(d / "run", d / "s")
    rows = [x.split("\t") for x in (d / "s/plan.tsv").read_text().splitlines()]
    assert len(rows) == 19 and len({(r[4], r[5]) for r in rows if r[0].startswith("late")}) == 12, rows
    sv = json.loads((d / "s/saves.json").read_text())
    assert [x[0] for x in sv] == [8000700, 7750700, 7500700] and sv[0][1] == 4000700 and len({x[1] for x in sv}) == 3 and all(3.4e6 < x[1] < 4.3e6 for x in sv), sv
    for share, want in ((1.0, "steady growth fits"), (0.5, "still growing, slower"), (0.0, "no growth"), (-1.0, "lost strength")):
        for tag, _, _, pairs, seed, s in rows:
            i = int(tag.split("-")[0][-1]) if tag != "a9-fdn" else 0
            g, h = (x / 1e6 for x in sv[i])
            e = share * (rd.gain(g, s) - rd.gain(h, s)) if tag.startswith("late") and "start" not in tag else 5.0
            (d / f"s/{tag}_s{seed}.json").write_text(json.dumps({"score": 1 / (1 + 10 ** (-e / 400)), "ci95": 1.96 * .24 / int(pairs) ** .5}))
        rd.read(d / "s")
        got = json.loads((d / "s/result.json").read_text())["reading"]
        assert got.startswith(want), (share, got)
    print("PASS the plan of the matches and their reading", flush=True)


STANDIN = r"""import json, os, sys, time
from pathlib import Path
a = sys.argv; get = lambda x: a[a.index(x) + 1]
R = Path(get("--out")); (R / "curve").mkdir(exist_ok=True); p = R / "progress.json"; goal = int(get("--goal"))
assert Path(get("--init")).read_text() == "start" and get("--lib-sha") and float(get("--hours")) > 0
assert os.environ["ORGANIC_SET"] == "fdnblbmh3" and Path(os.environ["GORGE_CARDS"], "t/x").read_text() == "card"
assert Path("draft-zero/data/gorge/decks/h1.json").exists() and "h1" not in Path("draft-zero/data/gorge/pool.tsv").read_text()
how = json.loads(Path("organic/how.json").read_text())
g = json.loads(p.read_text())["games"] if p.exists() else 0
if g: assert (R / "latest.pt").read_text() == str(g)
if 2_000_000 <= g <= 4_000_000: assert (R / "curve/g02000000.pt").exists(), "the check at 4M games needs the older saves"
def st(phase, **k): (R / "s.tmp").write_text(json.dumps({"phase": phase, "games": g, "goal": goal, "rate": 650000., "updated": time.time(), **k})); (R / "s.tmp").replace(R / "state.json")
if how.get("dies"): sys.exit("broken")
t = time.time()
while g < goal:
    time.sleep(.5); g += 500_000
    (R / "latest.pt").write_text(str(g)); (R / "curve" / f"g{g:08d}.pt").write_text("x"); p.write_text(json.dumps({"games": g}))
    st("training")
    if g == how.get("hangs"): time.sleep(999)
    if how.get("stops") and g >= how["stops"]: st("stopped", why="the check"); sys.exit(3)
st("done", why="done")
"""


@t6.ending
def case(name, want, games=8_000_000, per_s=0.01, lost=(), offline=None, how=None, new=("ok",), bad=None, balance_ok=True, again=False, fault=None, start_s=600, silent_s=3600, guard_s=5):
    if ONLY not in name:
        return None
    d = Path(tempfile.mkdtemp())
    srv = http.server.HTTPServer(("127.0.0.1", 0), t3.Management)
    srv.box = d
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    t6.OPEN.append((srv, d))
    plan = dict(addr=f"127.0.0.1:{srv.server_port}", rate=2.73, per_s=per_s, new=new, other_too=False, other_after=None, offline=offline, hang=[], upload_s=0, bad_downloads=[])
    (d / "plan.json").write_text(json.dumps(plan))
    (d / "machines.json").write_text("[]")
    files = {"fake/torch.py": t6.TORCH, "pkg/colab_cli/__init__.py": "", "pkg/colab_cli/commands/__init__.py": "", "pkg/colab_cli/cli.py": t3.MAIN % dict(w=str(d)),
             "pkg/colab_cli/client.py": t3.CLIENT.replace("POST", '"POST"'), "pkg/colab_cli/commands/session.py": t3.SESSION % "uuid.uuid4()",
             "colab": f"#!{sys.executable}\nfrom colab_cli.cli import main\nmain()\n", "nvidia-smi": "#!/bin/sh\necho 'Tesla L4, 90, 5000'\n",
             "tree/organic/env.py": t6.ENV, "tree/organic/watch_334.py": STANDIN, "tree/organic/how.json.py": "", "tree/organic/raw_match.sh": "",
             "tree/organic/cloud/x.py": "", f"tree/{k.SEALED}": "", "tree/start.pt": "start",
             f"tree/{k.HELD_OUT}": json.dumps({"eval_decks": ["/elsewhere/h1.json"]}), "tree/draft-zero/data/gorge/decks/h1.json": "{}",
             "tree/draft-zero/data/gorge/pool.tsv": "id\tsplit\nd1\ttrain\nh1\teval\n", "tree/draft-zero/data/gorge/decks/d1.json": "{}",
             "tree/draft-zero/data/gorge-mh3/pool.tsv": "id\tsplit\ne1\teval\n", "tree/draft-zero/data/gorge-mh3/decks/e1.json": "{}"}
    # the machine only gets .py files, the setup and raw_match.sh: the stand-in's orders travel inside its own file
    files["tree/organic/watch_334.py"] = STANDIN.replace('json.loads(Path("organic/how.json").read_text())', repr(how or {}))
    if bad == "deck":
        files[f"tree/{k.SEALED}"] = "deck\td1\nd1\tWU\n"
    for f, text in files.items():
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(text)
    for f in ("colab", "nvidia-smi"):
        (d / f).chmod(0o755)
    tree = d / "tree"
    with tarfile.open(tree / "eng.tgz", "w:gz") as tf:
        for f, b in (("base/libs/liborganic.so", b"x"), ("base/cards/t/x", b"card")):
            i = tarfile.TarInfo(f)
            i.size = len(b)
            tf.addfile(i, io.BytesIO(b))
    h = lambda p: hashlib.sha256((tree / p).read_bytes()).hexdigest()   # noqa: E731
    (tree / "organic/setup_334.json").write_text(json.dumps({"start": "start.pt", "start_sha256": h("start.pt"), "engine": "eng.tgz",
                                                             "engine_sha256": h("eng.tgz") if bad != "engine" else "0", "engine_needs": ["x"], "train_flags": [], "match_extra": {}}))
    if bad == "start":
        (tree / "start.pt").write_text("other")
    os.environ.update(PYTHONPATH=str(d / "pkg"), NO_AVX512_OK="1")
    c.COLAB, c.UP_WAIT_S, c.CLOSE_WAIT_S, c.CLOSE_MAX_S, c.CLOSE_H = str(d / "colab"), 0.1, 0.1, 0.3, 24
    k.ROOT, k.SETUP, k.BASE, c.STATUS = tree, tree / "organic/setup_334.json", tree / "organic/runs/334-scaling", d / "status.json"
    for x, v in t3.REAL.items():
        setattr(m, x, v)
    k.GUARD_S, k.ALLOC_H = guard_s, 0.002
    real = k.configure

    def configure():   # the real one, then a quicker clock
        real()
        m.GUARD_S, m.RETRY_S, m.CHECK_S, m.LATE_S = guard_s, 0.5, 0.2, 1
        c.POLL_S, c.UNITS_S, c.SYNC_S, c.LOST_S = 0.4, 0.5, 1, 4
    k.configure, k.PAUSE_S, k.LAST_COPY_S, k.TRIES_GUARDED, k.USAGE_WAIT_S = configure, 0.1, 2, 60, 0.1
    real_script, real_remote, real_sync = k.remote_script, c.Session.remote, c.Session.sync

    def script(to):   # shorter patience
        real_script(to)
        text = to.read_text()
        assert text.count("START_S, SILENT_S = 600, 3600") == 1
        to.write_text(text.replace("START_S, SILENT_S = 600, 3600", f"START_S, SILENT_S = {start_s}, {silent_s}"))
    k.remote_script = script
    undo = fault(real_remote, real_sync) if fault else None
    if not balance_ok:
        k_usage, k._usage = k._usage, lambda: (30.0, 0.0, 0)
    stopper = threading.Event()

    def lose():   # Colab ends the machine so many seconds after it opened
        for s in lost:
            while not stopper.wait(0.1) and not any(not x["end"] for x in json.loads((d / "machines.json").read_text())):
                pass
            if stopper.wait(s):
                return
            for p in (d / "content").glob("x300/pid"):
                try:
                    os.killpg(int(p.read_text()), signal.SIGKILL)
                except OSError:
                    pass
            subprocess.run(["pkill", "-9", "-f", str(d / "content/x300/contact")])
            ms = json.loads((d / "machines.json").read_text())
            for x in ms:
                x["end"] = x["end"] or time.time()
            (d / "m.tmp").write_text(json.dumps(ms))
            (d / "m.tmp").replace(d / "machines.json")
            subprocess.run(["rm", "-rf", str(d / "content")])
    threading.Thread(target=lose, daemon=True).start()
    sys.argv[1:] = []
    try:
        code = k.main()
        if again:
            code = k.main()
    except (RuntimeError, SystemExit, subprocess.TimeoutExpired) as ex:
        code = str(ex)
    finally:
        stopper.set()
        k.configure, k.remote_script, c.Session.remote, c.Session.sync = real, real_script, real_remote, real_sync
        if undo:
            undo()
        if not balance_ok:
            k._usage = k_usage
    time.sleep(0.3)
    p, ledger = k.BASE / "run/progress.json", k.BASE / "colab_units.json"
    got = json.loads(p.read_text())["games"] if p.exists() else 0
    u = json.loads(ledger.read_text()) if ledger.exists() else {"used": 0, "sessions": []}
    ms = json.loads((d / "machines.json").read_text())
    if (d / "unassigned").exists():
        for x in ms:
            x["end"] = x["end"] or 1
    assert code == want if isinstance(want, int) else want in str(code), (name, code)
    assert got >= games and (games or not got), (name, got, u)
    assert all(x["end"] for x in ms) and all(x["closed"] for x in u["sessions"]), (name, ms, u)
    print(f"PASS {name}: {u['used']} units, {got} games, {len(ms)} machines", flush=True)
    return dict(units=u, machines=ms, games=got, uploads=(d / "uploads").exists())


def once(action, reaches):
    """The first call of this kind gets no answer. reaches: the machine did get it."""
    def fault(remote, sync):
        seen = []

        def call(self, a, timeout=90, **env):
            if a == action and not seen:
                seen.append(1)
                if reaches:
                    remote(self, a, timeout, **env)
                raise subprocess.TimeoutExpired("colab", timeout)
            return remote(self, a, timeout, **env)
        c.Session.remote = call
    return fault


def no_last_copy(tries):
    """The copies of a finished run fail so many times."""
    def fault(remote, sync):
        n = []

        def copy(self):
            if remote(self, "status")["state"]["phase"] == "done" and len(n) < tries:
                n.append(1)
                raise RuntimeError("download timed out")
            return sync(self)
        c.Session.sync = copy
    return fault


def no_copy_from_the_first(remote, sync):
    """A finished run never comes back from the first machine, however often it is asked."""
    first = []

    def copy(self):
        first[:] = first or [self.name]
        if self.name == first[0] and remote(self, "status")["state"]["phase"] == "done":
            raise RuntimeError("download timed out")
        return sync(self)
    c.Session.sync = copy


def usage_hangs(remote, sync):
    """Every other balance call fails."""
    real, n = k._usage, []

    def usage():
        n.append(1)
        if len(n) % 2:
            raise subprocess.TimeoutExpired("colab usage", 60)
        return real()
    k._usage = usage
    return lambda: setattr(k, "_usage", real)


def second_upload_fails(remote, sync):
    real, n = m.upload, []

    def upload(*a):
        n.append(1)
        if len(n) == 2:
            m.upload = real
            raise RuntimeError("the upload did not finish in 15 minutes")
        return real(*a)
    m.upload = upload


def controller():
    r = case("to the goal on one machine", 0)
    assert not r or len(r["machines"]) == 1
    r = case("lost twice: goes on from the last copy", 0, lost=[6, 3])
    assert not r or len(r["machines"]) == 3
    r = case("no L4 at first", 0, new=["503", "503", "ok"])
    r = case("no L4 at first, and half of the balance calls hang", 0, new=["503", "503", "ok"], fault=usage_hangs, lost=[6])
    assert not r or len(r["machines"]) == 2, r
    r = case("no L4 at all", k.NO_MACHINE, new=["503"], games=0)   # the queue asks again later
    r = case("the units run out", 2, per_s=8.0, games=500_000)
    assert not r or k.OPERATING <= r["units"]["used"] < k.OPERATING + 12, r   # a poll here costs several units, really 0.05
    r = case("a stop rule", 3, how={"stops": 2_000_000}, games=2_000_000)
    r = case("the training program dies at once: two machines, then it stops", 1, how={"dies": True}, games=0)
    assert not r or len(r["machines"]) == 2, r
    r = case("the start never reaches the machine: a new one", 0, fault=once("start", False), start_s=3)
    assert not r or len(r["machines"]) == 2, r
    r = case("the start works, its answer is lost: the same machine", 0, fault=once("start", True), start_s=3)
    assert not r or len(r["machines"]) == 1, r
    r = case("the supervisor hangs: a new machine", 0, how={"hangs": 2_000_000}, silent_s=4)
    assert not r or len(r["machines"]) == 2, r
    r = case("the last copy fails five times, then works", 0, fault=no_last_copy(5), guard_s=90)   # 206's four tries wait 10 s each
    assert not r or len(r["machines"]) == 1, r
    r = case("the last save never comes: a new machine trains it again", 0, fault=no_copy_from_the_first, guard_s=90)
    assert not r or len(r["machines"]) == 2, r
    r = case("the second machine can't be set up: a third", 0, lost=[6], fault=second_upload_fails)
    assert not r or len(r["machines"]) == 3, r
    for bad in ("engine", "start", "deck"):
        r = case(f"a wrong {bad}: no machine", 1, bad=bad, games=0)
        assert not r or not r["machines"], r
    r = case("too few units on the account: no machine", 2, balance_ok=False, games=0)
    assert not r or not r["machines"], r
    r = case("a short outage costs nothing", 0, offline=(5, 2))
    assert not r or len(r["machines"]) == 1, r
    r = case("started again after the goal: no second machine", 0, again=True)
    assert not r or len(r["machines"]) == 1, r


def ledger():
    """A machine that was cut off counts up to its guard's limit, not for all the time since."""
    d = Path(tempfile.mkdtemp())
    c.LEDGER, k.GUARD_S, m.HARD_MIN = d / "l.json", 1800, k.MACHINE_MIN
    at = lambda ago: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago))   # noqa: E731
    for guarded, least, most in ((True, 2.73 * 2 + 1.5, 2.73 * 2 + 1.7), (False, 27.2, 27.4)):
        c.LEDGER.write_text(json.dumps({"used_before": 1.0, "checked": at(8 * 3600), "sessions": [{"name": "x", "id": "i", "opened": at(10 * 3600), "balance": 100., "used": 5.4, "closed": None, "guarded": guarded}]}))
        u = k.Units()
        assert least <= u.used() - 1 <= most and u.left_open and m.HARD_MIN == k.MACHINE_MIN, u.used()
        used = u.used()
        u.settle(100. - used + 1 if guarded else 72.)
        assert abs(u.used() - used) < 0.02 and "left" not in u.d["sessions"][-1], u.used()
    # started again while the machine still lives: counted up to now, then for as long as it did live
    c.LEDGER.write_text(json.dumps({"used_before": 1.0, "checked": at(60), "sessions": [{"name": "x", "id": "i", "opened": at(3600), "balance": 100., "used": 2.6, "closed": None, "guarded": True}]}))
    u = k.Units()
    assert 2.7 <= u.used() - 1 <= 2.8, u.used()
    real = time.time
    time.time = lambda: real() + 7200
    try:
        u.settle(97.)
    finally:
        time.time = real
    assert 2.73 * 1.55 <= u.used() - 1 <= 2.73 * 1.6, u.used()   # 59 minutes, then the guard's 30 and 5 to spare
    # five hours of training, then seven without a network: `heard` counts, not the ledger's last line
    c.LEDGER.write_text(json.dumps({"used_before": 0.0, "checked": at(60), "sessions": [{"name": "x", "id": "i", "opened": at(12 * 3600), "heard": at(7 * 3600), "balance": 100., "used": 15.2, "closed": None, "guarded": True}]}))
    u = k.Units()
    u.settle(84.)
    assert 15.1 <= u.used() <= 15.4, u.used()
    # stopped while it waited for an L4: nothing was ever open
    c.LEDGER.write_text(json.dumps({"used_before": 3.0, "checked": at(8 * 3600), "sessions": [{"name": "x", "id": "i", "opened": at(8 * 3600), "balance": 100., "used": 0., "closed": None, "guarded": False}]}))
    u = k.Units()
    u.settle(100.)
    assert u.used() == 3.7, u.used()
    # no guard yet, started again after 2 minutes, and closing takes an hour: that hour counts, by the balance
    c.LEDGER.write_text(json.dumps({"used_before": 0.0, "checked": at(120), "sessions": [{"name": "x", "id": "i", "opened": at(120), "balance": 100., "used": 0., "closed": None, "guarded": False}]}))
    u = k.Units()
    time.time = lambda: real() + 3600
    try:
        u.settle(97.18)
    finally:
        time.time = real
    assert 2.8 <= u.used() <= 2.9, u.used()
    u = k.Units()
    u.open("y", 100., "i")
    u.contact -= 600
    u.save()
    assert abs(calendar.timegm(time.strptime(json.loads(c.LEDGER.read_text())["sessions"][-1]["heard"], "%Y-%m-%dT%H:%M:%SZ")) - time.time() + 600) < 3
    print("PASS a machine that was cut off is counted", flush=True)


if __name__ == "__main__":
    t = time.time()
    if not ONLY:
        supervisor(), reading(), ledger()
    controller()
    print(f"ok, {time.time() - t:.0f} s")


def test_a_gradient_check_failing_on_216_is_tried_on_the_images_torch(monkeypatch):
    """PyTorch 2.16 (torch216.py) failing 334's check must not end a paid run that the image's torch would finish."""
    on = []
    monkeypatch.setattr(w.torch216, "use", lambda: on.append(True) or True)
    monkeypatch.setattr(w.torch216, "off", on.clear)
    def check():
        on_216 = bool(on)
        checks.append(on_216)
        return not on_216
    checks = []
    d = Path(tempfile.mkdtemp())
    r = w.Run(argparse.Namespace(out=str(d), init=str(d / "init.pt"), goal=0, hours=1, lib_sha="", gate=0, flat=0, save_every=1, curve=100))
    r.gradients = check
    r.stop = lambda phase, why: (phase, why)
    assert r.main()[0] == "done" and checks == [True, False]
