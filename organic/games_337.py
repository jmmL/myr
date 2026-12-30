"""Exp 337: do two engines play the same games? Raw play (no search) of fixed deals with one network on both seats.

  play NET POOL OUT.jsonl [--games 2000] [--extra JSON]   every game's moves, by the engine in ORGANIC_LIB
  same A.jsonl B.jsonl                                    exit 1 if any deal's moves, winner or turns differ, or one engine refused it
  score M.jsonl                                           with play --pairs: model 0 (the deal's 4th field) against model 1

ORGANIC_SET and ORGANIC_PLCTR as for any engine run. Deals an engine refuses are left out and counted.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))


def play(a):
    from env import OPP_SELF, Env
    pool = Path(a.pool)
    decks = [pool.parent / "decks" / f"{r.split(chr(9))[0]}.json" for r in pool.read_text().splitlines()[1:]
             if r.split("\t")[1] == "train"]
    decks = decks if a.all_decks else decks[:1200]
    rng = np.random.default_rng(a.seed)
    n = a.games // 2 if a.pairs else a.games
    x, y, s = rng.integers(0, len(decks), n), rng.integers(0, len(decks), n), rng.integers(1, 2**60, n)
    deals = [(int(x[k]), int(y[k]), int(s[k]), i % 2) for i in range(a.games) for k in (i // 2 if a.pairs else i,) if k < n]
    if a.deals:
        deals = [deals[i] for i in a.deals]
    out = Path(a.out)
    out.unlink(missing_ok=True)
    env = Env(decks, batch=min(128, len(deals)), seed=1, opp=OPP_SELF, deals=deals, mulligans=2, extra={
        "search": True, "record": True, "go_net": [a.net, a.net], "deal_rng": True, "split_seats": True, "move_trace": str(out),
        **a.extra})
    env.bind_search()
    env.bind_record()
    env.bind_record_act()
    obs, done = env.search_reset(), 0
    while True:
        done += int((obs["end_game"] >= 0).sum())
        if done + env.stats()["BadDeals"] >= len(deals):
            break
        obs = env.search_step()
    st = {k: v for k, v in env.stats().items() if v and any(w in k for w in ("Games", "Panic", "Bad", "Draw", "Trunc", "Stops"))}
    print(json.dumps({"out": out.name, **st}), flush=True)
    if st.get("Panics"):
        raise SystemExit("engine panics")


def load(path):
    return {r["deal"]: r for r in map(json.loads, Path(path).read_text().splitlines())}


def same(a):
    x, y = load(a.a), load(a.b)
    both = x.keys() & y.keys()
    diff = sorted(k for k in both if any(x[k][f] != y[k][f] for f in ("moves", "winner", "turns")))
    print(json.dumps({"games": len(both), "only_in_one": len(x.keys() ^ y.keys()), "differ": len(diff),
                      "winner_differs": sum(x[k]["winner"] != y[k]["winner"] for k in diff), "first": diff[:5]}), flush=True)
    raise SystemExit(1 if diff or (x.keys() != y.keys()) and not a.refused_ok or len(both) < 100 else 0)


def score(a):
    s = {d: 0.5 if r["code"] != 1 or r["winner"] < 0 else float(r["winner"] == r["seat"]) for d, r in load(a.a).items()}
    p = np.array([(s[d] + s[d + 1]) / 2 for d in s if d % 2 == 0 and d + 1 in s])
    print(json.dumps({"pairs": len(p), "score": round(p.mean(), 5), "ci95": round(1.96 * p.std() / len(p) ** 0.5, 5)}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("play")
    p.add_argument("net")
    p.add_argument("pool")
    p.add_argument("out")
    p.add_argument("--games", type=int, default=2000)
    p.add_argument("--seed", type=int, default=3350)
    p.add_argument("--pairs", action="store_true")
    p.add_argument("--all-decks", action="store_true", help="draw from the whole pool, not its first 1,200 decks")
    p.add_argument("--deals", type=lambda x: [int(i) for i in x.split(",")], help="only these of the --games deals, numbered 0, 1, ... in the output")
    p.add_argument("--extra", type=json.loads, default={})
    p = sub.add_parser("same")
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("--refused-ok", action="store_true", help="deals that only one engine refused are counted, not a failure")
    p = sub.add_parser("score")
    p.add_argument("a")
    a = ap.parse_args()
    {"play": play, "same": same, "score": score}[a.mode](a)
