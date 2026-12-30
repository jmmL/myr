"""Matches of the rebuilt 205 (experiments/2026-12-17_205_lookahead-selfplay.md, section 2c): a trained network against
a7, both inside the same player, every seat with a8's opening rules (exp 200). Go plays both seats (no torch).

  play --kind look     raw, both seats 247's look-ahead player (look tau 0.03, 4 re-dealt worlds, the extended look)
       --kind raw      raw, both networks' own move odds (no look)
       --kind search   both seats full search as 247's candidate (a8 + the extended look in its imagined games)
       Pairs [--from, --to) of the fixed list (--pairs, --seed), seat-swapped, one JSON line per pair in
       OUT/TAG/p_<from>_<to>.jsonl. Resumable; ranges can be played on different machines. Exits 3 when --hours ends it.
  read --rule check    the mid-training check: stop only if the 95% range is wholly below 0.50
       --rule pass     keep if the 95% low end is above 0.50
       --rule seq      searched match, looks at 1,000 / 2,000 / 4,000 pairs (SEQ below)
       --rule none     score only
       Gathers p_*.jsonl for TAG anywhere under --dir (Kaggle folders too), refuses mixed settings -> --out.

Held-out decks; --decks sealed only for the searched match that could crown (exp 280).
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
from anchor_280 import decks as held_out, paired_deals  # noqa: E402
from fork_268 import BELIEF, BR, OR, POOL_TSV, a8_vs_a8, cpu, finish_rule  # noqa: E402
from match_247 import check_lib, play  # noqa: E402

# Looks of the searched match: pairs -> (z that ends it either way: O'Brien-Fleming, two-sided 5% over the three looks;
# futility: end without a keep if the score is below this).
SEQ = {1000: (4.33, 0.493), 2000: (2.96, 0.500), 4000: (1.97, None)}


def look_player():
    """247's extended look as its raw match played it (run_247.sh raw), on both seats."""
    rule = dict(finish_rule(), attackers=0.95)
    return {"look_ext": [True, True], "look_ext_rule": rule}


def config(kind, net0, net1, rows=128):
    ex = {"search": True, "deal_rng": True, "opp_belief": BELIEF, "opp_belief_pool": str(POOL_TSV),
          "open_rule": [OR, OR], "bottom_rule": [BR, BR], "playout_rows": 0}
    if kind == "look":
        ex.update(look_player(), look_tau=[0.03, 0.03], look_k=4)
    elif kind == "search":
        ex.update(a8_vs_a8(rows, 1))
        ex.update(look_player())
    ex["go_net"] = [str(net0), str(net1)]
    return ex


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def key(kind, net0, net1, decks, pairs, seed, n_decks):
    """What must match for two files to be parts of one match (speed switches and the library may differ by machine)."""
    c = config(kind, sha(net0), sha(net1))
    for k in ("playout_batch", "look_cache_mb", "playout_cache_mb"):
        c.pop(k, None)
    s = json.dumps([c, decks, pairs, seed, n_decks], sort_keys=True).replace(str(POOL_TSV), "pool")
    return hashlib.sha256(s.encode()).hexdigest()[:12]


def rows_of(f):
    out = []
    for ln in f.read_text().splitlines() if f.exists() else []:
        try:
            out.append(json.loads(ln))
        except ValueError:  # cut off by a kill: that pair is played again
            continue
    return out


