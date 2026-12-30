#!/usr/bin/env python3
"""Exps 261, 262, 263, 265, 279: a8 search speed-ups that must leave every move unchanged. One bench, one arm set each.

Every arm plays a8 on both seats (a7 + 200's opening rules + cap-64 play-out search with 202's look, tau 0.03, k 1)
on the Mac crown speed path (exp 252 overlay: playout_batch, playout_cache_mb 4, look_cache_mb 4), seed 21430,
through organic/look_202.py search (bench_142.run_search), one process per arm and block, GO threads = CORES.

  lockstep  training deals 100.. (--lock-pairs, default 2), ORGANIC_GONET=cloop (the exact loop kernel: a row's
            answer does not depend on batch size): pair scores, searched moves, play-outs, stop-rule worlds, look
            decisions and look evaluations of every arm must match the base arm's. Any mismatch stops the bench (no
            timing claim). `ref` (exp 252's library, the Mac crown speed build) runs too and is compared with the base
            arm (switches off) for the record only.
  timing    fresh deals from 300: BLOCKS blocks of BLOCK_PAIRS pairs, arm order randomised per block (seed 21430 + exp
            + block), the production forward (ORGANIC_GONET=c, Accelerate on the Mac). ms per searched move and CPU s
            per arm per block; paired ratio base / arm per block; median and a 95% interval by resampling blocks.
            Stops early (partial result kept) once the wall budget is spent.
-> organic/runs/<exp dir>/bench.json; verdict keep when the median gain >= the bar and the interval's low end > 1.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import time
from pathlib import Path

import numpy as np

import bench_142 as b142
import bench_252 as b252

L252 = "organic/liborganic-252.dylib"
CROWN = {"playout_batch": True, "playout_cache_mb": 4, "look_cache_mb": 4}  # organic/crown_a8_speed.json
L261 = "organic/liborganic-261.dylib"  # gorge claude/261-265: the 261/262/263 switches, all off by default
EXPS = {
    # exp: (run dir, keep bar, {arm: (library, extra keys over CROWN)}); the first arm is the base
    "261": ("261-worker-value-batches", 1.08, {"base": (L261, {}), "xbatch": (L261, {"look_cross_batch": True})}),
    "262": ("262-reuse-dealt-world", 1.05, {"base": (L261, {}), "once": (L261, {"look_world_once": True})}),
    "263": ("263-value-cache-inputs", 1.05, {"base": (L261, {}), "key263": (L261, {"cache_key263": True})}),
    "279": ("279-round-end-balance", 1.05, {"base": ("organic/liborganic-279.dylib", {}),
                                            "fair": ("organic/liborganic-279.dylib", {"playout_fair_share": 1}),
                                            "fair2": ("organic/liborganic-279.dylib", {"playout_fair_share": 2})}),
    "265": ("265-profile-guided-build", 1.03, {"base": ("organic/liborganic-265off.dylib", {}),
                                               "pgo": ("organic/liborganic-265.dylib", {})}),
}
KEYS = ("scores", "moves", "playouts", "worlds", "look_dec", "look_evals")


def run(lib, gonet, extra, out, pairs, cores):
    old = dict(os.environ)
    os.environ["ORGANIC_LIB"], os.environ["ORGANIC_GONET"] = lib, gonet
    try:
        recs = b142.run_search(out, pairs, dict(b252.A8, playout_cache_probe=False, **CROWN, **extra), cores)
    finally:
        os.environ.clear()
        os.environ.update(old)
    assert len(recs) == 1, f"{out}: {len(recs)} chunks"
    r, c = recs[0], recs[0].get("c142", {})
    return {"ms_per_move": r["po_ms_per_decision"], "cpu_s": r["cpu_s"], "wall_s": r["wall_s"],
            "scores": r["pair_scores"], "look_dec": r.get("look_dec", 0), "look_evals": c.get("look_evals"),
            "moves": c.get("po_dec"), "playouts": c.get("po_playouts"), "worlds": c.get("po_worlds"),
            "b252_calls": c.get("b252_calls", 0), "b252_rows": c.get("b252_rows", 0),
            "look_calls": c.get("lc251_calls", 0), "look_hits": c.get("lc251_hits", 0),
            "x261_calls": c.get("x261_calls", 0), "x261_rows": c.get("x261_rows", 0)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", required=True, choices=sorted(EXPS))
    ap.add_argument("--cores", type=int, default=8)
    ap.add_argument("--lock-pairs", type=int, default=2)
    ap.add_argument("--blocks", type=int, default=6)
    ap.add_argument("--block-pairs", type=int, default=2)
    ap.add_argument("--first-deal", type=int, default=300)
    ap.add_argument("--budget-min", type=float, default=40, help="stop timing blocks once this much wall time is spent")
    ap.add_argument("--no-ref", action="store_true", help="lockstep without the lib-252 reference arm")
    ap.add_argument("--gonet", default="c", help="timing forward (Mac c = Accelerate; cloud runs may pass cloop)")
    a = ap.parse_args()
    t0 = time.time()
    rdir, bar, arms = EXPS[a.exp]
    out = b142.ROOT / "organic/runs" / rdir
    out.mkdir(parents=True, exist_ok=True)
    res = {"exp": a.exp, "seed": b142.SEED, "arms": {k: [v[0], v[1]] for k, v in arms.items()}, "crown": CROWN,
           "cores": a.cores, "lockstep": {}, "blocks": [], "mismatches": []}
    path = out / "bench.json"

    # lockstep on the exact kernel
    lock = {} if a.no_ref else {"ref": run(L252, "cloop", {}, out / "shards/lock_ref.jsonl", (100, 100 + a.lock_pairs), a.cores)}
    for arm, (lib, ex) in arms.items():
        lock[arm] = run(lib, "cloop", ex, out / f"shards/lock_{arm}.jsonl", (100, 100 + a.lock_pairs), a.cores)
    base = next(iter(arms))
    for arm in list(arms)[1:]:
        diff = {k: [lock[base][k], lock[arm][k]] for k in KEYS if lock[base][k] != lock[arm][k]}
        if diff:
            res["mismatches"].append({"phase": "lockstep", "ref": base, "arm": arm, "diff": diff})
    if "ref" in lock:  # the new library with its switches off against exp 252's: reported, not a stop (245's parity gate owns it)
        res["ref_vs_base"] = {k: [lock["ref"][k], lock[base][k]] for k in KEYS if lock["ref"][k] != lock[base][k]} or "identical"
    res["lockstep"] = lock
    path.write_text(json.dumps(res, indent=1))
    print(json.dumps({"lockstep": "identical" if not res["mismatches"] else res["mismatches"]}), flush=True)
    if res["mismatches"]:
        res["verdict"] = {"keep": False, "reading": "MISMATCH on the exact kernel: moves change; no timing claim"}
        path.write_text(json.dumps(res, indent=1))
        raise SystemExit(4)

    # timing on the production forward
    names = list(arms)
    for b in range(a.blocks):
        if (time.time() - t0) / 60 > a.budget_min:
            res["stopped"] = f"wall budget {a.budget_min} min after {b} blocks"
            break
        lo = a.first_deal + b * a.block_pairs
        order = list(names)
        random.Random(b142.SEED + int(a.exp) + b).shuffle(order)
        blk = {"block": b, "pairs": [lo, lo + a.block_pairs], "order": order}
        for arm in order:
            lib, ex = arms[arm]
            blk[arm] = run(lib, a.gonet, ex, out / f"shards/b{b:02d}_{arm}.jsonl", (lo, lo + a.block_pairs), a.cores)
        for arm in names[1:]:
            blk[arm]["speedup"] = blk[names[0]]["ms_per_move"] / blk[arm]["ms_per_move"]
            blk[arm]["cpu_speedup"] = blk[names[0]]["cpu_s"] / blk[arm]["cpu_s"]
            blk[arm]["same_as_base"] = all(blk[names[0]][k] == blk[arm][k] for k in KEYS)
        res["blocks"].append(blk)
        path.write_text(json.dumps(res, indent=1))
        print(json.dumps({"block": b, "order": order, **{k: round(blk[k]["speedup"], 3) for k in names[1:]}}), flush=True)

    rng = np.random.default_rng(b142.SEED)
    summ = {}
    for arm in names[1:]:
        sp = np.array([blk[arm]["speedup"] for blk in res["blocks"]])
        if len(sp) < 3:
            summ[arm] = {"blocks": len(sp), "reading": "inconclusive: fewer than 3 blocks"}
            continue
        boots = [float(np.median(rng.choice(sp, len(sp)))) for _ in range(4000)]
        cs = np.array([blk[arm]["cpu_speedup"] for blk in res["blocks"]])
        summ[arm] = {"blocks": len(sp), "median_speedup_per_move": round(float(np.median(sp)), 4),
                     "speedup95": [round(float(np.percentile(boots, 2.5)), 4), round(float(np.percentile(boots, 97.5)), 4)],
                     "median_cpu_speedup": round(float(np.median(cs)), 4),
                     "raw": [round(float(x), 4) for x in sp],
                     "blocks_identical_to_base": sum(blk[arm]["same_as_base"] for blk in res["blocks"])}
        summ[arm]["keep"] = summ[arm]["median_speedup_per_move"] >= bar and summ[arm]["speedup95"][0] > 1
    res["summary"], res["bar"] = summ, bar
    res["verdict"] = {"keep": bool(summ) and all(s.get("keep") for s in summ.values()),
                      "wall_min": round((time.time() - t0) / 60, 1)}
    path.write_text(json.dumps(res, indent=1))
    print(json.dumps({"summary": summ, "verdict": res["verdict"]}, indent=1), flush=True)


if __name__ == "__main__":
    main()
