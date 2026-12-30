"""A bot of ours against gorge's hand-written bot, on Foundations and MH3: an outside yardstick for each champion.

The opponent is dirac/search/hbot, gorge's heuristic bot ported onto our engine. It reads only the public board and its own hand.
Every pair is one deal played from both seats, on held-out draft decks that no network trained on. The bot plays the settings of
its own bot file, as match_sets.py does. Foundations keeps exp 329's decks, seed and shuffles, so a bot is compared with a9 there
pair by pair (--against).

  arms   raw      the network and its raw_settings: no opening rules, no search
         open     the same with the bot's opening rules
         search   the bot as it plays
  match_hbot.py play --bot organic/bots/c1.json --out DIR --set mh3 --arm search --from I --to J    resumable; a line a pair
  match_hbot.py read --out DIR [--against DIR]      every score with its 95% range; --against: a folder of exp 329's p_*.jsonl,
                                                    for the difference on the same deals, arm by arm (Foundations)
Environment as organic/run_sets.sh sets it. A measurement: it adopts and drops nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_sets as M  # noqa: E402
import search_248 as s248  # noqa: E402
from anchor_280 import paired_deals  # noqa: E402
from match_205 import rows_of, score, sha  # noqa: E402
from match_329 import play as games  # noqa: E402

SEED = {"fdn": 32902, "mh3": 32903}   # Foundations: exp 329's
ARMS = {"raw": 5000, "open": 5000, "search": 2000}   # planned pairs a set, the first of one list
MAX_FAILED = 5
CHUNK = {"raw": 100, "open": 100, "search": 1}


def config(path, side, arm, out):
    """match_sets.py's settings for this bot, for the one seat that has a network."""
    p = {"new": path, "old": {side: path}, "mode": "search" if arm == "search" else "raw", "opening_rules": arm != "raw",
         "extra": {}, "change": {}, "budget": 0}
    both = (*M.PAIRS, "go_net", "open_rule", "bottom_rule")
    return {k: [v] if k in both else v for k, v in M.seat(M.config(p, side, out), 0).items()}


def do_play(a):
    path = str(a.bot.resolve().relative_to(M.ROOT))
    ds = M.eval_decks(a.set, "open")
    deals = paired_deals(max(ARMS.values()), len(ds), SEED[a.set])
    ex = config(path, a.set, a.arm, a.out)
    M.check_lib(ex)
    if a.arm == "search":
        M.check_imagined(a.set)
        M.check_tables(a.set, "open", ex)
    x = M.bot(path, a.set)
    if not M.file_sha(M.ROOT / x["net"]).startswith(x["net_sha256"]):
        raise SystemExit(f"{x['net']} is not the network its bot file names")
    k0 = json.dumps([x["name"], a.set, a.arm, SEED[a.set], len(ds), sha(M.ROOT / x["net"]),
                     *(sha(p) if p else "" for k in ("open_rule", "bottom_rule") for p in ex[k]),
                     json.dumps({k: v for k, v in ex.items() if k not in (*M.SPEED, "go_net", "open_rule", "bottom_rule")}, sort_keys=True)])
    to = min(a.to or ARMS[a.arm], ARMS[a.arm])
    f = a.out / a.set / a.arm / f"p_{a.from_:06d}_{to:06d}.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    old = rows_of(f)
    if any(r["key"] != k0 for r in old):
        raise SystemExit(f"{f} holds pairs of another match")
    done = {r["pair"] for r in old}
    todo, n = [k for k in range(a.from_, to) if k not in done], CHUNK[a.arm]
    t0, late, failed = time.time(), False, []

    def one(ks):
        if time.time() - t0 > a.hours * 3600 or len(failed) >= MAX_FAILED:
            return None
        t = time.time()
        try:
            got = games(ds, [d for k in ks for d in deals[2 * k:2 * k + 2]], ex, 256)
        except (Exception, SystemExit) as e:   # the other pairs still count; a few failures in one part mean a real fault
            failed.append(ks[0])
            print(f"FAILED {a.set} {a.arm} at pair {ks[0]}: {e!r}", file=sys.stderr, flush=True)
            return None
        return ks, *got, time.time() - t

    with ThreadPoolExecutor(a.workers if n == 1 else 1) as pool, f.open("a") as fh:
        if fh.tell():
            fh.write("\n")   # a line cut off by a kill ends here
        for fut in as_completed([pool.submit(one, todo[i:i + n]) for i in range(0, len(todo), n)]):
            got = fut.result()
            if got is None:
                late = True
                continue
            ks, sc, st, s = got
            rows = [{"pair": k, "key": k0, "games": sc[2 * i:2 * i + 2], "s": round(s / len(ks), 3)} for i, k in enumerate(ks)]
            # The engine's counters are for the whole chunk, so its lines are written at once.
            rows[0].update(ends=st["ends"], panics=st.get("Panics", 0), po_dec=st.get("PoDecisions", 0), po_ns=st.get("PoNanos", 0))
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
            fh.flush()
            done.update(ks)
            if len(done) % (10 * n) < n or len(done) == to - a.from_:   # no score: it is read when the match is over
                print(f"PROGRESS {a.set} {a.arm} pairs={len(done)}/{to - a.from_} wall_h={(time.time() - t0) / 3600:.3f}", flush=True)
    if failed:
        raise SystemExit(f"{len(failed)} parts failed, the first at pair {failed[0]}; the pairs played are saved")
    if late:
        sys.exit(3)


