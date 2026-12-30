"""python organic/test_swap_206.py [WORDS]   (about 3 minutes; no Colab): swap_206.py on test_colab_206.py's stand-in machine, with the
real controller, the real watcher (watch_206.py) and a stand-in trainer and profiler. WORDS: only the cases with them."""
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

import test_colab_206 as t

ORG = Path(__file__).resolve().parent
sys.path.insert(0, str(ORG / "cloud"))
import swap_206

c = t.c
TRAINER = r"""import json, os, sys, time
from pathlib import Path
a = dict(zip(sys.argv[1::1], sys.argv[2::1]))
R = Path(a["--run"]); (R / "ckpt").mkdir(parents=True)
W = Path(a["--init"]).read_text().replace("x", "200000")   # weights: the games they were trained on
(R.parent / "log.txt").open("a").write(json.dumps({"begin": W, "seg": R.name, "fast": a.get("--fast-gather"), "init": a["--init"]}) + "\n")
MODE = "%s"
if MODE == "broken": time.sleep(1.5); sys.exit("ImportError: made up")   # the real one needs 5 s or more to fail: at once, the watcher gives up before the swap sees it
(R / "config.json").write_text(json.dumps({"args": {"fast_gather": int(a.get("--fast-gather", 0))}}))
g, n, t0 = 0, int(a["--games"]), time.time()
for u in range(int(a["--updates"])):
    time.sleep(3 if MODE == "slow" else 0.4)
    if MODE == "stuck": time.sleep(999)
    g += n
    row = dict(update=u, games=g, wall_h=(time.time() - t0) / 3600, wait_s=0.1, train_s=0.1, wait_cores=1, rows=9, kl=0.001, entropy=0.2, v_loss=0.1, pi_loss=0.1, grad_norm=0.1, loss=0.1)
    (R / "ckpt" / f"u{u:05d}.pt").write_text(str(int(W) + g))
    with open(R / "log.jsonl", "a") as f: f.write(json.dumps(row) + "\n")
    if (R / "STOP").exists(): break
time.sleep(0.3)
(R / "final.pt").write_text(str(int(W) + g))
"""
PROF = r"""import json, os, sys, time
from pathlib import Path
D = Path(sys.argv[-1])
if sys.argv[1] == "--fetch":
    if "%s" == "nofetch": sys.exit("no download")
    D.mkdir(); (D / "tools.json").write_text(json.dumps({"nsys": "n", "py-spy": "s"})); sys.exit()
if sys.argv[1] in ("--sweep", "--read"): sys.exit()
(D / "summary.txt").write_text(Path(os.environ["PROF_INIT"]).read_text() + os.environ["PROF2_NSYS"])
time.sleep(999 if "%s" == "hang" else 1.5)
"""
VM = """#!/bin/bash
echo "import json, os; json.dump(dict(os.environ), open('../environ.json', 'w'))" | $PY -
exec $PY organic/watch_206.py run --out organic/runs/206-long-horizon/run --init organic/runs/206-long-horizon/run/latest.pt \\
  --poll 0.2 --gate 0 --goal 2400000 --games 40000 --play-threads 1 ${VM_ARGS:-}
"""
STUB = "def export(m, p): p.write_text('x')\n"
MODEL = "class M:\n    eval = lambda s: s\ndef load(*a): return M()\n"
ENV = t.ENV.replace("def __init__(self, decks, batch): pass", "spec = None\n    def __init__(self, decks, batch): pass")
FAST = dict(deadline_s=30, stop_s=10, fetch_s=10, prof_s=4, grace_s=1, start_s=12, back_s=12, close_s=6, margin_s=1, updates=3, back_updates=2, floor=1000, poll_s=0.1)