def score(x, z=1.96):
    x = np.asarray(x, float)
    m, se = float(x.mean()), float(x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else float("nan")
    return {"pairs": len(x), "score": round(m, 5), "ci95": round(z * se, 5), "low95": round(m - z * se, 5),
            "high95": round(m + z * se, 5), "se": round(se, 6),
            "sweep_split_loss": [int((x == 1).sum()), int(((x > 0) & (x < 1)).sum()), int((x == 0).sum())]}


def do_play(a):
    ds = held_out(a.decks)
    deals = paired_deals(a.pairs, len(ds), a.seed)
    ex = config(a.kind, a.net0, a.net1)
    check_lib([k for k in ex if k not in ("search", "go_net")])
    d = a.out / a.tag
    d.mkdir(parents=True, exist_ok=True)
    to = min(a.to or a.pairs, a.pairs)
    f = d / f"p_{a.from_:06d}_{to:06d}.jsonl"
    k0 = key(a.kind, a.net0, a.net1, a.decks, a.pairs, a.seed, len(ds))
    old = rows_of(f)
    if any(r["key"] != k0 for r in old):
        raise SystemExit(f"{f} holds pairs of another match")
    done = {r["pair"]: r["score"] for r in old}
    step = 1 if a.kind == "search" else a.chunk
    todo = [k for k in range(a.from_, to) if k not in done]
    chunks = [todo[i:i + step] for i in range(0, len(todo), step)]
    t0, c0 = time.time(), cpu()

    def one(ks):
        if time.time() - t0 > a.hours * 3600:
            return None
        t = time.time()
        sc, st = play(ds, [x for k in ks for x in deals[2 * k:2 * k + 2]], ex, 2)
        return ks, sc, st, time.time() - t

    said, late = 0, False
    with ThreadPoolExecutor(a.workers) as pool, f.open("a") as fh:
        if fh.tell():
            fh.write("\n")
        for x in as_completed([pool.submit(one, c) for c in chunks]):
            r = x.result()
            if r is None:
                late = True
                continue
            ks, sc, st, s = r
            for k, v in zip(ks, sc):
                fh.write(json.dumps({"pair": k, "score": float(v), "key": k0, "s": round(s / len(ks), 2),
                                     "po_dec": st["PoDecisions"], "po_ns": st["PoNanos"], "look_dec": st["LookDec"],
                                     "look_ns": st["LookNanos"], "n": len(ks),
                                     **{x: st[x] for x in ("PoSeatNanos", "PoSeatDecisions") if x in st}}) + "\n")
                done[k] = float(v)
            fh.flush()
            if len(done) - said >= (10 if a.kind == "search" else 200) or len(done) == to - a.from_:
                said = len(done)
                q = score(list(done.values()))
                w = time.time() - t0
                print(f"PROGRESS pairs={len(done)}/{to - a.from_} score={q['score']:.4f} ci95={q['ci95']:.4f} "
                      f"ssl={'/'.join(map(str, q['sweep_split_loss']))} range={a.from_}-{to} wall_h={w / 3600:.2f} "
                      f"cpu_h={(cpu() - c0) / 3600:.2f} cores={(cpu() - c0) / max(w, 1e-9):.2f}", flush=True)
    if late:
        print(json.dumps({"stop": "hours", "pairs": len(done)}), flush=True)
        sys.exit(3)


def judge(x, rule):
    """x: scores of pairs 0..n-1 in order -> the summary with its verdict."""
    s = score(x)
    if rule == "check":
        s["verdict"] = "stop" if s["high95"] < 0.5 else "go"
    elif rule == "pass":
        s["verdict"] = "keep" if s["low95"] > 0.5 else "discard" if s["high95"] < 0.5 else "inconclusive"
    elif rule == "seq":
        s["looks"], s["verdict"] = [], "play on"
        for n, (z, fut) in SEQ.items():
            if len(x) < n:
                break
            q = score(x[:n])
            t = (q["score"] - 0.5) / q["se"] if q["se"] else 0.0
            v = "keep" if t > z else "discard" if t < -z else "stop: no useful gain" if fut and q["score"] < fut else None
            if v is None and n == max(SEQ):
                v = "inconclusive"
            s["looks"].append({"pairs": n, "score": q["score"], "ci95": q["ci95"], "z": round(t, 2), "z_needed": z,
                               "verdict": v or "play on"})
            if v:
                s["verdict"] = v
                break
    return s


def do_read(a):
    by, keys = {}, set()
    for f in sorted(a.dir.rglob(f"{a.tag}/p_*.jsonl")):
        for r in rows_of(f):
            keys.add(r["key"])
            by.setdefault(r["pair"], r["score"])
    if len(keys) != 1:
        raise SystemExit(f"{a.tag}: {len(keys)} different matches under {a.dir}")
    n = 0
    while n in by:
        n += 1
    if n < len(by):
        print(f"{a.tag}: pair {n} is missing; {len(by) - n} later pairs left out", file=sys.stderr)
    if n < a.min_pairs:
        raise SystemExit(f"{a.tag}: {n} pairs in order, {a.min_pairs} needed")
    s = {"tag": a.tag, "rule": a.rule, "key": keys.pop(), **judge([by[k] for k in range(n)], a.rule)}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(s, indent=1))
    print(json.dumps(s), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sp = ap.add_subparsers(dest="mode", required=True)
    p = sp.add_parser("play")
    p.add_argument("--kind", choices=["look", "raw", "search"], required=True)
    p.add_argument("--net0", required=True)
    p.add_argument("--net1", required=True)
    p.add_argument("--tag", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--decks", choices=["open", "sealed"], default="open")
    p.add_argument("--pairs", type=int, required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--from", dest="from_", type=int, default=0)
    p.add_argument("--to", type=int, default=0)
    p.add_argument("--chunk", type=int, default=10, help="raw kinds: pairs per engine")
    p.add_argument("--workers", type=int, default=int(float(os.environ.get("CORES", "4"))))
    p.add_argument("--hours", type=float, default=5.5)
    r = sp.add_parser("read")
    r.add_argument("--dir", type=Path, required=True)
    r.add_argument("--tag", required=True)
    r.add_argument("--rule", choices=["check", "pass", "seq", "none"], required=True)
    r.add_argument("--min-pairs", type=int, default=1)
    r.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    do_play(a) if a.mode == "play" else do_read(a)


if __name__ == "__main__":
    main()
