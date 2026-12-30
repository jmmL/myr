"""Exp 311: 301's final network (K2) against 239's J2, both with the MH3 bot's search, on MH3; and a smaller check on
Foundations (experiments/2026-12-23_311_mh3-bot-match.md).

Both seats play exp 298's settings (a8's cheap search: cap 64 worlds, stop rule z 2 / eq 0.005, tau 0.0067, 2 turns / 40
decisions, look-ahead imagined games tau 0.03 k 1, unbiased_deal, seen_worlds, stall_skip, imagined opponents from per-set
closed lists), no opening rules. The only difference is the network, which each bot also uses to imagine the other player.
One pair at a time per core, as in match_305.py, and both bots are timed in the same games.

  play    --tag mh3|fdn --from A --to B   pairs A..B-1 -> OUT/s/TAG/p_A_B.jsonl, one line a pair, resumable
  read    --tag mh3 --look 600|1200       every part under OUT; exits 1 when the match is over at that look
  read    --tag fdn
A pair is left out of the score when the engine refused it or stopped one of its games as unsupported (counted, by
reason). A crashed or over-long game scores half a win. `worst` counts every stopped, crashed or over-long game as a loss for K2.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import search_248 as s248  # noqa: E402
from anchor_280 import decks as fdn_decks, paired_deals  # noqa: E402
from fork_268 import cpu  # noqa: E402
from match_205 import rows_of, score, sha  # noqa: E402
from match_289 import need_vec  # noqa: E402
from match_305 import seat_times  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
K2 = ROOT / "organic/runs/301-mh3-joint-more/K2/final.orgw"
J2 = s248.J2
MATCH = {"mh3": (1200, 31101), "fdn": (500, 31102)}   # pairs, seed
# pairs -> (z that ends it either way: O'Brien-Fleming, two-sided 5% over two looks; end if the score is below this)
LOOKS = {600: (2.797, 0.500), 1200: (1.977, None)}
MIN_THERE = 0.97       # share of a look's pairs that must have been tried
FDN_LOW = 0.47         # the Foundations check: 95% low end above this
MAX_CRASH, MAX_STOP, MAX_REFUSED, MAX_SLOWER = 0.002, 0.01, 0.05, 1.10


def eval_decks(tag):
    return fdn_decks("open") if tag == "fdn" else s248.eval_decks(s248.MH3)   # never a sealed deck


def config(out):
    ex = {"search": True, "deal_rng": True, "go_net": [str(K2), str(J2)], "opp_belief": 28366,
          "opp_belief_pools": [s248.belief_pool(p, out) for p in (s248.MH3, s248.FDN)], "panic_stop_frac": 0.02,
          "unbiased_deal": True, "seen_worlds": True, "stall_skip": True}
    ex.update(s248.a8_search_keys(argparse.Namespace(rows=128, go_threads=1)))
    ex.update({f"opp_{k}": ex[k] for k in ("playout", "playout_tau", "playout_stop_z", "playout_stop_eq")})
    ex.update(playout_look_tau=[0.03, 0.03], look_cache_mb=4)   # the cache never changes a move (exp 274)
    return ex


def key(ex, tag):
    """What must match for two files to be parts of one match (speed switches, paths and the library may differ)."""
    c = {k: v for k, v in ex.items() if k not in ("playout_batch", "look_cache_mb", "playout_cache_mb", "opp_belief_pools")}
    c["go_net"] = [sha(p) for p in ex["go_net"]]
    c["pools"] = [sha(p) for p in ex["opp_belief_pools"]]
    return hashlib.sha256(json.dumps([c, tag, MATCH[tag]], sort_keys=True).encode()).hexdigest()[:12]


def check_lib(ex):
    s248.check_lib()
    lib = Path(os.environ["ORGANIC_LIB"]).read_bytes()
    lacks = [k for k in (*ex, "PoSeatNanos") if k not in ("search", "go_net") and k.encode() not in lib]
    if lacks:
        raise SystemExit(f"{os.environ['ORGANIC_LIB']} lacks {lacks}")   # an unknown key would be ignored in silence
    need_vec()


def one_pair(decks, deals, ex, trace):
    """-> the pair's record. A refused pair has score None; a stopped one keeps its raw score and is left out by read."""
    trace.unlink(missing_ok=True)
    sc, st = s248.play_chunk(decks, deals, {**ex, "move_trace": str(trace)}, 2)
    stopped = s248.stopped_games(trace, st, sc)
    trace.unlink(missing_ok=True)
    whole = len(sc) == 2
    bad = set(stopped) | set(st["cut_deals"])
    r = {"score": (sc[0] + sc[1]) / 2 if whole else None, "games": len(sc), "panics": st.get("Panics", 0),
         "stopped": sorted(stopped.values()), "cut": len(st["cut_deals"]),
         "worst": sum(0.0 if g in bad else sc[g] for g in (0, 1)) / 2 if whole else None,
         "po_dec": st["PoDecisions"], "po_ns": st["PoNanos"], "hist": np.trim_zeros(list(st.get("PoMsHist", [0])), "b")}
    r["hist"] = [int(x) for x in r["hist"]]
    r.update({x: list(st[x]) for x in ("PoSeatNanos", "PoSeatDecisions")})
    return r