def pairs(folder, side, arm):
    """{pair: record} of this arm's files under folder, Kaggle's collected parts included."""
    rows = {}
    for f in sorted(folder.rglob(str(Path(side) / arm / "p_*.jsonl"))):
        for r in rows_of(f):
            if rows.setdefault(r["pair"], r)["games"] != r["games"]:
                raise SystemExit(f"{folder}: pair {r['pair']} is on disk twice with different results")
    if len({r["key"] for r in rows.values()}) > 1:
        raise SystemExit(f"{folder} holds more than one match")
    return rows


def less(x, y):
    """The mean of x's pair scores less y's on the pairs both played."""
    d = np.array([sum(x[k]["games"]) - sum(y[k]["games"]) for k in x if k in y]) / 2
    return {"pairs": len(d), "diff": round(float(d.mean()), 4), "ci95": round(float(1.96 * d.std(ddof=1) / len(d) ** 0.5), 4)}


def do_read(a):
    out = {}
    for side in M.SETS:
        got = {arm: r for arm in ARMS if (r := pairs(a.out, side, arm))}
        s = out[side] = {"arms": {}}
        for arm, rows in got.items():
            ends = {}
            for r in rows.values():
                for c, v in r.get("ends", {}).items():
                    ends[c] = ends.get(c, 0) + v
            s["arms"][arm] = {"planned": ARMS[arm], "complete": len(rows) == ARMS[arm], **score([sum(rows[k]["games"]) / 2 for k in sorted(rows)]), "ends": ends,
                              "panics": sum(r.get("panics", 0) for r in rows.values()),
                              "ms_per_searched_move": round(sum(r.get("po_ns", 0) for r in rows.values()) / 1e6 /
                                                            max(1, sum(r.get("po_dec", 0) for r in rows.values())), 1)}
        for x, y in (("open", "raw"), ("search", "open")):
            if x in got and y in got:
                s[f"{x}_minus_{y}"] = less(got[x], got[y])
        if side == "fdn" and a.against:
            s["minus_329"] = {arm: less(rows, r) for arm, rows in got.items() if (r := pairs(a.against, '', arm))}
            if got and not s["minus_329"]:
                raise SystemExit(f"{a.against} holds none of exp 329's pairs")
    (a.out / "result.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=("play", "read"))
    p.add_argument("--bot", type=Path, default=M.ROOT / "organic/bots/c1.json")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--set", choices=M.SETS, default="fdn")
    p.add_argument("--arm", choices=list(ARMS), default="search")
    p.add_argument("--from", dest="from_", type=int, default=0)
    p.add_argument("--to", type=int, default=0)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--hours", type=float, default=9.0)
    p.add_argument("--against", type=Path)
    a = p.parse_args()
    a.out = a.out.resolve()
    a.out.mkdir(parents=True, exist_ok=True)
    {"play": do_play, "read": do_read}[a.cmd](a)


if __name__ == "__main__":
    main()
