"""Resource-use gate (AGENTS.md §2): sample the machine we are paying for while a job runs.

    from utillog import UtilLog
    u = UtilLog(Path("out/util.log")); u.start(); ...; u.summary()  # writes util_summary.json beside util.log

Every `every` seconds: whole-box CPU busy share (/proc/stat; Linux only) and each GPU's utilisation and memory
(nvidia-smi, if present). organic/cloud/kaggle/run_kaggle.py carries an inline copy (a Kaggle kernel is one file):
keep the two in step. Modal's gVisor sandbox reports /proc/stat but not /proc/loadavg; check the numbers look real
(a busy job reading ~0% means the sandbox hides it).
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path


class UtilLog(threading.Thread):
    def __init__(self, path: Path, every: float = 60.0):
        super().__init__(daemon=True, name="util")
        self.path, self.every, self.rows, self.stop = Path(path), every, [], threading.Event()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _cpu():
        try:
            f = [int(x) for x in open("/proc/stat").readline().split()[1:]]
            return sum(f), f[3] + (f[4] if len(f) > 4 else 0)
        except OSError:
            return 0, 0

    def run(self):
        t0, i0 = self._cpu()
        while not self.stop.wait(self.every):
            t1, i1 = self._cpu()
            cpu = 100.0 * (1 - (i1 - i0) / (t1 - t0)) if t1 > t0 else None
            t0, i0 = t1, i1
            gpus = []
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used",
                                      "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20)
                gpus = [[float(v) for v in ln.split(",")] for ln in out.stdout.strip().splitlines() if ln.strip()]
            except Exception:
                pass
            row = {"t": round(time.time()), "cpu_busy_pct": None if cpu is None else round(cpu, 1),
                   "gpu_util_pct": [g[0] for g in gpus], "gpu_mem_mib": [g[1] for g in gpus]}
            self.rows.append(row)
            with open(self.path, "a") as fh:
                fh.write(json.dumps(row) + "\n")

    def summary(self) -> dict:
        self.stop.set()
        rows = self.rows
        if not rows:
            return {}
        cpu = [r["cpu_busy_pct"] for r in rows if r["cpu_busy_pct"] is not None]
        ng = max(len(r["gpu_util_pct"]) for r in rows)
        out = {"samples": len(rows), "cpu_busy_pct_mean": round(sum(cpu) / len(cpu), 1) if cpu else None,
               "gpu_util_pct_mean": [round(sum(r["gpu_util_pct"][g] for r in rows if len(r["gpu_util_pct"]) > g)
                                           / len(rows), 1) for g in range(ng)]}
        (self.path.parent / "util_summary.json").write_text(json.dumps(out, indent=1))
        print("=== UTILISATION ===", json.dumps(out), flush=True)
        return out