def do_play(a):
    pairs, seed = MATCH[a.tag]
    ds = eval_decks(a.tag)
    deals = paired_deals(pairs, len(ds), seed)
    ex = config(a.out)
    check_lib(ex)
    d = a.out / "s" / a.tag
    d.mkdir(parents=True, exist_ok=True)
    to = min(a.to or pairs, pairs)
    f = d / f"p_{a.from_:06d}_{to:06d}.jsonl"
    k0 = key(ex, a.tag)
    old = rows_of(f)
    if any(r["key"] != k0 for r in old):
        raise SystemExit(f"{f} holds pairs of another match")
    done = {r["pair"]: r for r in old}
    todo = [k for k in range(a.from_, to) if k not in done]
    print(json.dumps({"tag": a.tag, "key": k0, "nets": [sha(K2), sha(J2)], "pairs": [a.from_, to], "decks": len(ds)}), flush=True)
    t0, c0, late = time.time(), cpu(), False

    def one(k):
        if time.time() - t0 > a.hours * 3600:
            return None
        t = time.time()
        return k, one_pair(ds, deals[2 * k:2 * k + 2], ex, d / f"trace_{k:06d}.jsonl"), time.time() - t

    with ThreadPoolExecutor(a.workers) as pool, f.open("a") as fh:
        if fh.tell():
            fh.write("\n")   # a line cut off by a kill ends here
        for x in as_completed([pool.submit(one, k) for k in todo]):
            if x.result() is None:
                late = True
                continue
            k, r, s = x.result()
            done[k] = r
            fh.write(json.dumps({"pair": k, "key": k0, "s": round(s, 1), **r}) + "\n")
            fh.flush()
            crashed = sum(q["panics"] for q in done.values())
            if len(done) % 10 == 0 or len(done) == to - a.from_:
                w = time.time() - t0
                print(f"PROGRESS pairs={len(done)}/{to - a.from_} crashes={crashed} wall_h={w / 3600:.2f} "
                      f"cores={(cpu() - c0) / max(w, 1e-9):.2f}", flush=True)
            if crashed > max(3, 0.04 * len(done)):   # 2% of games: a broken engine
                pool.shutdown(wait=False, cancel_futures=True)
                raise SystemExit(f"{crashed} crashes in {len(done)} pairs")
    if late:
        print(json.dumps({"stop": "hours", "pairs": len(done)}), flush=True)
        sys.exit(3)


