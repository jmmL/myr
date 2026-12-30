"""Exp 325: searched play as the matches run it (one engine thread a game), for a fixed time, with markers for profilers.
Both seats play the same bot. A searched game takes minutes on a server processor, so nothing waits for games to end:
the engine's own counters are read at the start and the end of the window.

  ORGANIC_LIB=... ORGANIC_GONET=vec python organic/search_325.py fdn|mh3 NET.orgw OUT.json [--games 12] [--secs 120]
      [--warm 20] [--open-rule F --bottom-rule F] [--pprof DIR]

fdn: a9 (a8's search, 56 worlds, its opening rules). mh3 (needs ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1): the MH3 bot's
search (match_311.py's settings), on MH3 decks. --games run at once (two a thread of this program, one pair each).
OUT.ready appears when the window starts, OUT.late 45 s before it ends.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import search_248 as s248  # noqa: E402


SPEEDUPS = {"cache_key128": True, "playout_drop_z": [2.0, 2.0]}   # exp 310, both seats: the proven search speed-ups
if os.environ.get("NO_SPEEDUPS"):   # an engine without them (the Mac's 305, 24 Dec)
    SPEEDUPS = {}


def config(a, out: Path) -> dict:
    net = str(Path(a.net).resolve())
    if a.set == "mh3":
        import match_311
        ex = match_311.config(out)
        ex["go_net"] = [net, net]
        ex.update(SPEEDUPS)
        return ex
    import match_205
    from fork_268 import a8_vs_a8
    ex = match_205.config("raw", net, net)   # as match_305: the plain seat settings, then a8's search on both
    ex.update(a8_vs_a8(128, 1))
    ex.update(playout=56, opp_playout=56, look_cache_mb=4)
    ex.update(open_rule=[str(Path(a.open_rule).resolve())] * 2, bottom_rule=[str(Path(a.bottom_rule).resolve())] * 2)
    ex.update(SPEEDUPS)
    return ex


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("set", choices=["fdn", "mh3"])
    ap.add_argument("net")
    ap.add_argument("out")
    ap.add_argument("--games", type=int, default=int(float(os.environ.get("CORES", "4"))))
    ap.add_argument("--secs", type=float, default=120)
    ap.add_argument("--warm", type=float, default=20)
    ap.add_argument("--open-rule", default="")
    ap.add_argument("--bottom-rule", default="")
    ap.add_argument("--pprof", default="")
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    ex = config(a, out.parent)
    lacks = [k for k in SPEEDUPS if k.encode() not in Path(os.environ["ORGANIC_LIB"]).read_bytes()]
    if lacks:
        raise SystemExit(f"the engine lacks {lacks}")   # an unknown key would be ignored in silence
    if os.environ.get("SMALL") == "1":   # rehearsal: does it run, not what it costs
        ex.update(playout=8, opp_playout=8)
    from env import OPP_SELF, Env
    decks = s248.eval_decks(s248.MH3 if a.set == "mh3" else s248.FDN)
    rng = np.random.default_rng(325)
    deals = []
    for _ in range(2000):
        d0, d1, s = int(rng.integers(len(decks))), int(rng.integers(len(decks))), int(rng.integers(1, 2**62))
        deals.append([(d0, d1, s, 0), (d0, d1, s, 1)])
    threads = max(1, a.games // 2)
    envs, ended, lock, done_stats = {}, [0] * threads, threading.Lock(), []

    def play(k):
        n = k
        while True:
            env = Env(decks, batch=2 * (1 + ex["playout_rows"]), opp=OPP_SELF, deals=deals[n % len(deals)], max_decisions=4000,
                      mulligans=2, extra=ex)
            env.bind_search()
            with lock:
                envs[k] = env
            obs = env.search_reset()
            while True:
                e = np.nonzero(obs["end_game"] >= 0)[0]
                ended[k] += len(e)
                if obs["active"].any():
                    raise RuntimeError("a row reached Python although both models are in Go")
                if len(e) == 0:
                    break
                obs = env.search_step()
            with lock:
                done_stats.append(env.stats())
                del envs[k]
                env.close()
            n += threads

    def counters():
        """Sums over finished and running games; the running ones are read while they play (whole numbers, no harm)."""
        with lock:
            sts = done_stats + [e.stats() for e in envs.values()]
        total = {x: sum(s.get(x, 0) for s in sts) for x in ("PoDecisions", "PoNanos", "PoPlayouts", "Panics", "BadDeals")}
        hist = np.zeros(max((len(s.get("PoMsHist", [])) for s in sts), default=0), np.int64)
        for s in sts:
            h = s.get("PoMsHist", [])
            hist[:len(h)] += np.array(h, np.int64)
        return total, hist

    for k in range(threads):
        threading.Thread(target=play, args=(k,), daemon=True).start()
    time.sleep(a.warm)
    lib = ctypes.CDLL(os.environ["ORGANIC_LIB"])
    if a.pprof and lib.org_pprof_start(a.pprof.encode()):
        raise SystemExit("Go's profiler did not start")
    (c0, h0), start, cpu0 = counters(), time.time(), time.process_time()
    out.with_suffix(".ready").write_text(str(os.getpid()))
    samples = []
    while time.time() - start < a.secs:
        time.sleep(min(5, max(0.1, a.secs - (time.time() - start))))
        samples.append([round(time.time() - start, 1), counters()[0]["PoDecisions"] - c0["PoDecisions"]])
        if time.time() - start > a.secs - 45:
            out.with_suffix(".late").touch()
    (c1, h1), wall, cpu = counters(), time.time() - start, time.process_time() - cpu0
    if a.pprof:
        lib.org_pprof_stop()
    dec = c1["PoDecisions"] - c0["PoDecisions"]
    h = np.zeros(max(len(h0), len(h1)), np.int64)
    h[:len(h1)] += h1
    h[:len(h0)] -= h0
    res = {"set": a.set, "games_at_once": 2 * threads, "window": {"start": start, "end": start + wall}, "wall_s": round(wall, 2),
           "cpu_s": round(cpu, 1), "cores": round(cpu / wall, 2), "searched_moves": dec,
           "ms_a_move": round((c1["PoNanos"] - c0["PoNanos"]) / 1e6 / max(dec, 1), 1), "moves_a_second": round(dec / wall, 2),
           "cpu_ms_a_move": round(cpu * 1e3 / max(dec, 1), 1),
           "playouts_a_move": round((c1["PoPlayouts"] - c0["PoPlayouts"]) / max(dec, 1), 1), "panics": c1["Panics"], "bad_deals": c1["BadDeals"],
           "games_ended": sum(ended), "moves_by_time": samples, "ms_hist_50ms_bins": [int(x) for x in np.trim_zeros(h, "b")]}
    out.write_text(json.dumps(res))
    print(json.dumps({k: v for k, v in res.items() if k not in ("moves_by_time", "ms_hist_50ms_bins")}), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
