#!/usr/bin/env python3
"""Exp 261 stop gate: what would batching the look's network calls across a worker's imagined games save here?

Two short a8 runs on the same deals (training deals 100.., --pairs, default 1) with the 254 counters on
(ORGANIC_PPROF=counters), one with the crown speed path (base) and one with look_cross_batch, on this machine's
production forward (ORGANIC_GONET=c: Accelerate on the Mac). From the counters:
  base  forward time of the look's one-row calls (look_one), against the run's CPU time
  cross forward time of the same positions in cross-game batches (look_batch), and the rows-per-call histogram
predicted saving = (look_one ns - look_batch ns) / base CPU ns. This is the replay of the look's real requests at the
batch sizes the worker actually forms (4-32 rows), timed by the forward itself. Exit 0 when the predicted saving is
at least --bar (default 8%, the experiment's stop rule), else exit 5 with the reason in replay.json (the bench is
then skipped). Moves are not compared here (the bench's lockstep does that).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from pathlib import Path

import bench_26x as b26


def counters(lib, extra, out: Path, pairs, cores):
    d = out.parent / f"replay_{out.stem}"
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("counters-*.json"):
        f.unlink()
    old = dict(os.environ)
    os.environ.update(ORGANIC_PPROF="counters", ORGANIC_PPROF_DIR=str(d))
    try:
        rec = b26.run(lib, os.environ.get("ORGANIC_GONET_REPLAY", "c"), extra, out, pairs, cores)
    finally:
        os.environ.clear()
        os.environ.update(old)
    files = sorted(glob.glob(str(d / "counters-*.json")))
    assert files, f"no counters in {d} (library without exp 254 counters?)"
    return rec, json.loads(Path(files[-1]).read_text())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lib", default=b26.L261)
    ap.add_argument("--out", default="organic/runs/261-worker-value-batches/replay.json")
    ap.add_argument("--pairs", type=int, default=1)
    ap.add_argument("--cores", type=int, default=int(os.environ.get("CORES", "8").split(".")[0]))
    ap.add_argument("--bar", type=float, default=0.08)
    a = ap.parse_args()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    pairs = (100, 100 + a.pairs)
    rb, cb = counters(a.lib, {}, out.parent / "shards/replay_base.jsonl", pairs, a.cores)
    rx, cx = counters(a.lib, {"look_cross_batch": True}, out.parent / "shards/replay_cross.jsonl", pairs, a.cores)
    one = cb["batches"]["look_one"]["value"]
    bat = cx["batches"]["look_batch"]["value"]
    cpu_ns = rb["cpu_s"] * 1e9
    save = (sum(one["ns"].values()) - sum(bat["ns"].values())) / cpu_ns
    res = {"pairs": list(pairs), "lib": a.lib, "cores": a.cores,
           "base": {"cpu_s": rb["cpu_s"], "ms_per_move": rb["ms_per_move"], "look_one_calls": one["total_calls"],
                    "look_one_ns": sum(one["ns"].values())},
           "cross": {"cpu_s": rx["cpu_s"], "ms_per_move": rx["ms_per_move"], "look_batch_calls": bat["total_calls"],
                     "look_batch_rows": bat["total_rows"], "rows_per_call": round(bat["total_rows"] / max(bat["total_calls"], 1), 2),
                     "look_batch_ns": sum(bat["ns"].values()), "calls_by_rows": bat["calls"], "ns_by_rows": bat["ns"]},
           "same_moves": all(rb[k] == rx[k] for k in ("scores", "moves", "playouts", "look_dec", "look_evals")),
           "predicted_saving": round(save, 4), "bar": a.bar, "cpu_ratio": round(rb["cpu_s"] / max(rx["cpu_s"], 1e-9), 4)}
    res["go"] = save >= a.bar
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1), flush=True)
    raise SystemExit(0 if res["go"] else 5)


if __name__ == "__main__":
    main()
