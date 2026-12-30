#!/usr/bin/env python3
"""Exp 300's one L4 session (job 300-session), on the machine, from the box root (started by organic/cloud/colab_300x.py;
report section 8g). It replaces run_300p.py's and run_300c.py's separate sessions.

The setup profiled and timed is the one to be used next: 302 and 303 on (ORGANIC_LEANROW=1 ORGANIC_AVX512=1).
EXTRA (environment) adds flags to every run, e.g. EXTRA="--pick-rows 0.5 --pick-cap 20" for 307's picking.

  check     check_compile_300.py: does --compile train the same on this GPU, with and without picking?
  timeline  one full Nsight timeline of one update of today's trainer
  A C C A   today's trainer (A) and the same with --compile (C), 5 updates each, the GPU's hardware counters beside each
  reading   the recordings turned into numbers here

The marks are run_300c.py's, fixed beforehand. If the check fails only the A runs are made (they are the profile)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "organic"))
sys.path.insert(0, str(ROOT / "organic/cloud"))
import run_300p as prof   # noqa: E402 - the recordings and their reading
import run_300c as comp   # noqa: E402 - the comparison's marks
r, p = prof.r, prof.p

OUT = prof.OUT
ON = {"ORGANIC_LEANROW": "1", "ORGANIC_AVX512": "1"}
NEED = {"check": 3.0, "timeline": 4.0, "A": 2.8, "C": 3.5}   # minutes each part is expected to take


def flags():
    extra = os.environ.get("EXTRA", "").split()
    r.FLAGS["A"], r.FLAGS["C"] = (extra, ON), ([*extra, "--compile"], ON)


def save(out, phase="running"):
    runs = [x for x in out["parts"] if x["name"].startswith("run")]
    out["summary"] = comp.summary(runs)
    (OUT / "profile.json").write_text(json.dumps(out, indent=1, default=str))
    (OUT / "state.tmp").write_text(json.dumps({"phase": phase, "done": len(out["parts"]),
                                                "failed": sum("error" in x for x in out["parts"]), "skipped": len(out["skipped"])}))
    (OUT / "state.tmp").replace(OUT / "state.json")   # whole, or the Mac's status request could read half


def main():
    import watch_206
    os.environ["ORGANIC_GONET"] = "vec"
    flags()
    scale = float(os.environ.get("NEED_SCALE", "1"))
    deadline = time.time() + 60 * float(os.environ.get("MINUTES", "30"))
    OUT.mkdir(parents=True, exist_ok=True)
    start = ROOT / os.environ.get("START", "organic/runs/206-long-horizon/run/latest.pt")
    go = watch_206.export_net(start)
    out = {"cpus": os.cpu_count(), "extra": os.environ.get("EXTRA", ""), "switches": ON, "parts": [], "skipped": []}
    save(out)
    nsys = os.environ.get("PROF2_NSYS")
    if not nsys:
        tools = ROOT.parent / "tools"
        p.fetch(tools)
        nsys = json.loads((tools / "tools.json").read_text()).get("nsys")
    if not nsys:
        out["parts"].append({"name": "tools", "error": "no nsys: nothing was run"})
        return save(out, "done")
    bench = p.Bench(OUT)
    bench.nsys = nsys
    same = False
    plan = [("check", None), ("timeline", None), ("run1", "A"), ("run2", "C"), ("run3", "C"), ("run4", "A")]
    for name, arm in plan:
        keep = prof.READ_MIN if arm else 0
        if deadline - time.time() < 60 * scale * (NEED[arm or name] + keep):
            out["skipped"].append(name)
            continue
        if arm == "C" and not same:
            out["skipped"].append(name)
            continue
        part = {"name": name, "arm": arm}
        try:
            if name == "check":
                with open(OUT / "check.log", "w") as f:
                    code = subprocess.run([sys.executable, "organic/cloud/check_compile_300.py", str(start),
                                           str(OUT / "check.json")], stdout=f, stderr=subprocess.STDOUT,
                                          env=dict(os.environ, **ON), timeout=min(600, deadline - time.time())).returncode
                if code:
                    raise RuntimeError(f"--compile does not train the same here (exit {code}): check.json, check.log")
                same = True
            elif name == "timeline":
                part.update(prof.timeline(bench, start, go, deadline))
            else:
                part.update(prof.recorded(nsys, name, arm, 5, start, go))
                if "error" not in part:
                    part.update(comp.shapes(OUT / name))
        except Exception as ex:   # noqa: BLE001 - the other parts are still worth having
            part["error"] = f"{type(ex).__name__}: {str(ex)[-1500:]}"
        out["parts"].append(part)
        print("[300x]", json.dumps({k: v for k, v in part.items() if k != "spans"}), flush=True)
        save(out)
    prof.reading(bench, out, save)
    rep = OUT / "timeline.nsys-rep"
    if rep.exists() and rep.stat().st_size < prof.BIG:
        (OUT / "send_timeline").touch()
    save(out, "done")


if __name__ == "__main__":
    main()
