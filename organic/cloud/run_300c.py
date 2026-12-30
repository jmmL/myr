#!/usr/bin/env python3
"""Exp 300's L4 test of the compiled learning step, on the machine, from the box root (started by
organic/cloud/colab_300c.py; report section 8f): is a whole update faster with --compile?

  A  today's trainer       C  the same with --compile

First check_compile_300.py: one update's gradients on this GPU with and without the switch; a difference ends the
test. Then order A C C A, UPDATES updates a run, the first dropped (it includes the compile at start-up, reported apart).
EXTRA (environment) adds flags to both arms, e.g. EXTRA="--pick-rows 0.5 --pick-cap 20" once 307's choice is in the live run.
The marks, fixed beforehand: learning at least 1.15x, whole update at least 1.05x, rows and entropy within 5%, at most
5% of chunks outside the fixed shapes. The first failed run ends the test."""
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from statistics import mean

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "organic"))
sys.path.insert(0, str(ROOT / "organic/cloud"))
import run_300 as r   # noqa: E402 - 300-colab's trainer command, unchanged

OUT = ROOT / os.environ.get("OUT_DIR", "organic/runs/300-learner-ops/colab")
ORDER = "ACCA"
LEARN, WHOLE, SAME, OUTSIDE = 1.15, 1.05, 0.05, 0.05


def flags():
    extra = os.environ.get("EXTRA", "").split()
    r.FLAGS["A"], r.FLAGS["C"] = (extra, {}), ([*extra, "--compile"], {})


def shapes(run):
    """What --compile did, from the trainer's log: share of chunks outside the shapes, graphs, first update's time."""
    rows = [json.loads(x) for x in (run / "log.jsonl").read_text().splitlines() if x.startswith('{"update"')]
    c = [x["compile"] for x in rows if x.get("compile")]
    if not c:
        return {}
    kept = c[1:] or c
    total = sum(x["compiled"] + x["eager"] for x in kept)
    return {"outside": round(sum(x["eager"] for x in kept) / max(total, 1), 4), "graphs": sum(x["graphs"] for x in c),
            "first_train_s": round(rows[0]["train_s"], 1)}


def summary(rows):
    by = {a: [x for x in rows if x["arm"] == a and "update_s" in x] for a in "AC"}
    out = {a: {k: round(mean(x[k] for x in v), 4) for k in ("update_s", "train_s", "wait_s", "rows", "entropy")}
           for a, v in by.items() if v}
    if len(by["A"]) != ORDER.count("A") or len(by["C"]) != ORDER.count("C"):
        return {**out, "keep": False, "why": "runs missing"}
    a, c = out["A"], out["C"]
    ratio = lambda k: math.exp(mean(math.log(x[k]) for x in by["A"]) - mean(math.log(x[k]) for x in by["C"]))   # noqa: E731
    train_x, update_x = ratio("train_s"), ratio("update_s")
    checks = {f"learning at least {LEARN}x": train_x >= LEARN, f"whole update at least {WHOLE}x": update_x >= WHOLE,
              "rows and entropy within 5%": all(abs(c[k] / a[k] - 1) <= SAME for k in ("rows", "entropy")),
              "compiled, at most 5% of chunks outside": all(x.get("outside", 1) <= OUTSIDE for x in by["C"])}
    return {**out, "train_x": round(train_x, 3), "update_x": round(update_x, 3), "checks": checks,
            "keep": all(checks.values())}


def main():
    import watch_206
    os.environ["ORGANIC_GONET"] = "vec"
    flags()
    deadline = time.time() + 60 * float(os.environ.get("MINUTES", "22"))
    OUT.mkdir(parents=True, exist_ok=True)
    start = ROOT / os.environ.get("START", "organic/runs/206-long-horizon/run/latest.pt")
    go = watch_206.export_net(start)
    out, longest = {"cpus": os.cpu_count(), "extra": os.environ.get("EXTRA", ""), "arms": []}, 200.0
    same = subprocess.run([sys.executable, "organic/cloud/check_compile_300.py", str(start), str(OUT / "check.json")],
                          stdout=open(OUT / "check.log", "w"), stderr=subprocess.STDOUT, timeout=600).returncode

    def save(phase="running"):
        out["summary"] = summary(out["arms"])
        (OUT / "result.json").write_text(json.dumps(out, indent=1))
        (OUT / "state.tmp").write_text(json.dumps({"phase": phase, "done": len(out["arms"]),
                                                    "failed": sum("error" in x for x in out["arms"]),
                                                    "skipped": out.get("skipped", 0)}))
        (OUT / "state.tmp").replace(OUT / "state.json")   # whole, or the Mac's status request could read half

    if same:
        out["arms"].append({"arm": "check", "error": f"--compile does not train the same here (exit {same}): check.json, check.log"})
        out["skipped"] = len(ORDER)
        return save("done")
    for i, arm in enumerate(ORDER):
        if deadline - time.time() < longest * float(os.environ.get("NEED_SCALE", "1")):
            out["skipped"] = len(ORDER) - i
            break
        t = time.time()
        try:
            res = r.train(arm, OUT / f"{i}_{arm}", start, go)
            res.update(shapes(OUT / f"{i}_{arm}"))
        except Exception as ex:   # noqa: BLE001
            res = {"error": f"{type(ex).__name__}: {str(ex)[-1500:]}"}
        longest = max(longest, time.time() - t)
        out["arms"].append({"arm": arm, **res})
        print("[300c]", json.dumps(out["arms"][-1]), flush=True)
        if "error" in res:
            out["skipped"] = len(ORDER) - i - 1
            break
        save()
    save("done")


if __name__ == "__main__":
    main()
