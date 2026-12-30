"""Exp 331 (bench_325.py plus --step-rounds K: the engine plays K rounds a call). Raw self-play exactly as the trainer collects it (train_a4.Collector, its env settings and engine threads),
a fixed amount of work, with a marker for profilers when the timed window starts. bench_302.py with the trainer's
go_threads and slot split.

  CORES=10 python organic/bench_331.py NET.orgw OUT.json POOL.tsv [POOL2.tsv] [--slots 256] [--rounds 1000] [--pprof DIR]

Slots are split over the pools (one collector each). OUT.json: rows a second, CPU a row, cores used, the time in the Go
step and in Python's row copy, and a hash of every finished row (the same seed plays the same games at any speed).
"""
import argparse
import ctypes
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("net")
ap.add_argument("out")
ap.add_argument("pools", nargs="+")
ap.add_argument("--slots", type=int, default=256)
ap.add_argument("--rounds", type=int, default=1000)
ap.add_argument("--step-rounds", type=int, default=1)
ap.add_argument("--warm", type=int, default=32)
ap.add_argument("--seed", type=int, default=5)
ap.add_argument("--extra", type=json.loads, default={}, help='more engine settings, such as {"all_options": true}')
ap.add_argument("--pprof", default="", help="directory for Go CPU and allocation profiles of the timed window")
args = ap.parse_args()
K = args.step_rounds
if args.warm % K or args.rounds % K:
    ap.error("--warm and --rounds must be multiples of --step-rounds")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np  # noqa: E402

import bench_train  # noqa: E402
import cores  # noqa: E402
import train_a4  # noqa: E402
from env import OPP_SELF, Env  # noqa: E402

TOK, OPT, ROW = ("tok_f", "tok_i"), ("opt_f", "opt_i", "tgt"), \
    ("glo_f", "glo_i", "deck_i", "deck_n", "ntok", "nopt", "seat", "act", "logp", "value", "rec", "rootq")

cores._allow_profiler()   # with PROFILE=1: py-spy is our sibling, not our parent
out, go_threads = Path(args.out), cores.go_threads(None, old=1)
cols = []
for k, pool in enumerate(args.pools):
    e = Env(bench_train.decks(Path(pool)), batch=args.slots // len(args.pools), seed=args.seed + 1000 * k, opp=OPP_SELF,
            extra={"search": True, "record": True, "go_net": [args.net, args.net], "go_threads": go_threads,
                   "split_seats": False, **args.extra})
    e.bind_search()
    e.bind_record()
    e.bind_record_act()
    cols.append(train_a4.Collector(f"c{k}", e, k << 36, 10**9, False))

bar = threading.Barrier(len(cols) + 1)
errors, at = [], {}


def play(c):
    try:
        c._harvest(c.env.search_reset())
        for r in range(0, args.warm + args.rounds, K):
            if r == args.warm:
                bar.wait()
                c.t_step = c.t_harvest = c.cpu_harvest = 0.0
            t = time.perf_counter()
            got = c.env.search_rounds(K) if K > 1 else c.env.search_step()
            t1, c1 = time.perf_counter(), time.thread_time()
            if K > 1:
                c._store_rounds(*got)
            else:
                c._harvest(got)
            c.t_step += t1 - t
            c.t_harvest += time.perf_counter() - t1
            c.cpu_harvest += time.thread_time() - c1
        bar.wait()
    except BaseException as x:
        errors.append(x)
        bar.abort()
        raise


for c in cols:
    threading.Thread(target=play, args=(c,), daemon=True, name=c.name).start()
lib = ctypes.CDLL(os.environ["ORGANIC_LIB"])
try:
    bar.wait()
    if args.pprof and lib.org_pprof_start(args.pprof.encode()):
        raise SystemExit("Go's profiler did not start")
    out.with_suffix(".ready").write_text(str(os.getpid()))
    at["start"], w0, c0 = time.time(), time.perf_counter(), time.process_time()
    bar.wait()
except threading.BrokenBarrierError:
    print("a collector failed:", errors, file=sys.stderr, flush=True)
    os._exit(1)
wall, cpu = time.perf_counter() - w0, time.process_time() - c0
at["end"] = time.time()
out.with_suffix(".done").write_text("")   # profilers stop here: what follows is this script's own hashing
if args.pprof:
    lib.org_pprof_stop()

hashes, games, turns = [], 0, []
for c in cols:
    took, results = c.take()
    a = took.a
    n = len(a["game"])
    games += len(results)
    turns += [r[2] for r in results.values()]
    to, oo = (np.concatenate([[0], np.cumsum(a[k].astype(np.int64))]) for k in ("ntok", "nopt"))
    for i in range(n):
        h = hashlib.md5()
        for keys, s in ((TOK, slice(to[i], to[i + 1])), (OPT, slice(oo[i], oo[i + 1])), (ROW, i)):
            for k in keys:
                h.update(a[k][s].tobytes())
        hashes.append(h.digest())
hashes.sort()
rows = sum(c.env.batch if hasattr(c.env, "batch") else args.slots // len(cols) for c in cols) * args.rounds
res = {"extra": args.extra, "pools": [Path(p).parent.name for p in args.pools], "slots": args.slots, "rounds": args.rounds, "step_rounds": K, "gomaxprocs": os.environ.get("GOMAXPROCS"), "go_threads": go_threads,
       "leanrow": os.environ.get("ORGANIC_LEANROW", "0"), "avx512": os.environ.get("ORGANIC_AVX512", "0"),
       "fastharvest": os.environ.get("ORGANIC_FASTHARVEST", "0"), "window": at, "wall_s": round(wall, 2),
       "rows_a_second": round(rows / wall), "cpu_us_a_row": round(cpu / rows * 1e6, 1), "cores": round(cpu / wall, 2),
       "go_step_s": [round(c.t_step, 2) for c in cols], "harvest_s": [round(c.t_harvest, 2) for c in cols],
       "harvest_cpu_s": [round(c.cpu_harvest, 2) for c in cols], "games": games,
       "turns": round(float(np.mean(turns)), 2) if turns else None, "rows_hashed": len(hashes),
       "hash": hashlib.md5(b"".join(hashes)).hexdigest()}
out.write_text(json.dumps(res))
print(json.dumps(res), flush=True)
os._exit(0)
