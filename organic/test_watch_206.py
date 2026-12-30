"""python organic/test_watch_206.py   (seconds; no engine, no GPU): watch_206's stop rules against a stand-in trainer."""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import watch_206 as w

FAKE = r"""
import json, sys, time
from pathlib import Path
run, plan = Path(sys.argv[1]), json.loads(sys.argv[2])   # plan: (seconds, games, extra) per update, last one repeats
(run / "ckpt").mkdir(parents=True)
t0, g = time.time(), 0
for u in range(int(sys.argv[3])):
    s, n, x = plan[min(u, len(plan) - 1)]
    time.sleep(s); g += n
    (run / "ckpt" / f"u{u:05d}.pt").write_text(str(g))
    row = {"update": u, "games": g, "wall_h": (time.time() - t0) / 3600, "pi_loss": 0., "v_loss": .1, "entropy": 1., "kl": .001,
           "wait_s": 0., "train_s": s, "rows": n}
    with open(run / "log.jsonl", "a") as f: f.write(json.dumps({**row, **x}) + "\n")
    if (run / "STOP").exists(): break
(run / "final.pt").write_text(str(g))
"""


def go(plans, goal=2000, target=3.6e6 / 2, gate=0, score=0.6, out=None, hours=1, check_min=1):
    """Runs the supervisor on stand-in segments (plans: one per launch). Returns (exit code, state, progress, configs)."""
    d = Path(out or tempfile.mkdtemp())
    a = argparse.Namespace(out=str(d), init=str(d / "init.pt"), device="cpu", goal=goal, target=target, check_min=check_min,
                           gate=gate, gate_min=0.51, gate_pairs=10, games=10, play_threads=1, seed=1, poll=0.02, hours=hours, configs=3)
    r, used = w.Run(a), []

    def launch(goal, cfg):
        k = r.pr["seg"]
        r.pr["seg"] = k + 1
        seg = d / f"seg{k:02d}"
        n = -(-(goal - r.pr["games"]) // 10)
        r.child = subprocess.Popen([sys.executable, "-c", FAKE, str(seg), json.dumps(plans[len(used)]), str(n)],
                                   start_new_session=True)
        used.append(cfg)
        return seg

    def match():
        r.pr["gate"] = {"score": score}
        return score
    r.launch, r.match = launch, match
    code = r.main()
    return code, r.st, json.loads((d / "progress.json").read_text()), used


def main():
    ref = {"mb2048_lr7.5e-05": [1.] * 3, "mb2048_lr0.00015": [3.] * 3}
    v = lambda x, y: [d["pass"] for d in w.settle_verdict({**ref, "mb8192_lr0.00015": x, "mb16384_lr0.00021": y}).values()]
    assert v([.5, 1, 2], [.49, 1, 1]) == [True, False] and v([1, 1, 2.1], [1, 1]) == [False, False]
    assert not w.settle_verdict({**ref, "mb2048_lr0.00015": [1.] * 3, "mb8192_lr0.00015": [1.2] * 3,
                                 "mb16384_lr0.00021": [1.] * 3})["mb8192_lr0.00015"]["pass"]
    w.MIN_UPD, w.MIN_S, w.WINDOW_S, w.STALL_S = 3, 0.1, 0.4, 1.0
    # target 1.8M games an hour = 500 a second = one 10-game update per 0.02 s
    ok, slow, hang = [[.01, 10, {}]], [[.04, 10, {}]], [[.01, 10, {}]] * 40 + [[60, 10, {}]]
    fades = [[.01, 10, {}]] * 40 + [[.05, 10, {}]]
    c, s, p, u = go([ok])
    assert (c, s["phase"], p["games"], len(u)) == (0, "done", 2000, 1), (c, s)
    c, s, p, u = go([slow, ok])                      # second setting passes and carries on from the first one's games
    assert (c, s["phase"]) == (0, "done") and u[1] == w.CONFIGS[1] == p["config"] and s["check"][0]["rate"] < 1.8e6, s
    c, s, p, u = go([slow] * 3)
    assert (c, s["phase"], len(u)) == (3, "too slow", 3) and p["games"] > 0, s
    c, s, p, u = go([hang, ok])                      # hangs once: restarted from the last checkpoint
    assert (c, len(u)) == (0, 2) and s["restarts"][0]["why"] == "stall" and s["restarts"][0]["games"] == 400, s
    c, s, p, u = go([hang, hang])
    assert (c, s["phase"], p["games"]) == (3, "stopped", 800), (s, p)
    c, s, p, u = go([fades, ok])
    assert c == 0 and s["restarts"][0]["why"] == "slow", s
    c, s, p, u = go([[[.01, 10, {}]] * 30 + [[.01, 10, {"v_loss": float("nan")}]]])
    assert c == 3 and "v_loss" in s["why"], s
    c, s, p, u = go([[[.01, 10, {}]] * 30 + [[.01, 10, {"entropy": .5}]]])
    assert c == 3 and "entropy" in s["why"], s
    c, s, p, u = go([ok, ok], gate=1000)
    assert (c, p["games"], len(u)) == (0, 2000, 2), s
    d = tempfile.mkdtemp()
    c, s, p, u = go([ok], gate=1000, score=0.505, out=d)
    assert (c, p["games"]) == (3, 1000) and "gate" in s["why"], s
    c, s, p, u = go([ok], goal=10**6, hours=1.5 / 3600, out=tempfile.mkdtemp())
    assert c == 3 and s["why"] == "out of time", s
    print("ok")


if __name__ == "__main__":
    t = time.time()
    main()
    print(f"{time.time() - t:.0f} s")
