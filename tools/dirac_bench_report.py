"""Summarise tools/dirac_bench.sh: per run, the searcher's score against sbtactical and the CPU cost.

    python tools/dirac_bench_report.py runs/dirac-bench
"""
from __future__ import annotations

import json
import math
import os
import re
import sys


def wilson(k: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def times(log: str) -> dict[str, float]:
    out = {}
    for line in open(log):
        m = re.match(r"^(real|user|sys) ([0-9.]+)$", line.strip())
        if m:
            out[m.group(1)] = float(m.group(2))
    return out


def games(path: str, engine: str) -> dict:
    wins = draws = done = bad = turns = 0
    for g in map(json.loads, open(path)):
        if engine == "gorge":
            if g["result"] not in ("A", "B", "draw"):
                bad += 1
                continue
            win, draw = g["result"] == "A", g["result"] == "draw"
        else:
            if g.get("stall") or g.get("error") or g.get("refused"):
                bad += 1
                continue
            win, draw = g["winner"] == 0, g["winner"] == -1
        done += 1
        wins += win
        draws += draw
        turns += g["turns"]
    return {"games": done, "score": (wins + draws / 2), "bad": bad, "turns": turns}


def main() -> None:
    d = sys.argv[1]
    print(f"{'run':14s} {'games':>5s} {'score':>6s} {'95% CI':>13s} {'bad':>4s} {'turns/g':>7s} "
          f"{'cpu s':>8s} {'cpu s/g':>8s} {'wall s':>7s}")
    rows = {}
    for name in ("gorge-az", "dirac-az", "gorge-aznet", "dirac-aznet"):
        gp, lp = os.path.join(d, f"{name}.games.jsonl"), os.path.join(d, f"{name}.log")
        if not os.path.exists(gp):
            continue
        r = games(gp, name.split("-")[0])
        t = times(lp)
        cpu = t.get("user", 0) + t.get("sys", 0)
        n = r["games"]
        lo, hi = wilson(r["score"], n)
        rows[name] = cpu / max(1, n + r["bad"])
        print(f"{name:14s} {n:5d} {r['score'] / max(1, n):6.3f} {lo:6.3f}–{hi:6.3f} {r['bad']:4d} "
              f"{r['turns'] / max(1, n):7.1f} {cpu:8.1f} {rows[name]:8.3f} {t.get('real', 0):7.1f}")
    for leaf in ("az", "aznet"):
        g, k = rows.get(f"gorge-{leaf}"), rows.get(f"dirac-{leaf}")
        if g and k:
            print(f"{leaf}: dirac is {g / k:.1f}x cheaper per game in CPU")


if __name__ == "__main__":
    main()
