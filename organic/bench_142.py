#!/usr/bin/env python3
"""Exp 142: repeated network inputs inside play-out search (experiments/2026-12-14_142_playout-inference-cache.md).

Library organic/liborganic-142.dylib (gorge-organic claude/142-cache: 207's keyed draws + per-side counters + the
exp 142 probe/cache, cache142.go). Workload: a7 self-play on training decks, both seats the crown's search (cap 64,
tau 0.0067, stop rule z 2 / eq 0.005 / step 8, 2 turns / 40 decisions), every searched move of both seats, seed 21430,
through organic/look_202.py search (one process, GO threads = CORES).

  probe  count-only, three settings: the crown (ordinary draws), the crown with keyed draws (207), and the full
         144-world search without the stop rule (how reuse grows with the budget). -> probe.json: share of play-out
         calls that repeat an input already sent in the same searched move (same worker: what a per-worker cache can
         save; any worker: what a shared one could), by kind; hash time; forward time share; the best-case CPU saving
         of a per-worker cache = repeat share x forward share of CPU - hash share. go_cache = best case >= 20%.
  bench  only if go_cache: cache off/on in blocks of BLOCK_PAIRS pairs, order randomised per block (seed 21430 + b),
         the same deals both ways -> bench.json: per block ms per searched move both ways; median saving with a 95%
         interval by resampling blocks; outputs identical (pair scores, searched moves, play-outs, worlds); largest
         cache memory x workers. keep = median >= 20%, low end > 0, identical, < 64 MiB in all.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
SEED = 21430


def run_search(out: Path, pairs: tuple[int, int], extra: dict, cores: int, cap: int = 64, stop: bool = True,
               total: int = 1000) -> list[dict]:
    """One look_202.py search process on pairs [lo, hi) of the training-deck deals; returns its chunk records."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    cmd = [PY, str(ROOT / "organic/look_202.py"), "search", "--split", "train", "--tau", "0", "--cap", str(cap),
           "--crown-cap", str(cap), "--pairs", str(total), "--seed", str(SEED), "--from", str(pairs[0]),
           "--to", str(pairs[1]), "--chunk", str(pairs[1] - pairs[0]), "--go-threads", str(cores),
           "--hours", "2", "--out", str(out), "--extra", json.dumps(extra)]
    if not stop:
        cmd += ["--stop-z", "0", "--opp-stop-z", "0"]
    env = dict(os.environ, CORES=str(cores))
    t0 = time.time()
    subprocess.run(cmd, check=True, env=env, cwd=ROOT, stdout=subprocess.DEVNULL)
    recs = [json.loads(ln) for ln in out.read_text().splitlines() if ln.strip()]
    for r in recs:
        r["proc_wall_s"] = round(time.time() - t0, 1)
    return recs


def sums(recs: list[dict]) -> dict:
    c = {}
    for r in recs:
        for k, v in r["c142"].items():
            if k == "extra":
                continue
            if isinstance(v, list):
                c[k] = [a + b for a, b in zip(c.get(k, [0] * len(v)), v)]
            elif k == "Bytes":
                c[k] = max(c.get(k, 0), v)
            else:
                c[k] = c.get(k, 0) + v
    c["cpu_s"] = sum(r["cpu_s"] for r in recs)
    c["pairs"] = sum(r["n"] for r in recs)
    c["scores"] = [s for r in recs for s in r["pair_scores"]]
    return c


def probe_summary(c: dict) -> dict:
    calls = sum(c["Calls"])
    repw, repm = sum(c["RepW"]), c["RepM"]
    po = max(c["po_nanos"], 1)
    cpu = max(c["cpu_s"] * 1e9, 1)  # the process's CPU: the workers' forward and hash times are per-thread sums
    fwd, hsh = c["FwdNs"], c["HashNs"]
    fwd_share = min(1.0, fwd / cpu)
    best = (repw / max(calls, 1)) * fwd_share - hsh / cpu
    return {"searched_moves": c["po_dec"], "calls": calls, "calls_by_kind": {"policy": c["Calls"][0], "value": c["Calls"][1]},
            "calls_per_move": round(calls / max(c["po_dec"], 1), 1),
            "repeat_share_worker": round(repw / max(calls, 1), 4),
            "repeat_share_worker_by_kind": {"policy": round(c["RepW"][0] / max(c["Calls"][0], 1), 4),
                                            "value": round(c["RepW"][1] / max(c["Calls"][1], 1), 4)},
            "repeat_share_search": round(repm / max(calls, 1), 4),
            "forward_share_of_cpu": round(fwd_share, 4), "hash_share_of_cpu": round(hsh / cpu, 4),
            "hash_ns_per_call": round(hsh / max(calls, 1)), "forward_us_per_call": round(fwd / max(c["Fwd"], 1) / 1e3, 1),
            "ms_per_searched_move": round(po / max(c["po_dec"], 1) / 1e6, 1),
            "best_case_saving_worker_cache": round(best, 4),
            "best_case_saving_shared_cache": round((repm / max(calls, 1)) * fwd_share - hsh / cpu, 4)}


