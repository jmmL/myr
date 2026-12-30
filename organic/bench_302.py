"""Exp 302: raw self-play as the trainer collects it (train_a4.Collector threads, each on its own env), a fixed amount of work.

  CORES=4 python organic/bench_302.py NET.orgw POOL.tsv [POOL2.tsv] [--slots 128] [--rounds 1000] [--warm 30] [--seed 5]

One collector per pool. Every collector plays WARM + ROUNDS lockstep rounds, so two runs of the same seed play the same
games however fast they go. Prints one JSON line: rows a second and CPU a row over the last ROUNDS, and a hash of every
row of every finished game (inputs, move, log-probability, value). Rows are hashed without their game id: slots take ids
in whatever order they start their games."""
import argparse
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("net")
ap.add_argument("pools", nargs="+")
ap.add_argument("--slots", type=int, default=128)
ap.add_argument("--rounds", type=int, default=1000)
ap.add_argument("--warm", type=int, default=30)
ap.add_argument("--seed", type=int, default=5)
ap.add_argument("--extra", type=json.loads, default={}, help='more engine settings, such as {"all_options": true}')
args = ap.parse_args()

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np  # noqa: E402

import bench_train  # noqa: E402
import train_a4  # noqa: E402
from env import OPP_SELF, Env  # noqa: E402

TOK, OPT, ROW = ("tok_f", "tok_i"), ("opt_f", "opt_i", "tgt"), \
    ("glo_f", "glo_i", "deck_i", "deck_n", "ntok", "nopt", "seat", "act", "logp", "value", "rec", "rootq")

cols = []
for k, pool in enumerate(args.pools):
    e = Env(bench_train.decks(Path(pool)), batch=args.slots, seed=args.seed + 1000 * k, opp=OPP_SELF,
            extra={"search": True, "record": True, "go_net": [args.net, args.net], "go_threads": 1, "split_seats": False,
                   **args.extra})
    e.bind_search()
    e.bind_record()
    e.bind_record_act()
    cols.append(train_a4.Collector(f"c{k}", e, k << 36, 10**9, False))

bar = threading.Barrier(len(cols) + 1)
errors = []


def play(c):
    try:
        c._harvest(c.env.search_reset())
        for r in range(args.warm + args.rounds):
            if r == args.warm:
                bar.wait()
            c._harvest(c.env.search_step())
        bar.wait()
    except BaseException as x:
        errors.append(x)
        bar.abort()
        raise


for c in cols:
    threading.Thread(target=play, args=(c,), daemon=True).start()
try:
    bar.wait()
    w0, c0 = time.perf_counter(), time.process_time()
    bar.wait()
except threading.BrokenBarrierError:
    print("a collector failed:", errors, file=sys.stderr, flush=True)
    os._exit(1)
wall, cpu = time.perf_counter() - w0, time.process_time() - c0

# exp 271: hash what every network reads of the summary, so runs with and without ORGANIC_INPUTS3=1 can be compared
CUT = {"glo_f": 24, "glo_i": 8}
hashes, games, extras = [], 0, 0
for c in cols:
    a = c.take()[0].a
    n = len(a["game"])
    games += len(np.unique(a["game"]))
    to, oo = (np.concatenate([[0], np.cumsum(a[k].astype(np.int64))]) for k in ("ntok", "nopt"))
    for i in range(n):
        h = hashlib.md5()
        for keys, s in ((TOK, slice(to[i], to[i + 1])), (OPT, slice(oo[i], oo[i + 1])), (ROW, i)):
            for k in keys:
                h.update((a[k][s][:CUT[k]] if k in CUT else a[k][s]).tobytes())
        hashes.append(h.digest())
    extras += int((a["glo_i"][:, 8:9] > 0).sum())  # rows with a V3 stack or build entry
hashes.sort()
rows = len(cols) * args.slots * args.rounds
print(json.dumps({"leanrow": os.environ.get("ORGANIC_LEANROW", "0"), "gonet": os.environ.get("ORGANIC_GONET", ""),
                  "collectors": len(cols), "slots": args.slots, "rounds": args.rounds, "wall_s": round(wall, 2),
                  "rows_a_second": round(rows / wall), "cpu_us_a_row": round(cpu / rows * 1e6, 1), "cores": round(cpu / wall, 2),
                  "inputs3": os.environ.get("ORGANIC_INPUTS3", "0"), "entry_rows": extras, "games_hashed": games, "rows_hashed": len(hashes), "hash": hashlib.md5(b"".join(hashes)).hexdigest()}), flush=True)
os._exit(0)
