#!/usr/bin/env python3
"""Exp 252 bench: a8's speed per searched move, and agreement, with each inference speed-up stacked.

Arms (both seats a8: a7 + 200's opening rules + cap-64 play-out search with 202's look, tau 0.03, k 1), the same
training-deck deals, seed 21430 (as 142), blocks of BLOCK_PAIRS pairs, arm order randomised per block:
  crown   organic/liborganic-214.dylib (the crown library: the old Go forward, one gemm call per product)
  c       organic/liborganic-252.dylib, ORGANIC_GONET=c (exp 154's one-call C forward; the darwin default)
  batch   + playout_batch (a worker's play-out asks in one C call: big matrix products on the AMX/SME units)
  cache   + playout_cache_mb 4 (exp 142's exact-input cache in front of the batch)
  look    + look_cache_mb 4 (exp 251's exact-input cache of the look-ahead player's calls; must match cache exactly)
  lbatch  + look_batch (a look's (world, option) positions scored in one batched call)
-> a8_speed.json: per arm, ms per searched move and CPU seconds per pair (median ratio to crown, 95% range by
resampling blocks); agreement with crown and with the previous arm (identical pair scores, searched moves,
play-outs, worlds); batch sizes and cache hits. Speed-ups change float summation order only, so a few games may
diverge (154: 1.5%); strength is not re-tested here.
"""
from __future__ import annotations

import argparse
import json
import os
import random
from pathlib import Path

import numpy as np

import bench_142 as b142

OR = "organic/runs/200-mulligan/open_fit/open_rule.json"
BR = "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"
A8 = {"open_rule": [OR, OR], "bottom_rule": [BR, BR], "playout_look_tau": [0.03, 0.03], "playout_look_k": 1}
ARMS = {
    "crown": ("organic/liborganic-214.dylib", "", None),  # None: no 142/252 keys (the crown library lacks them)
    "c": ("organic/liborganic-252.dylib", "c", {}),
    "batch": ("organic/liborganic-252.dylib", "c", {"playout_batch": True}),
    "cache": ("organic/liborganic-252.dylib", "c", {"playout_batch": True, "playout_cache_mb": 4}),
    "look": ("organic/liborganic-252.dylib", "c", {"playout_batch": True, "playout_cache_mb": 4, "look_cache_mb": 4}),
    "lbatch": ("organic/liborganic-252.dylib", "c", {"playout_batch": True, "playout_cache_mb": 4, "look_cache_mb": 4,
                                                     "look_batch": True}),
}


def run_arm(arm, out, pairs, cores):
    lib, gonet, ex = ARMS[arm]
    old = dict(os.environ)
    os.environ["ORGANIC_LIB"] = lib
    if gonet:
        os.environ["ORGANIC_GONET"] = gonet
    else:
        os.environ.pop("ORGANIC_GONET", None)
    try:
        # playout_cache_probe False only makes look_202 record the play-out counters (c142)
        extra = dict(A8) if ex is None else dict(A8, playout_cache_probe=False, **ex)
        return b142.run_search(out, pairs, extra, cores)
    finally:
        os.environ.clear()
        os.environ.update(old)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(b142.ROOT / "organic/runs/252-a8-speed"))
    ap.add_argument("--cores", type=int, default=8)
    ap.add_argument("--blocks", type=int, default=6)
    ap.add_argument("--block-pairs", type=int, default=2)
    ap.add_argument("--arms", default="crown,c,batch,cache,look,lbatch")
    a = ap.parse_args()
    arms = a.arms.split(",")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    res = {"bot": "a8 both seats", "seed": b142.SEED, "arms": arms, "blocks": []}
    for b in range(a.blocks):
        lo = 100 + b * a.block_pairs
        order = list(arms)
        random.Random(b142.SEED + 252 + b).shuffle(order)
        blk = {"block": b, "pairs": [lo, lo + a.block_pairs], "order": order}
        for arm in order:
            recs = run_arm(arm, out / "shards" / f"b{b:02d}_{arm}.jsonl", (lo, lo + a.block_pairs), a.cores)
            assert len(recs) == 1, f"{arm} block {b}: {len(recs)} chunks"
            r = recs[0]
            c = r.get("c142", {})
            blk[arm] = {"ms_per_move": r["po_ms_per_decision"], "cpu_s": r["cpu_s"], "wall_s": r["wall_s"],
                        "scores": r["pair_scores"], "look_dec": r.get("look_dec", 0),
                        "moves": c.get("po_dec"), "playouts": c.get("po_playouts"), "worlds": c.get("po_worlds"),
                        "b252_calls": c.get("b252_calls", 0), "b252_rows": c.get("b252_rows", 0),
                        "hits": c.get("Hits"), "calls": c.get("Calls"),
                        "look_calls": c.get("lc251_calls", 0), "look_hits": c.get("lc251_hits", 0),
                        "look_batches": c.get("lb252_calls", 0), "look_batch_rows": c.get("lb252_rows", 0)}
        for arm in arms:
            blk[arm]["speedup"] = blk["crown"]["ms_per_move"] / blk[arm]["ms_per_move"]
            blk[arm]["cpu_speedup"] = blk["crown"]["cpu_s"] / blk[arm]["cpu_s"]
        res["blocks"].append(blk)
        print(json.dumps({"block": b, "order": order, **{k: round(blk[k]["speedup"], 3) for k in arms}}), flush=True)

    def same(x, y):
        return [int(x["scores"][i] == y["scores"][i]) for i in range(len(x["scores"]))]

    rng = np.random.default_rng(b142.SEED)
    summary = {}
    for i, arm in enumerate(arms):
        sp = np.array([blk[arm]["speedup"] for blk in res["blocks"]])
        cs = np.array([blk[arm]["cpu_speedup"] for blk in res["blocks"]])
        boots = [float(np.median(rng.choice(sp, len(sp)))) for _ in range(4000)]
        agree_crown = [s for blk in res["blocks"] for s in same(blk[arm], blk["crown"])]
        prev = arms[i - 1] if i else arm
        agree_prev = [s for blk in res["blocks"] for s in same(blk[arm], blk[prev])]
        rows = sum(blk[arm]["b252_rows"] for blk in res["blocks"])
        calls = sum(blk[arm]["b252_calls"] for blk in res["blocks"])
        summary[arm] = {"median_speedup_per_move": round(float(np.median(sp)), 3),
                        "speedup95": [round(float(np.percentile(boots, 2.5)), 3), round(float(np.percentile(boots, 97.5)), 3)],
                        "median_cpu_speedup": round(float(np.median(cs)), 3),
                        "ms_per_move": round(float(np.mean([blk[arm]["ms_per_move"] for blk in res["blocks"]])), 1),
                        "pairs_same_score_as_crown": round(float(np.mean(agree_crown)), 3),
                        f"pairs_same_score_as_{prev}": round(float(np.mean(agree_prev)), 3),
                        "rows_per_batch": round(rows / calls, 1) if calls else None,
                        "look_hit_share": round(sum(blk[arm]["look_hits"] for blk in res["blocks"]) /
                                                max(sum(blk[arm]["look_calls"] for blk in res["blocks"]), 1), 4)}
    res["summary"] = summary
    (out / "a8_speed.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(summary, indent=1), flush=True)


if __name__ == "__main__":
    main()
