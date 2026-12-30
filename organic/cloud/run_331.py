#!/usr/bin/env python3
"""Exp 331, on the Colab machine (started by organic/cloud/colab_331.py from the bundle's mtg-rl folder): self-play that
plays 16 rounds a call against 1, on self-play alone and on the real training update, with 325's recipe and measuring.

Arms: k1 (as 325 measured it), k16, k16-all (16 rounds, and every processor thread for the games instead of all but two).
Everything lands in OUT, copied to the Mac after every part: profile.json (numbers and `verdict`), one folder a part.
  MINUTES: the time left. ONLY=a,b: just those parts. SMALL=1: tiny sizes. DEVICE=cpu. (rehearsals)
"""
import json
import lzma
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from statistics import mean

os.environ.setdefault("OUT_DIR", "organic/runs/331-colab/out")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_325 as r  # noqa: E402

TEN, ALL = r.PLAY, r.CPUS
ARMS = {"k1": (1, TEN), "k16": (16, TEN), "k16-all": (16, ALL)}   # rounds a call, processor threads for the games
TRACED = r.ROOT / "libs331t/liborganic.so"
_command = r.command


def say(*a):
    print(f"[331 {time.strftime('%H:%M:%S')}]", *a, flush=True)


r.say = say


def setup():
    TRACED.parent.mkdir(exist_ok=True)
    with lzma.open(r.A / "p331-trace.so.xz") as src, open(TRACED, "wb") as f:
        shutil.copyfileobj(src, f)
    code = ("import sys\nfrom pathlib import Path\nsys.path.insert(0,'organic')\nfrom env import Env\nfrom export_go import export\n"
            "from model import load\np=Path('draft-zero/data/gorge/pool.tsv')\n"
            "d=p.parent/'decks'/(p.read_text().splitlines()[1].split('\\t')[0]+'.json')\ne=Env([d,d],batch=1)\n"
            "export(load('nets/k2.pt',e.spec,e.cards()).eval(),Path('nets/k2.orgw'))")
    x = subprocess.run([r.PY, "-c", code], env=r.base_env(**r.JOINT), capture_output=True, text=True, timeout=300)
    if x.returncode:
        raise RuntimeError(f"export: {x.stderr[-1500:]}")


def selfplay(out, arms, tool=None):
    """Self-play alone: (name, arm) each. The hash of every row must be the same in every run."""
    d = r.OUT / "selfplay"
    part = out["parts"].setdefault("selfplay", {})
    for name, a in arms:
        k, r.PLAY = ARMS[a]
        env = r.base_env(**r.JOINT, **r.FAST)
        if tool == "trace":
            env["ORGANIC_LIB"] = str(TRACED)
        cmd = [r.PY, "organic/bench_331.py", str(r.NET_DIR / "k2.orgw"), "@", r.MH3, r.FDN, "--slots", "128" if r.SMALL else "256",
               "--rounds", "2000" if not r.SMALL else "960" if tool else "64", "--warm", "32", "--step-rounds", str(k)]
        r.arm(out, part, name, lambda: r.bench_run(cmd, env, d, name, tool),
              lambda x: f"{x['rows_a_second']} rows/s, {x['cores']} threads busy, {x['hash'][:8]}")


def train(name, a):
    """The real trainer, 9 updates; the first two are left out (graph recording, start-up)."""
    k, r.PLAY = ARMS[a]
    r.command = lambda *x: [*_command(*x), "--rounds", str(k)]
    res = r.trainer(name, 4 if r.SMALL else 9)
    logged = r.rows_of(r.OUT / name / "run/log.jsonl")[2:]
    res.update({x: mean(u[x] for u in logged) for x in ("entropy", "v_loss", "kl", "clip")}, arm=a, rounds=k, play=r.PLAY)
    res["update_each"] = [round(u["train_s"] + u["wait_s"], 3) for u in logged]
    return res


