#!/usr/bin/env python3
"""Exp 300's Colab test, on the machine, from the box root (started by organic/cloud/colab_300.py; report section 6):
is everything together faster than today's trainer?

  A  today's trainer: 206's flags and cores
  X  + 302 and 303, faster self-play (ORGANIC_LEANROW=1 ORGANIC_AVX512=1), + 304, self-play's threads at a low CPU
     priority (PLAY_NICE=19), + --embed-select, the lookup tables' gradient without the sort

Every run is the real trainer from the same checkpoint with 303's library, which plays as 206's does with the switches
off. Order A X X A A X. result.json is rewritten after every run; one that would pass the
deadline is not started, and the first failure ends the test.
"""
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from statistics import mean, variance

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "organic"))
OUT = ROOT / os.environ.get("OUT_DIR", "organic/runs/300-learner-ops/colab")
POOL = "draft-zero/data/gorge/pool.tsv"
FLAGS = {"A": ([], {}), "X": (["--embed-select"], {"ORGANIC_LEANROW": "1", "ORGANIC_AVX512": "1", "PLAY_NICE": "19"})}
OFF = {"ORGANIC_LEANROW": "0", "ORGANIC_AVX512": "0", "PLAY_NICE": "0"}
ORDER = os.environ.get("ORDER", "AXXAAX")
KEEP, SAME = 1.05, 0.05
T95 = {2: 4.303, 4: 2.776, 6: 2.447}   # Student's t, two-sided 95%, by degrees of freedom
UPDATES = int(os.environ.get("UPDATES", "5"))
GAMES = os.environ.get("GAMES", "2000")
DEVICE = os.environ.get("DEVICE", "cuda")


def say(*a):
    print("[300]", *a, flush=True)


def play_cores():
    return max(1, (os.cpu_count() or 4) - 2)   # as watch_206.py starts 206's trainer


def command(arm, run, init, go):
    extra, _ = FLAGS[arm]
    cmd = [sys.executable, "organic/train_a4.py", "--run", str(run), "--init", str(init), "--init-go", str(go),
           "--deck-pool", POOL, "--games", GAMES, "--slots", "384", "--collectors", "3", "--minibatch", "8192",
           "--lr", "0.00015", "--vf", "1.0", "--lam", "0.95", "--epochs", "2", "--ent", "0.01", "--len-chunks", "8",
           "--train-device", DEVICE, "--data-device", "--chunk-backward", "--sdpa", "--lean-rows",
           "--fast-gather", "2", *(["--fused-adam", "--nb-copies"] if DEVICE != "cpu" else []),
           "--threads", "2", "--eval-every", "1000", "--eval-pairs", "1", "--eval-threads", "1", "--plateau", "1000000",
           "--updates", str(UPDATES), "--hours", "1", "--cpu-hours", "20", "--seed", "907000"]
    return cmd + extra


