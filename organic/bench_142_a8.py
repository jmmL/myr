#!/usr/bin/env python3
"""Exp 142 recheck on the a8 crown (20 Dec: check that it works on the current crowned bot).

Library organic/liborganic-142a8.dylib (organic/patches/142-a8.patch: 142's probe/cache rebased onto a8's build,
gorge claude/214-a8-sel + 194-238). Both seats a8: a7, 200's opening rules, play-out search cap 64 with 202's look-ahead
imagined games (tau 0.03, k 1), crowned stop rule; training decks, seed 21430 (as 142). Blocks of BLOCK_PAIRS pairs,
cache off/on in an order randomised per block, the same deals both ways -> a8_bench.json: median saving in time per
searched move (95% range by resampling blocks), CPU saving, identical outputs (pair scores, searched moves,
play-outs, worlds), cache memory, and the share of calls the cache can see (a8's look calls are not cached).
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np

import bench_142 as b142

OR = "organic/runs/200-mulligan/open_fit/open_rule.json"
BR = "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"
A8 = {"open_rule": [OR, OR], "bottom_rule": [BR, BR], "playout_look_tau": [0.03, 0.03], "playout_look_k": 1}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(b142.ROOT / "organic/runs/142-playout-inference-cache/a8"))
    ap.add_argument("--cores", type=int, default=8)
    ap.add_argument("--blocks", type=int, default=8)
    ap.add_argument("--block-pairs", type=int, default=2)
    ap.add_argument("--cache-mb", type=int, default=4)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    res = {"bot": "a8 both seats", "seed": b142.SEED, "blocks": []}
    for b in range(a.blocks):
        lo = 100 + b * a.block_pairs
        order = ["off", "on"]
        random.Random(b142.SEED + b).shuffle(order)
        blk = {"block": b, "pairs": [lo, lo + a.block_pairs], "order": order}
        for cond in order:
            extra = dict(A8, playout_cache_probe=True, playout_cache_mb=a.cache_mb) if cond == "on" \
                else dict(A8, playout_cache_probe=False)
            recs = b142.run_search(out / f"b{b:02d}_{cond}.jsonl", (lo, lo + a.block_pairs), extra, a.cores)
            c = b142.sums(recs)
            blk[cond] = {"ms_per_move": c["po_nanos"] / max(c["po_dec"], 1) / 1e6, "cpu_s": c["cpu_s"],
                         "moves": c["po_dec"], "playouts": c["po_playouts"], "worlds": c["po_worlds"],
                         "scores": c["scores"], "look_dec": sum(r.get("look_dec", 0) for r in recs),
                         "calls": c.get("Calls"), "hits": c.get("Hits"), "fwd": c.get("Fwd"),
                         "fwd_ns": c.get("FwdNs"), "bytes": c.get("Bytes", 0)}
        blk["saving"] = 1 - blk["on"]["ms_per_move"] / blk["off"]["ms_per_move"]
        blk["cpu_saving"] = 1 - blk["on"]["cpu_s"] / blk["off"]["cpu_s"]
        blk["identical"] = int(all(blk["on"][k] == blk["off"][k]
                                   for k in ("scores", "moves", "playouts", "worlds", "look_dec")))
        res["blocks"].append(blk)
        print(json.dumps({k: blk[k] for k in ("block", "order", "saving", "cpu_saving", "identical")}), flush=True)
    sv = np.array([x["saving"] for x in res["blocks"]])
    rng = np.random.default_rng(b142.SEED)
    boots = [float(np.median(rng.choice(sv, len(sv)))) for _ in range(4000)]
    on = [x["on"] for x in res["blocks"]]
    calls = sum(sum(x["calls"] or [0]) for x in on)
    hits = sum(sum(x["hits"] or [0]) for x in on)
    res.update(cache_mb_per_worker=a.cache_mb, workers=a.cores, median_saving=round(float(np.median(sv)), 4),
               saving95=[round(float(np.percentile(boots, 2.5)), 4), round(float(np.percentile(boots, 97.5)), 4)],
               median_cpu_saving=round(float(np.median([x["cpu_saving"] for x in res["blocks"]])), 4),
               identical=int(all(x["identical"] for x in res["blocks"])),
               cached_calls=calls, hits=hits, hit_share=round(hits / max(calls, 1), 4),
               cache_mib_all_workers=round(max(x["bytes"] for x in on) * a.cores / 2**20, 1),
               crown_a7_bench="0.142 [0.112, 0.170] (bench.json, 19 Dec)")
    res["verdict"] = ("identical moves" if res["identical"] else "OUTPUTS DIFFER") + \
        f"; median saving {res['median_saving']:.1%} per searched move"
    (out / "a8_bench.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "blocks"}), flush=True)


if __name__ == "__main__":
    main()
