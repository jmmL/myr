#!/usr/bin/env python3
"""Second-seed gate (2026-12-15: a -rep job runs only if its seed 1 didn't clearly fail).

  rep_gate.py OUT.json TREATMENT_RUN CONTROL_RUN [--margin 0.02]

Reads each arm's train_a4 status.json (best_window: the in-training window mean vs a6, 300 pairs per check) and
writes OUT.json with pass = 1 unless the treatment's best window is more than MARGIN below the control's
(a clear failure), plus the numbers. Missing status files -> pass = 0 (seed 1 produced nothing to judge).
Used as a queue gate: {"source": "json", "path": OUT.json, "metric": "pass", "op": ">=", "threshold": 1}.
"""
import json, sys, argparse
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("treat"); ap.add_argument("ctrl")
ap.add_argument("--margin", type=float, default=0.02)
a = ap.parse_args()

def bw(run):
    p = Path(run) / "status.json"
    if not p.exists():
        return None
    return json.loads(p.read_text()).get("best_window")

t, c = bw(a.treat), bw(a.ctrl)
ok = t is not None and c is not None and t >= c - a.margin
res = {"pass": int(ok), "treatment_best_window": t, "control_best_window": c, "margin": a.margin,
       "rule": "pass unless treatment < control - margin (seed 1 clearly failed)"}
Path(a.out).parent.mkdir(parents=True, exist_ok=True)
Path(a.out).write_text(json.dumps(res, indent=1))
print(json.dumps(res))