def gpu_mib():
    r = subprocess.run(["nvidia-smi", "--id=0", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True)
    return int(r.stdout.split(",")[-1]) if r.returncode == 0 else 0


def train(arm, run, init, go):
    env = dict(os.environ, CORES=str(play_cores()), PYTHONUNBUFFERED="1", **{**OFF, **FLAGS[arm][1]})
    log, peak = run.parent / f"{run.name}.log", 0
    with open(log, "w") as f:
        p = subprocess.Popen(command(arm, run, init, go), env=env, stdout=f, stderr=subprocess.STDOUT)
        t = time.time()
        try:
            while p.poll() is None:
                peak = max(peak, gpu_mib())
                time.sleep(2)
                if time.time() - t > 600:
                    raise RuntimeError("no end after 600 s")
        finally:   # never beside the next arm
            p.kill()
            p.wait()
    if p.returncode:
        raise RuntimeError(f"trainer exit {p.returncode}: {log.read_text()[-1500:]}")
    rows = [json.loads(x) for x in (run / "log.jsonl").read_text().splitlines() if x.startswith('{"update"')]
    kept = rows[1:]   # the first update includes start-up
    avg = lambda k: round(mean(r[k] for r in kept), 2)   # noqa: E731
    return {"updates": len(kept), "train_s": avg("train_s"), "wait_s": avg("wait_s"), "rows": avg("rows"),
            "update_s": round(3600 * (rows[-1]["wall_h"] - rows[0]["wall_h"]) / len(kept), 2), "peak_gpu_mib": peak,
            "entropy": round(sum(r["entropy"] for r in kept) / len(kept), 4),
            "learner_queue_s": round(sum((r.get("sched") or {}).get("learner_queue_s", 0) for r in kept) / len(kept), 2),
            "switches_ok": all(switched(r, arm) for r in rows)}


def switched(row, arm):
    """The update's own log shows this arm's switches on and the others off."""
    want, build = {**OFF, **FLAGS[arm][1]}, row.get("build") or {}
    return (all((build.get(k) or "0") == want[v] for k, v in (("leanrow", "ORGANIC_LEANROW"), ("avx512", "ORGANIC_AVX512")))
            and (row.get("sched") or {}).get("play_nice") == ([int(want["PLAY_NICE"])] if want["PLAY_NICE"] != "0" else None))


def summary(rows):
    """Both arms' means and the verdict (report section 6: the marks were fixed beforehand)."""
    by = {a: [x for x in rows if x["arm"] == a and "update_s" in x] for a in FLAGS}
    out = {a: {"runs": [x["update_s"] for x in r], **{k: round(sum(x[k] for x in r) / len(r), 4) for k in
                                                      ("update_s", "train_s", "wait_s", "rows", "entropy", "learner_queue_s")}}
           for a, r in by.items() if r}
    n = ORDER.count("A")
    if len(by["A"]) < 2 or len(by["X"]) != len(by["A"]):
        return {**out, "keep": False, "why": "runs missing"}
    logs = {a: [math.log(x["update_s"]) for x in r] for a, r in by.items()}
    k = len(logs["A"])
    gain = mean(logs["A"]) - mean(logs["X"])
    half = T95[2 * k - 2] * math.sqrt((variance(logs["A"]) + variance(logs["X"])) / k)
    a, x = out["A"], out["X"]
    checks = {f"{n} runs of each": k == n, "switches as asked": all(r["switches_ok"] for r in by["A"] + by["X"]),
              "rows and entropy within 5%": all(abs(x[f] / a[f] - 1) <= SAME for f in ("rows", "entropy")),
              f"whole update at least {KEEP}x": gain >= math.log(KEEP), "the 95% range is above 1": gain > half}
    return {**out, "update_x": round(math.exp(gain), 3), "update_x_95": [round(math.exp(gain - half), 3), round(math.exp(gain + half), 3)],
            "train_x": round(a["train_s"] / x["train_s"], 3), "checks": checks, "keep": all(checks.values())}


def main():
    import watch_206
    os.environ["ORGANIC_GONET"] = "vec"
    deadline = time.time() + 60 * float(os.environ.get("MINUTES", "36"))
    OUT.mkdir(parents=True, exist_ok=True)
    start = ROOT / os.environ.get("START", "organic/runs/206-long-horizon/run/latest.pt")
    go = watch_206.export_net(start)
    info = Path("/proc/cpuinfo").read_text() if Path("/proc/cpuinfo").exists() else ""
    out = {"cpus": os.cpu_count(), "play_cores": play_cores(), "avx512_cpu": "avx512f" in info,   # without it 303's switch keeps the 256-bit code
           "cpu": next((x.split(":")[1].strip() for x in info.splitlines() if x.startswith("model name")), ""), "arms": []}
    longest = 180.0

    def save():
        out["summary"] = summary(out["arms"])
        (OUT / "result.json").write_text(json.dumps(out, indent=1))
        (OUT / "state.json").write_text(json.dumps({"phase": out.get("phase", "running"), "done": len(out["arms"]),
                                                    "failed": sum("error" in x for x in out["arms"]), "skipped": out.get("skipped", 0)}))

    for i, arm in enumerate(ORDER):
        if deadline - time.time() < longest:
            out["skipped"] = len(ORDER) - i
            say(f"no time left for {ORDER[i:]}")
            break
        t = time.time()
        try:
            r = train(arm, OUT / f"{i}_{arm}", start, go)
            if not r["switches_ok"]:
                raise RuntimeError(f"arm {arm}'s switches are not as asked: {json.dumps(r)}")
        except Exception as ex:   # noqa: BLE001
            r = {"error": f"{type(ex).__name__}: {str(ex)[-1500:]}"}
        longest = max(longest, time.time() - t)
        out["arms"].append({"arm": arm, **r})
        say(json.dumps(out["arms"][-1]))
        if "error" in r:   # the verdict needs every run, so the rest would only cost units
            out["skipped"] = len(ORDER) - i - 1
            break
        save()
    out["phase"] = "done"
    save()


if __name__ == "__main__":
    main()
