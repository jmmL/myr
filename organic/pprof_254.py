#!/usr/bin/env python3
"""Exp 254: what Go's profiler costs, and what it says about a8's searched play.

One library (organic/liborganic-254.dylib: 252's a8 library + the ORGANIC_PPROF switch). a8 vs a8 (both seats: a7 +
200's opening rules + cap-64 play-out search with 202's look, as bench_252), the same training-deck pairs, REPS
runs of three arms on the same pairs, order rotating: off, pprof (cpu,allocs), counters (organic/prof254.go: world
preparation by phase, bytes copied per imagined decision, network batch histograms by site and kind, worker barrier
waits; summed over processes into overhead.json "counters", the input 261-263 and 265 read). Measures:
  - overhead: ms per searched move on / off (median ratio; registered prediction <= 5% slower on);
  - identity: pair scores, searched moves, play-outs and worlds must match off vs on (darwin: SIGPROF beside
    Accelerate is unverified; a mismatch means profiles must never ride along result runs);
  - the profile: `go tool pprof -top` of the merged CPU profiles, flat time grouped into network forward
    (GoNet/gonet, BLAS/Accelerate, cgo calls into them), Go GC + allocation, the rest of the engine; the top functions;
    allocation hot spots (-sample_index=alloc_space). Predictions: forward >= 75% of CPU, GC + allocation 3-10%.
-> OUT/overhead.json (+ OUT/prof/rep*/ profiles, OUT/top_cpu.txt, OUT/top_alloc.txt).
Off-cost (the switch absent) is measured by the 253 speed check that the queue runs after 254-build (254 vs 252).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import speed_check as sc  # noqa: E402

FORWARD = re.compile(r"gonet|GoNet|Forward|forward|cblas|sgemm|gemm|BLAS|vDSP|BNNS|Accelerate|libvMisc|AMX|"
                     r"_Cfunc_|cgocall|asmcgocall|_ExternalCode", re.I)
GC = re.compile(r"^runtime\.(gc|mallocgc|scanobject|scanblock|greyobject|markBits|sweep|bgsweep|bgscavenge|"
                r"heapBits|findObject|memclrNoHeapPointers|nextFreeFast|wbBuf|bulkBarrier|typePointers|"
                r"mspan|mcache|mcentral|mheap|(.*[Aa]lloc))")


ARMS = {"off": "", "pprof": "cpu,allocs", "counters": "counters"}
# the a8 paths profiled, labelled separately (Codex, 21 Dec): the fastest validated 252 path (main arms) and the
# crown's own path (the old Go forward, no batching or caches: what 250's `sample` saw, 82% forward) for comparison
FAST252 = {"playout_batch": True, "playout_cache_mb": 4, "look_cache_mb": 4, "look_batch": True}
PATHS = {"fast252": ("c", FAST252), "today": ("vecblas", FAST252),   # today: 295's forward, as matches use it (24 Dec)
          "crown_path": ("go", {})}


def search(lib: Path, cores: int, lo: int, pairs: int, out: Path, prof_dir: Path | None, spec: str = "",
           path: str = "fast252") -> dict:
    gonet, cfg = PATHS[path]
    extra = {"ORGANIC_PPROF": spec, "ORGANIC_PPROF_DIR": str(prof_dir)} if spec else {}
    extra.update(ORGANIC_GONET=gonet, VECLIB_MAXIMUM_THREADS="1")
    jl = out.with_suffix(".jsonl")
    jl.unlink(missing_ok=True)
    rc, text = sc.run([sc.PY, "organic/look_202.py", "search", "--split", "train", "--tau", "0", "--cap", "64",
                       "--crown-cap", "64", "--pairs", "1000", "--seed", str(sc.SEARCH_SEED), "--from", str(lo),
                       "--to", str(lo + pairs), "--chunk", str(pairs), "--go-threads", str(cores), "--hours", "0.5",
                       "--out", str(jl), "--extra", json.dumps(dict(sc.A8, playout_cache_probe=False, **cfg))],
                      dict(sc.lib_env(lib, cores), **extra), out.with_suffix(".log"), 1800)
    recs = [json.loads(x) for x in jl.read_text().splitlines() if x.strip()] if jl.exists() else []
    if rc or not recs:
        raise SystemExit(f"[254] search failed rc={rc}: {text[-500:]}")
    r = recs[0]
    c = r.get("c142", {})
    return {"ms_per_move": r["po_ms_per_decision"], "cpu_s": r["cpu_s"], "wall_s": r["wall_s"],
            "scores": r["pair_scores"], "moves": c.get("po_dec"), "playouts": c.get("po_playouts"),
            "worlds": c.get("po_worlds")}


def merge_counters(files: list[str]) -> dict:
    """Sum the counters-<pid>.json files of the counters arm (one per process) into one summary."""
    if not files:
        return {"error": "no counters files"}
    snaps = [json.loads(Path(f).read_text()) for f in files]

    def add(a, b):
        if isinstance(a, dict):
            return {k: add(a.get(k), b.get(k)) if k in a and k in b else a.get(k, b.get(k)) for k in a | b}
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
            return a + b
        return a
    tot = snaps[0]
    for s in snaps[1:]:
        tot = add(tot, s)
    for site, ph in tot.get("prep", {}).items():   # ratios do not add: recompute them
        dec = ph.get("imagined_decisions", 0)
        if dec:
            ph["bytes_per_imagined_decision"] = (ph.get("copy_bytes", 0) + ph.get("stage_bytes", 0)) / dec
    for b in tot.get("batches", {}).values():
        for h in b.values():
            if h.get("total_calls"):
                h["mean_rows"] = h["total_rows"] / h["total_calls"]
    bar = tot.get("barriers", {})
    if bar.get("busy_ns"):
        bar["wait_share"] = bar["wait_ns"] / (bar["busy_ns"] + bar["wait_ns"])
    tot["files"] = len(files)
    return tot


def pprof_top(lib: Path, files: list[str], index: str = "") -> str:
    cmd = ["go", "tool", "pprof", "-top", "-nodecount=100000"] + ([f"-sample_index={index}"] if index else []) + \
        [str(lib), *files]
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600).stdout


def parse_top(text: str) -> list[tuple[float, str]]:
    """(flat value, function) rows of `go tool pprof -top` (units normalised to the first column's numbers)."""
    rows = []
    unit = {"ns": 1e-9, "us": 1e-6, "µs": 1e-6, "ms": 1e-3, "s": 1.0, "B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6,
            "GB": 1e9, "min": 60.0, "h": 3600.0}
    for ln in text.splitlines():
        m = re.match(r"\s*([\d.]+)(ns|us|µs|ms|s|min|h|B|kB|KB|MB|GB)?\s+[\d.]+%\s+[\d.]+%\s+[\d.]+\w*\s+[\d.]+%\s+(.*)$", ln)
        if m:
            rows.append((float(m.group(1)) * unit.get(m.group(2) or "", 1.0), m.group(3).strip()))
    return rows


def shares(rows: list[tuple[float, str]]) -> dict:
    tot = sum(v for v, _ in rows) or 1.0
    fwd = sum(v for v, f in rows if FORWARD.search(f))
    gc = sum(v for v, f in rows if not FORWARD.search(f) and GC.search(f))
    return {"forward": round(fwd / tot, 4), "gc_alloc": round(gc / tot, 4), "rest": round(1 - (fwd + gc) / tot, 4),
            "top": [[f, round(v / tot, 4)] for v, f in sorted(rows, reverse=True)[:15]]}


def identity(lib: Path, path: str, out: Path, lo: int, pairs: int) -> dict:
    """Does profiling change play? One search thread, because with several the fast maths doesn't repeat itself (exp 310, 7b);
    off is played twice as the control. Four processes at once."""
    from concurrent.futures import ThreadPoolExecutor
    arms = {"off": "", "again": "", **{k: v for k, v in ARMS.items() if v}}
    with ThreadPoolExecutor(len(arms)) as ex:
        got = {k: ex.submit(search, lib, 1, lo, pairs, out / "runs" / f"identity_{k}", out / "identity" / k if v else None, v, path)
               for k, v in arms.items()}
        got = {k: f.result() for k, f in got.items()}
    same = {k: int(all(r[x] == got["off"][x] for x in ("scores", "moves", "playouts", "worlds"))) for k, r in got.items() if k != "off"}
    return {"pairs": [lo, lo + pairs], "moves": got["off"]["moves"], "same_as_off": same}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default="fast252", choices=[k for k in PATHS if k != "crown_path"])
    ap.add_argument("--lib", default="organic/liborganic-254.dylib")
    ap.add_argument("--cores", type=int, default=int(float(os.environ.get("CORES", "8"))))
    ap.add_argument("--out", default="organic/runs/254-pprof")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--pairs", type=int, default=2)
    a = ap.parse_args()
    lib, out = ROOT / a.lib, ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    res = {"lib": a.lib, "lib_sha": sc.sha(lib), "cores": a.cores, "pairs_per_run": a.pairs, "runs": []}
    for i in range(a.reps):
        lo = 100 + i * a.pairs
        order = list(ARMS)
        order = order[i % 3:] + order[:i % 3]   # rotate the arm order per rep
        r = {"rep": i, "pairs": [lo, lo + a.pairs], "order": order}
        for arm in order:
            pd = out / ("prof" if arm == "pprof" else "counters") / f"rep{i}" if ARMS[arm] else None
            r[arm] = search(lib, a.cores, lo, a.pairs, out / "runs" / f"rep{i}_{arm}", pd, ARMS[arm], a.path)
        for arm in ("pprof", "counters"):
            r[f"ratio_{arm}"] = round(r[arm]["ms_per_move"] / r["off"]["ms_per_move"], 4)
            r[f"identical_{arm}"] = int(all(r[arm][k] == r["off"][k] for k in ("scores", "moves", "playouts", "worlds")))
        res["runs"].append(r)
        print(json.dumps({k: v for k, v in r.items() if k.startswith(("rep", "order", "ratio", "identical"))}), flush=True)
    res["path"], res["identity"] = a.path, identity(lib, a.path, out, 100 + (a.reps + 1) * a.pairs, 1)
    print(json.dumps({"identity": res["identity"]}), flush=True)
    # the crown's path, profiled once (pprof + counters together), labelled separately
    cp = out / "crown_path"
    res["crown_path"] = search(lib, a.cores, 100 + a.reps * a.pairs, a.pairs, out / "runs" / "crown_path", cp,
                               "cpu,allocs,counters", "crown_path")
    for arm in ("pprof", "counters"):
        res[f"overhead_{arm}"] = round(statistics.median([r[f"ratio_{arm}"] for r in res["runs"]]) - 1, 4)
        res[f"identical_{arm}"] = int(all(r[f"identical_{arm}"] for r in res["runs"]))
    res["overhead_on"], res["identical"] = res["overhead_pprof"], int(all(res["identity"]["same_as_off"].values()))
    res["counters"] = merge_counters(sorted(glob.glob(str(out / "counters" / "rep*" / "counters-*.json"))))
    cpu = sorted(glob.glob(str(out / "prof" / "rep*" / "cpu-*.pprof")))
    alloc = sorted(glob.glob(str(out / "prof" / "rep*" / "allocs-*.pprof")))
    t0 = time.time()
    top_cpu = pprof_top(lib, cpu)
    (out / "top_cpu.txt").write_text(top_cpu)
    res["cpu_profile"] = shares(parse_top(top_cpu)) if cpu else {"error": "no CPU profiles written"}
    if alloc:
        top_alloc = pprof_top(lib, alloc, "alloc_space")
        (out / "top_alloc.txt").write_text(top_alloc)
        rows = parse_top(top_alloc)
        tot = sum(v for v, _ in rows) or 1.0
        res["alloc_top"] = [[f, round(v / tot, 4)] for v, f in sorted(rows, reverse=True)[:15]]
    cpc = sorted(glob.glob(str(cp / "cpu-*.pprof")))
    if cpc:
        top_cp = pprof_top(lib, cpc)
        (out / "top_cpu_crown_path.txt").write_text(top_cp)
        res["crown_path"]["cpu_profile"] = shares(parse_top(top_cp))
        res["crown_path"]["counters"] = merge_counters(sorted(glob.glob(str(cp / "counters-*.json"))))
    res["pprof_s"] = round(time.time() - t0, 1)
    p = res.get("cpu_profile", {})
    res["predictions"] = {
        "overhead_on_le_5pct": res["overhead_on"] <= 0.05,
        "counters_overhead_le_5pct": res["overhead_counters"] <= 0.05,
        "forward_ge_75pct": p.get("forward", 0) >= 0.75,
        "gc_alloc_3_to_10pct": 0.03 <= p.get("gc_alloc", -1) <= 0.10,
        "identical_on_off": bool(res["identical"])}
    (out / "overhead.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k not in ("runs", "alloc_top")}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