def case(name, want, new="", old="", prof="", profile=True, limits=(), offline=None, games=2_400_000, machines=1, guard=8):
    if not all(w in name for w in sys.argv[1:]):
        return None
    kept = {}
    w206 = (ORG / "watch_206.py").read_text()
    box = {"organic/run_206.sh": VM, "organic/env.py": ENV, "organic/export_go.py": STUB, "organic/model.py": MODEL,
           "organic/train_a4.py": TRAINER % old.partition(",")[0], "organic/watch_206.py": w206.replace('*(["--fast-gather"', '*(["--no"'),
           "draft-zero/data/gorge/pool.tsv": "id\nd1\n"}
    live = c.Session.setup

    def setup(self, hours):
        live(self, hours)
        c.LOST_S = 12
        if kept.get("sent"):
            return
        kept["sent"] = True
        top = Path(c.COLAB).parent / "content/x206"

        def go():
            try:
                run = top / "mtg-rl/organic/runs/206-long-horizon/run"
                while not (run / "state.json").exists() or json.loads((run / "state.json").read_text()).get("segment_games", 0) < 200_000:
                    time.sleep(0.1)
                pf = Path(c.COLAB).parent / "prof2.py"
                pf.write_text(PROF % (prof, prof))
                if old.endswith(",then broken"):   # the old code breaks as well, after the check
                    threading.Thread(target=spoil, args=(top,)).start()
                swap_206.send(c, self.name, None, None, {f: (box[f].encode(), x.encode()) for f, x in (
                    ("organic/train_a4.py", TRAINER % new), ("organic/watch_206.py", w206))}, pf if profile else None, limits={**FAST, **dict(limits)})
                if offline:
                    while not (run / "profile/swap.json").exists() or "saved" not in json.loads((run / "profile/swap.json").read_text())["t"]:
                        time.sleep(0.05)
                    (top.parent.parent / "offline").write_text(str(time.time() + offline))
                while True:   # the machine's folder goes when it closes
                    for k, f in (("r", run / "profile/swap.json"), ("log", run / "log.txt")):
                        try:
                            kept[k] = f.read_text()
                        except OSError:
                            pass
                    if (top.parent / "x206_prof2.tar.gz").exists():
                        kept["pack"] = tarfile.open(top.parent / "x206_prof2.tar.gz").getnames()
                    if not top.exists():
                        return
                    time.sleep(0.1)
            except Exception as ex:
                kept["error"] = repr(ex)
        threading.Thread(target=go, daemon=True).start()

    def spoil(top):
        while not (top / "swap/old/organic/watch_206.py").exists():
            time.sleep(0.02)
        time.sleep(0.2)
        (top / "swap/old/organic/train_a4.py").write_text(TRAINER % "broken")

    real_box = t.tarfile.open

    def boxes(p, mode="r", **k):   # the stand-in's box gets this test's files
        if str(p).endswith("box.tar.gz") and mode == "w:gz" and "base" in str(p):
            tf = real_box(p, mode, **k)
            for f, x in box.items():
                i = tarfile.TarInfo(f"mtg-rl/{f}")
                i.size = len(x)
                tf.addfile(i, io.BytesIO(x.encode()))
            tf.addfile = lambda *a: None
            return tf
        return real_box(p, mode, **k)
    c.Session.setup, t.tarfile.open = setup, boxes
    remote = c.Session.remote
    c.Session.remote = lambda s, a, **k: remote(s, a, **({**k, "GUARD_S": guard} if "GUARD_S" in k else k))
    lost = c.LOST_S
    try:
        u = t.case(name, 0 if machines and games == 2_400_000 else 3, start={"games": 200_000, "ckpt": "latest.pt", "seg": 0}, games=games)
    finally:
        c.Session.setup, t.tarfile.open, c.Session.remote, c.LOST_S = live, real_box, remote, lost
    time.sleep(0.3)
    assert "error" not in kept, kept
    r, begun = json.loads(kept["r"]), [json.loads(x) for x in kept["log"].splitlines()]
    assert r["phase"] in want.split("|") and len(u["sessions"]) == machines, (name, r, len(u["sessions"]))
    if "saved" in r["t"]:   # nothing lost: whoever comes next starts from the saved games, in a new folder
        assert r["clean"] and all(int(b["begin"]) == r["games"] for b in begun[1:3] if len(u["sessions"]) == 1), (r, begun)
        assert len({b["seg"] for b in begun}) == len(begun) or len(u["sessions"]) > 1, begun
        assert len(begun) < 2 or begun[1]["fast"] == "2", begun
    left = [x for x in subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout.splitlines() if "/content/x206/" in x and "guard" not in x and "ps -axo" not in x]
    print("    ", {k: round(v - r["t"]["checking"], 1) for k, v in r["t"].items()}, begun[-1], flush=True)
    return dict(r=r, begun=begun, u=u, pack=kept.get("pack"), left=left)


def main():
    x = case("swap and profile", "done")
    if x:
        assert x["r"]["profile_exit"] == 0 and "prof/summary.txt" in x["pack"] and len(x["begun"]) == 2, x
    x = case("swap without a profile", "done", profile=False)
    x = case("the profile hangs", "done", prof="hang")
    if x:
        assert x["r"]["profile_exit"] == "cut off" and x["r"]["t"]["starting"] - x["r"]["t"]["profiling"] < 9, x
    x = case("the download fails: nothing touched", "not started", prof="nofetch")
    if x:
        assert len(x["begun"]) == 1, x
    c_lost = c.LOST_S
    x = case("the Mac drops out in the gap", "done", offline=4, guard=20)
    x = case("the new code fails to start", "back on the old code", new="broken")
    if x:
        assert x["begun"][-1]["fast"] is None and "made up" in x["r"]["went_wrong"], x
    x = case("the new code never trains", "back on the old code", new="stuck")
    x = case("the new code is slow", "back on the old code", new="slow", limits=dict(floor=100_000_000).items())
    x = case("everything hangs: the deadline", "back on the old code", new="stuck", limits=dict(start_s=99, deadline_s=12).items())
    if x:
        assert "not finished" in x["r"]["went_wrong"], x
    x = case("the old code fails too: closed, no new machine", "closing|going back", new="broken", old=",then broken", games=200_000)
    print("ok")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"{time.time() - t0:.0f} s")
