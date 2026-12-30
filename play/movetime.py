#!/usr/bin/env python3
"""Reads what play/aline's TestMoveTime wrote: how long the bot takes for a move, with its search's imagined games shared
evenly between the threads (fair) and not.

    movetime.py FILE.jsonl [--json OUT]

Percentiles of the same positions, with 95% ranges from resampling whole games (a game gives up to six positions).
"""
import argparse
import json
from pathlib import Path

import numpy as np

AT = (50, 95, 99)


def summary(rows, draws=2000, seed=1):
    ms = np.array([[r["fair0"]["ms"], r["fair1"]["ms"]] for r in rows])
    busy, wait = (np.array([[r[a][k] for a in ("fair0", "fair1")] for r in rows]) for k in ("busy_ms", "wait_ms"))
    games = np.array([r["game"] for r in rows])
    groups = [np.flatnonzero(games == g) for g in np.unique(games)]

    def stats(ix):
        p = np.percentile(ms[ix], AT, axis=0)
        total = ms[ix].sum(0)
        share = wait[ix].sum(0) / np.maximum(busy[ix].sum(0) + wait[ix].sum(0), 1e-9)
        return np.concatenate([p.ravel(), p[:, 1] / p[:, 0], total / len(ix), [total[1] / total[0]], share])

    rng = np.random.default_rng(seed)
    point = stats(np.arange(len(rows)))
    boot = np.array([stats(np.concatenate([groups[i] for i in rng.integers(len(groups), size=len(groups))])) for _ in range(draws)])
    lo, hi = np.percentile(boot, (2.5, 97.5), axis=0)
    names = [f"p{p}_ms_{a}" for p in AT for a in ("off", "fair")] + [f"p{p}_ratio" for p in AT] + ["mean_ms_off", "mean_ms_fair", "mean_ratio",
                                                                                                "wait_share_off", "wait_share_fair"]
    out = {n: [round(float(x), 4) for x in v] for n, *v in zip(names, point, lo, hi)}
    return {"positions": len(rows), "games": len(groups), "same_move": round(float(np.mean([r["fair0"]["pick"] == r["fair1"]["pick"] for r in rows])), 4),
            "value_low95_high95": out}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--json", type=Path)
    a = p.parse_args()
    head, *rows = [json.loads(s) for s in a.file.read_text().splitlines()]
    broken = [r for r in rows if "panic" in r]
    text = json.dumps({"made": head["made"], "games_ended_by_an_engine_panic": len(broken)} | summary([r for r in rows if "panic" not in r]), indent=1)
    print(text)
    if a.json:
        a.json.write_text(text + "\n")


if __name__ == "__main__":
    main()