def summary(rows, z):
    """rows: one record a pair tried, in pair order."""
    left = [r for r in rows if r["score"] is not None and not r["stopped"]]
    games = sum(r["games"] for r in rows)
    s = {"tried": len(rows), **score([r["score"] for r in left], z), "refused": sum(r["score"] is None for r in rows),
         "stopped_games": sum(len(r["stopped"]) for r in rows), "crashes": sum(r["panics"] for r in rows),
         "cut": sum(r["cut"] for r in rows), "games": games, "time": seat_times(rows)}
    s["stop_reasons"] = {w: sum(r["stopped"].count(w) for r in rows) for w in {x for r in rows for x in r["stopped"]}}
    s["low_worst"] = score([r["worst"] for r in rows if r["worst"] is not None], z)["low95"]
    why = []
    if s["crashes"] > max(1, MAX_CRASH * games):
        why.append(f"{s['crashes']} crashes in {games} games")
    if s["stopped_games"] > max(1, MAX_STOP * games):
        why.append(f"{s['stopped_games']} stopped games in {games}")
    if s["refused"] > MAX_REFUSED * len(rows):
        why.append(f"{s['refused']} of {len(rows)} pairs refused")
    return {**s, "no_verdict": why}


def judge(by, look):
    """by: pair -> record. Every look up to `look` is read in order, each on its own first pairs."""
    res = {"looks": [], "verdict": "play on"}
    for n, (z, fut) in LOOKS.items():
        if n > look:
            break
        rows = [by[k] for k in range(n) if k in by]
        if len(rows) < MIN_THERE * n:
            raise SystemExit(f"only {len(rows)} of the first {n} pairs are here")
        q = summary(rows, z)
        t = (q["score"] - 0.5) / q["se"]
        v = "win" if t > z else "loss" if t < -z else "stop: no gain" if fut and q["score"] < fut else None
        if v == "win" and q["low_worst"] <= 0.5:
            q["no_verdict"].append("the win doesn't hold if every stopped or crashed game is a loss")
        if q["no_verdict"]:
            v = "no verdict"
        elif v is None and n == max(LOOKS):
            v = "inconclusive"
        res["looks"].append({**q, "planned": n, "z": round(t, 2), "z_needed": z, "verdict": v or "play on"})
        if v:
            res["verdict"] = v
            break
    return res


def do_read(a):
    by, keys = {}, set()
    for f in sorted(a.out.rglob(f"s/{a.tag}/p_*.jsonl")):
        for r in rows_of(f):
            keys.add(r["key"])
            if by.setdefault(r["pair"], r)["score"] != r["score"]:
                print(f"pair {r['pair']}: two machines, two scores; first kept", flush=True)
    if len(keys) != 1:
        raise SystemExit(f"{len(keys)} different matches under {a.out}")
    res = {"tag": a.tag, "key": keys.pop()}
    if a.tag == "mh3":
        res.update(judge(by, a.look))
        t = res["looks"][-1]["time"]
        res["too_slow"] = bool(t and t["ratio"] > MAX_SLOWER)
    else:
        res.update(summary([by[k] for k in sorted(by)], 1.96))
        if len(by) < MIN_THERE * MATCH["fdn"][0]:
            raise SystemExit(f"only {len(by)} of {MATCH['fdn'][0]} pairs are here")
        res["verdict"] = "no verdict" if res["no_verdict"] else "pass" if res["low95"] > FDN_LOW else "fail"
    (a.out / f"result_{a.tag}{a.look if a.tag == 'mh3' else ''}.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)
    if a.tag == "mh3" and res["verdict"] != "play on" and a.look < max(LOOKS):
        raise SystemExit(f"match over at this look: {res['verdict']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["play", "read"])
    ap.add_argument("--out", type=Path, default=ROOT / "organic/runs/311-mh3-bot-match")
    ap.add_argument("--tag", choices=list(MATCH), default="mh3")
    ap.add_argument("--from", dest="from_", type=int, default=0)
    ap.add_argument("--to", type=int, default=0)
    ap.add_argument("--workers", type=int, default=int(float(os.environ.get("CORES", "4"))))
    ap.add_argument("--hours", type=float, default=9.0)
    ap.add_argument("--look", type=int, choices=list(LOOKS), default=max(LOOKS))
    a = ap.parse_args()
    a.out = a.out.resolve()
    a.out.mkdir(parents=True, exist_ok=True)
    {"play": do_play, "read": do_read}[a.mode](a)


if __name__ == "__main__":
    main()