def verdict(parts):
    """Each arm against k1, means over its runs. Kept if the whole update is at least 1.03x as fast and rows, entropy and
    value loss are within 5%, judged only with two runs on both sides; speed is judged on gain against cost, so the numbers are given either way."""
    runs = {}
    for name, p in parts.items():
        if name.startswith("train-") and "error" not in p:
            runs.setdefault(p["arm"], []).append(p)
    alone = {}
    for name, p in parts.get("selfplay", {}).items():
        if "error" not in p and not name.startswith("trace"):
            alone.setdefault(name.split("_")[0], []).append(p)
    hashes = {p["hash"] for v in alone.values() for p in v}
    res = {"same_rows": len(hashes) == 1, "selfplay_rows_a_second": {a: [p["rows_a_second"] for p in v] for a, v in alone.items()},
           "update_s": {a: [p["update_s"] for p in v] for a, v in runs.items()}}
    avg = lambda a, x: mean(p[x] for p in runs[a])   # noqa: E731
    for a in runs:
        if a != "k1" and "k1" in runs:
            off = {x: round(avg(a, x) / avg("k1", x) - 1, 4) for x in ("rows", "entropy", "v_loss", "kl", "clip")}
            faster = avg("k1", "update_s") / avg(a, "update_s")
            res[a] = {"times_as_fast": round(faster, 3), "differs_by": off,
                      "runs": len(runs[a]), "runs_k1": len(runs["k1"])}
            if min(len(runs[a]), len(runs["k1"])) < 2:
                res[a]["keep"] = "not judged: one run is not enough (two equal runs of 325 differed by 1.9%)"
            else:
                res[a]["keep"] = (res["same_rows"] and faster >= 1.03
                                  and all(abs(off[x]) <= 0.05 for x in ("rows", "entropy", "v_loss")))
    return res


def main():
    deadline = time.time() + 60 * (float(os.environ.get("MINUTES", "25")) - 1.5)
    r.OUT.mkdir(parents=True, exist_ok=True)
    out = {"machine": r.machine(), "arms": ARMS, "parts": {}, "done": [], "skipped": [], "skipped_repeats": [], "failed": 0}
    r.save(out)
    plan = [  # name, minutes it needs, what it does. The repeats (+) may be skipped: the baseline's comes first
        ("setup", 1.0, setup),
        ("train-k1_1", 4.2, lambda: train("train-k1_1", "k1")),
        ("train-k16_1", 4.2, lambda: train("train-k16_1", "k16")),
        ("train-k16-all_1", 4.2, lambda: train("train-k16-all_1", "k16-all")),
        ("selfplay", 3.2, lambda: selfplay(out, [("k1_1", "k1"), ("k16_1", "k16"), ("k16-all_1", "k16-all"), ("k16_2", "k16"), ("k1_2", "k1")])),
        ("trace", 0.8, lambda: selfplay(out, [("trace-k16", "k16")], "trace")),
        ("+train-k1_2", 3.2, lambda: train("train-k1_2", "k1")),
        ("+train-k16_2", 3.2, lambda: train("train-k16_2", "k16")),
        ("+train-k16-all_2", 3.2, lambda: train("train-k16-all_2", "k16-all")),
    ]
    only = [x for x in os.environ.get("ONLY", "").split(",") if x]
    scale = float(os.environ.get("NEED_SCALE", "1"))
    for name, need, f in plan:
        extra, name = name.startswith("+"), name.lstrip("+")
        if only and name not in only:
            continue
        if deadline - time.time() < 60 * need * scale:
            out["skipped_repeats" if extra else "skipped"].append(name)
            continue
        say(name)
        t = time.time()
        try:
            res = f()
            if isinstance(res, dict):
                out["parts"][name] = res
                say(name, res["update_s"], "s an update, learning", res["train_s"], "waiting", res["wait_s"])
        except Exception as ex:   # noqa: BLE001 - the other parts are still worth having
            out["parts"][name] = {"error": f"{type(ex).__name__}: {str(ex)[-2500:]}"}
            out["failed"] += 1
            say(name, out["parts"][name]["error"])
            if name == "setup":
                break
        out["done"].append({"name": name, "seconds": round(time.time() - t, 1)})
        say(name, f"done in {time.time() - t:.0f} s")
        out["verdict"] = verdict(out["parts"])
        r.save(out)
    say(json.dumps(out.get("verdict")))
    r.save(out, "done")


if __name__ == "__main__":
    main()