def mode_probe(a):
    out = Path(a.out) / "probe"
    P = a.probe_pairs
    res = {"seed": SEED, "pairs": P, "cores": a.cores, "settings": {}}
    for name, extra, cap, stop, pairs in (
            ("crown", {"playout_cache_probe": True}, 64, True, P),
            ("crown_keyed", {"playout_cache_probe": True, "playout_keyed": True, "opp_playout_keyed": True}, 64, True, P),
            ("full144", {"playout_cache_probe": True}, 144, False, max(1, P // 4))):
        recs = run_search(out / f"{name}.jsonl", (0, pairs), extra, a.cores, cap=cap, stop=stop)
        res["settings"][name] = probe_summary(sums(recs))
        print(json.dumps({name: res["settings"][name]}), flush=True)
    best = max(res["settings"]["crown"]["best_case_saving_worker_cache"],
               res["settings"]["crown_keyed"]["best_case_saving_worker_cache"])
    res["go_cache"] = int(best >= 0.20)
    res["rule"] = ("build-and-time the per-worker cache only if its best case (repeat share x forward share - hashing) "
                   "reaches the 20% keep bar at the crown's settings (ordinary or keyed draws)")
    (Path(a.out) / "probe.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({"go_cache": res["go_cache"], "best_case": best}), flush=True)
    return res


def mode_bench(a):
    probe = json.loads((Path(a.out) / "probe.json").read_text())
    res = {"probe_go_cache": probe["go_cache"], "blocks": []}
    if not probe["go_cache"] and not a.force:
        res["verdict"] = "not timed: the probe's best case is under the 20% bar (record section 3)"
        res["keep"] = 0
        (Path(a.out) / "bench.json").write_text(json.dumps(res, indent=1))
        print(json.dumps(res), flush=True)
        return
    keyed = probe["settings"]["crown_keyed"]["best_case_saving_worker_cache"] > \
        probe["settings"]["crown"]["best_case_saving_worker_cache"] and a.keyed_if_better
    base = {"playout_keyed": True, "opp_playout_keyed": True} if keyed else {}
    out = Path(a.out) / "bench"
    bp = a.block_pairs
    for b in range(a.blocks):
        lo = 100 + b * bp  # pairs not used by the probe
        order = ["off", "on"]
        random.Random(SEED + b).shuffle(order)
        blk = {"block": b, "pairs": [lo, lo + bp], "order": order}
        for cond in order:
            extra = dict(base, playout_cache_mb=a.cache_mb) if cond == "on" else dict(base, playout_cache_probe=False)
            recs = run_search(out / f"b{b:02d}_{cond}.jsonl", (lo, lo + bp), extra, a.cores)
            c = sums(recs)
            blk[cond] = {"ms_per_move": c["po_nanos"] / max(c["po_dec"], 1) / 1e6, "cpu_s": c["cpu_s"],
                         "moves": c["po_dec"], "playouts": c["po_playouts"], "worlds": c["po_worlds"],
                         "scores": c["scores"], "hits": c.get("Hits"), "fwd": c.get("Fwd"), "bytes": c.get("Bytes", 0)}
        blk["saving"] = 1 - blk["on"]["ms_per_move"] / blk["off"]["ms_per_move"]
        blk["cpu_saving"] = 1 - blk["on"]["cpu_s"] / blk["off"]["cpu_s"]
        blk["identical"] = int(all(blk["on"][k] == blk["off"][k] for k in ("scores", "moves", "playouts", "worlds")))
        res["blocks"].append(blk)
        print(json.dumps({k: blk[k] for k in ("block", "order", "saving", "cpu_saving", "identical")}), flush=True)
    sv = np.array([x["saving"] for x in res["blocks"]])
    rng = np.random.default_rng(SEED)
    boots = [float(np.median(rng.choice(sv, len(sv)))) for _ in range(4000)]
    mem = max(x["on"]["bytes"] for x in res["blocks"]) * a.cores
    res.update(keyed_draws=int(keyed), cache_mb_per_worker=a.cache_mb, workers=a.cores,
               median_saving=round(float(np.median(sv)), 4),
               saving95=[round(float(np.percentile(boots, 2.5)), 4), round(float(np.percentile(boots, 97.5)), 4)],
               median_cpu_saving=round(float(np.median([x["cpu_saving"] for x in res["blocks"]])), 4),
               identical=int(all(x["identical"] for x in res["blocks"])), cache_mib_all_workers=round(mem / 2**20, 1))
    res["keep"] = int(res["identical"] and res["median_saving"] >= 0.20 and res["saving95"][0] > 0
                      and res["cache_mib_all_workers"] < 64)
    res["rule"] = "keep: median >= 20% lower time per searched move, 95% low end > 0, identical outputs, < 64 MiB"
    res["verdict"] = "keep" if res["keep"] else ("discard: outputs differ" if not res["identical"] else "discard")
    (Path(a.out) / "bench.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "blocks"}), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["probe", "bench"])
    ap.add_argument("--out", default=str(ROOT / "organic/runs/142-playout-inference-cache"))
    ap.add_argument("--cores", type=int, default=int(float(os.environ.get("CORES", "8"))))
    ap.add_argument("--probe-pairs", type=int, default=8, help="training-deck pairs per probe setting (16 games)")
    ap.add_argument("--blocks", type=int, default=12)
    ap.add_argument("--block-pairs", type=int, default=2)
    ap.add_argument("--cache-mb", type=int, default=4, help="MiB of stored inputs per worker")
    ap.add_argument("--keyed-if-better", action="store_true", help="time with keyed draws if they reuse more")
    ap.add_argument("--force", action="store_true", help="time the cache even if the probe says it can't pay")
    a = ap.parse_args()
    {"probe": mode_probe, "bench": mode_bench}[a.mode](a)


if __name__ == "__main__":
    main()
