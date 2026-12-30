"""Exp 329, part 1: a9 against gorge's own hand-written bot (experiments/2026-12-24_329_rule-based-bots.md).

The opponent is dirac/search/hbot, gorge's heuristic bot ported onto our engine: DraftZero's yardstick ("82.0% of 1,000
games against gorge's heuristic bot"). It reads only the public board and its own hand. Every game is seat-swapped on the
usual held-out Foundations decks (the pool's eval split, minus the sealed crowning decks), which no network trained on.

  arms   raw      a9's network alone: no opening rules, no search
         open     the network with a9's opening rules, no search
         search   a9 as crowned: opening rules, 56 worlds a candidate, a8's search settings
  play   --arm A --from I --to J     resumable; one line a pair in OUT/hbot/A/p_I_J.jsonl (read looks in any subfolder)
  read                               every arm's score with its 95% range, and search against no search on the same deals

Environment as in organic/run_329.sh. All arms share the deals, so pair k is the same two decks and the same shuffles.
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
import search_248 as s248  # noqa: E402
from anchor_280 import decks as fdn_decks, paired_deals  # noqa: E402
from match_289 import need_vec  # noqa: E402
from match_205 import rows_of, score, sha  # noqa: E402
from match_247 import check_lib  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CROWN = "organic/runs/305-crown-206/final/"
BOT = {"net": CROWN + "net.orgw", "worlds": 56, "open_rule": CROWN + "open_rule_23bb195e9fd2.json",
       "bottom_rule": "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"}   # CROWNED_BOT.md
NET_SHA = "b4455248"
SEED = 32902
ARMS = {"raw": 5000, "open": 5000, "search": 2000}   # planned pairs; an arm's pairs are the first of one list
PAIRS = max(ARMS.values())
CHUNK = {"raw": 100, "open": 100, "search": 1}


def config(arm):
    b = BOT
    ex = {"search": True, "deal_rng": True, "go_net": [str(ROOT / b["net"])], "playout_rows": 0}
    if arm != "raw":
        ex.update(open_rule=[str(ROOT / b["open_rule"])], bottom_rule=[str(ROOT / b["bottom_rule"])])
    if arm == "search":
        ex.update(s248.a8_search_keys(argparse.Namespace(rows=128, go_threads=1)))
        ex.update(playout=b["worlds"], playout_look_tau=[0.03], look_cache_mb=4, opp_belief=28366,
                  opp_belief_pool=str(s248.FDN))
    return ex


def play(decks, deals, ex, parallel):
    """-> the score of each deal (a draw or a stopped game counts half) and the engine's counters."""
    from env import END_NATURAL, OPP_HBOT, Env  # noqa: E402
    env = Env(decks, batch=min(len(deals), parallel) * (1 + ex["playout_rows"]), opp=OPP_HBOT, deals=deals,
              max_decisions=4000, mulligans=2, extra=ex)
    env.bind_search()
    obs, sc, ends = env.search_reset(), {}, {}
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        for i in e:
            d, w, c, s = (int(obs[k][i]) for k in ("end_deal", "end_winner", "end_code", "end_seat"))
            sc[d], ends[c] = (float(w == s) if c == END_NATURAL else 0.5), ends.get(c, 0) + 1
        if obs["active"].any():
            raise RuntimeError("a row reached Python although the model is in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    st = env.stats()
    env.close()
    if len(sc) != len(deals):
        raise RuntimeError(f"{len(deals) - len(sc)} deals reported no end")
    return [sc[d] for d in range(len(deals))], {**st, "ends": ends}


def do_play(a):
    ds = fdn_decks("open")
    deals = paired_deals(PAIRS, len(ds), SEED)
    ex = config(a.arm)
    if not sha(ROOT / BOT["net"]).startswith(NET_SHA):
        raise SystemExit("net.orgw is not a9's network")
    check_lib([k for k in ex if k not in ("search", "go_net")])   # an unknown key would be ignored in silence
    need_vec()
    to = min(a.to or ARMS[a.arm], ARMS[a.arm])
    d = a.out / "hbot" / a.arm
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"p_{a.from_:06d}_{to:06d}.jsonl"
    k0 = json.dumps([a.arm, SEED, len(ds), sha(ROOT / BOT["net"])])
    old = rows_of(f)
    if any(r["key"] != k0 for r in old):
        raise SystemExit(f"{f} holds pairs of another match")
    done = {r["pair"] for r in old}
    todo = [k for k in range(a.from_, to) if k not in done]
    n = CHUNK[a.arm]
    chunks = [todo[i:i + n] for i in range(0, len(todo), n)]
    t0, late = time.time(), False

    def one(ks):
        if time.time() - t0 > a.hours * 3600:
            return None
        t = time.time()
        return ks, *play(ds, [x for k in ks for x in deals[2 * k:2 * k + 2]], ex, 256), time.time() - t

    with ThreadPoolExecutor(a.workers if n == 1 else 1) as pool, f.open("a") as fh:
        if fh.tell():
            fh.write("\n")
        for x in as_completed([pool.submit(one, c) for c in chunks]):
            if x.result() is None:
                late = True
                continue
            ks, sc, st, s = x.result()
            for i, k in enumerate(ks):
                r = {"pair": k, "key": k0, "games": sc[2 * i:2 * i + 2], "s": round(s / len(ks), 3)}
                if i == 0:   # the engine's counters are for the whole chunk
                    r.update(ends=st["ends"], panics=st.get("Panics", 0), po_dec=st.get("PoDecisions", 0),
                             po_ns=st.get("PoNanos", 0), playouts=st.get("PoPlayouts", 0), dec=st.get("Decisions", 0))
                fh.write(json.dumps(r) + "\n")
                done.add(k)
            fh.flush()
            if len(done) % (10 * n) < n or len(done) == to - a.from_:   # no score: it is read when the match is over
                print(f"PROGRESS arm={a.arm} pairs={len(done)}/{to - a.from_} wall_h={(time.time() - t0) / 3600:.3f} "
                      f"cores={s248.cpu() / max(time.time() - t0, 1e-9):.2f}", flush=True)
    if late:
        sys.exit(3)


def do_read(a):
    got, out = {}, {"arms": {}}
    for arm in ARMS:
        rows = {}
        for f in sorted(a.out.rglob(f"hbot/{arm}/p_*.jsonl")):
            for r in rows_of(f):
                if rows.setdefault(r["pair"], r)["games"] != r["games"]:
                    raise SystemExit(f"{arm}: pair {r['pair']} is on disk twice with different results")
        if not rows:
            continue
        got[arm] = {k: sum(r["games"]) / 2 for k, r in rows.items()}
        ends = {}
        for r in rows.values():
            for c, v in r.get("ends", {}).items():
                ends[c] = ends.get(c, 0) + v
        out["arms"][arm] = {"planned": ARMS[arm], **score([got[arm][k] for k in sorted(got[arm])]), "ends": ends,
                            "panics": sum(r.get("panics", 0) for r in rows.values()),
                            "ms_per_searched_move": round(sum(r.get("po_ns", 0) for r in rows.values()) / 1e6 /
                                                          max(1, sum(r.get("po_dec", 0) for r in rows.values())), 1)}
    for x, y in (("open", "raw"), ("search", "open")):
        if x in got and y in got:
            both = sorted(set(got[x]) & set(got[y]))
            d = np.array([got[x][k] - got[y][k] for k in both])
            se = d.std(ddof=1) / len(d) ** 0.5
            out[f"{x}_minus_{y}"] = {"pairs": len(d), "diff": round(float(d.mean()), 4), "ci95": round(1.96 * float(se), 4)}
    out["complete"] = all(out["arms"].get(k, {}).get("pairs") == n for k, n in ARMS.items())
    (a.out / "result_hbot.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def do_summary(a):
    """result.json for the queue's look: every score with its 95% range. A measurement, so the verdict decides nothing."""
    h = json.loads((a.out / "result_hbot.json").read_text())["arms"]
    raw, sea = (json.loads((a.out / f"result_mad_{k}.json").read_text()) for k in ("raw", "search"))
    d = sea["minus_raw"]
    text = ["measured: gorge's bot " + ", ".join(f"{k} {v['score']:.1%} +-{v['ci95']:.1%}" for k, v in h.items())]
    text += [f"Mad {k} {r['score']:.1%} +-{r['ci95'][1] - r['score']:.1%}" for k, r in (("raw", raw), ("search", sea))]
    text += [f"search less raw {d['difference']:+.1%} +-{d['ci95']:.1%}"]
    res = {"verdict": "; ".join(text), "pairs": sea["pairs"], "score": sea["score"], "ci95": sea["ci95"][1] - sea["score"]}
    (a.out / "result.json").write_text(json.dumps(res, indent=1))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=("play", "read", "summary"))
    p.add_argument("--arm", choices=list(ARMS), default="search")
    p.add_argument("--from", dest="from_", type=int, default=0)
    p.add_argument("--to", type=int, default=0)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--hours", type=float, default=9.0)
    p.add_argument("--out", type=Path, default=ROOT / "organic/runs/329-rule-bots")
    a = p.parse_args()
    {"play": do_play, "read": do_read, "summary": do_summary}[a.cmd](a)


if __name__ == "__main__":
    main()
