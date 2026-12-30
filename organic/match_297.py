"""Exp 297, the bundle (experiments/2026-12-22_297_bundle-candidate.md): its settings, the same-games check of its engine
and the timing of both bots inside the same games. The deciding match is play_297.py's.

BASE is the bot the bundle is compared with. Without --base it is a8. A new crown needs a folder, no change here: either
exp 305's own (plan.json + net.orgw, e.g. organic/runs/305-crown-206/final) or one with base.json {"net", "open_rule",
"bottom_rule", "worlds"} (paths from the repo's root). Both seats play BASE's network, rules, search and number of
imagined worlds; model 0, the bundle, adds the members' settings (members()).

  trace  plays pairs [--from, --to) with every move recorded -> OUT/TAG/<pair>.jsonl. --who base: BASE on both seats, the
         engine's new switches off; bundle: model 0 plays the bundle. --extra: more Config keys (JSON). Resumable; a TAG
         begun by another library, forward or config is refused
  same   compares TAGs of OUT pair by pair with the first: any other move, end, winner or amount of search, or a missing
         pair, fails (exit 1). --moves: the amount of search may differ (310's playout_drop_z saves some)
  same-mh3  the same for two search_248.py match folders of OUT (run_297.sh same)
  time   the bundle against BASE, one JSON line a pair -> OUT/time.jsonl (resumable), then OUT/time.json: both bots' mean
         time per searched move, the ratio with its 95% range, the typical pair's ratio and the slowest 1%. A pair's two
         games run at once, so it plays half as many pairs as there are cores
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
from fork_268 import A7, BELIEF, BR, OR, POOL_TSV, a8_vs_a8, finish_rule  # noqa: E402
from match_247 import check_lib, play  # noqa: E402
from match_289 import need_vec  # noqa: E402
from parity_245 import compare_traces, load_trace  # noqa: E402
from same_298 import chunks  # noqa: E402

SEED_TRACE, SEED_TIME = 29706, 29705
KEYS = ("PoSeatNanos", "PoSeatDecisions", "PoSeatMsHist", "PoSeatMaxNanos")
WORK = ("PoDecisions", "PoCands", "PoPlayouts", "PoEvals", "LookDec", "LookEvals")   # search done; no cache or batch counts
BIN_MS = 50   # PoSeatMsHist's bins; the last (199) holds everything from 9.95 s up


def members():
    """The bundle's settings on top of BASE, for model 0. 247: run_247.sh cand_json. 249: fair dealing of the hidden hand.
    The last line keeps its time near a8's (the 297 report): imagined combats are played on for at most 4 moves, 310's rule
    drops beaten candidates, and a search starts no new round after 10,000 network asks."""
    return {"unbiased_deal": True, "look_ext_combat_cap": 4, "playout_drop_z": [2, 0], "playout_max_asks": [10000, 0],
            "look_ext": [True, False], "look_ext_rule": dict(finish_rule(), attackers=0.95)}


def load_base(base):
    """-> {"net", "open_rule", "bottom_rule", "worlds"}; see BASE above."""
    if not base:
        return {"net": str(A7), "open_rule": OR, "bottom_rule": BR, "worlds": 64}
    f = Path(base) / "base.json"
    if f.exists():
        b = json.loads(f.read_text())
    else:   # exp 305's: its match must have had these worlds and this network
        p = json.loads((Path(base) / "plan.json").read_text())
        b = {"net": str(Path(base) / "net.orgw"), "sha256": p["sha256"], "open_rule": p["open_rule"],
             "bottom_rule": p["bottom_rule"], "worlds": p["worlds"]}
    got = hashlib.sha256(Path(b["net"]).read_bytes()).hexdigest()
    if not got.startswith(b.get("sha256", got)):
        raise SystemExit(f"{b['net']} is not the network of {base}")
    return {k: b[k] for k in ("net", "open_rule", "bottom_rule", "worlds")}


def config(base, bundle, extra=None):
    b = load_base(base)
    ex = {"search": True, "deal_rng": True, "opp_belief": BELIEF, "opp_belief_pool": str(POOL_TSV)}
    ex.update(a8_vs_a8(128, 1))
    ex.update(go_net=[str(b["net"])] * 2, open_rule=[b["open_rule"]] * 2, bottom_rule=[b["bottom_rule"]] * 2,
              look_cache_mb=4, playout=b["worlds"], opp_playout=b["worlds"])
    if bundle:
        ex.update(members(), cache_key128=True)   # 310's memory of answers: same moves, both bots
    ex.update(extra or {})
    return ex


def setup_of(ex):
    """What a run's results depend on: a rebuilt library, another forward or another config is another setup."""
    lib = hashlib.sha256(Path(os.environ["ORGANIC_LIB"]).read_bytes()).hexdigest()[:16]
    return json.dumps([lib, os.environ.get("ORGANIC_GONET"), ex], sort_keys=True)


def run_pairs(a, todo, one):
    """one(pair) over todo on a.workers threads until a.hours are up; yields (pair, result)."""
    t0 = time.time()

    def go(k):
        return one(k) if time.time() - t0 < a.hours * 3600 else None
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {pool.submit(go, k): k for k in todo}
        for f in as_completed(jobs):
            r = f.result()
            if r is not None:
                yield jobs[f], r


def do_trace(a):
    ds, d = held_out("open"), a.out / a.tag
    d.mkdir(parents=True, exist_ok=True)
    deals = paired_deals(a.to, len(ds), SEED_TRACE)
    ex = config(a.base, a.who == "bundle", json.loads(a.extra))
    check_lib([k for k in ex if k not in ("search", "go_net")] + ["move_trace"])

    setup, sf = setup_of(ex), d / "setup.json"
    if sf.exists() or any(d.glob("*.jsonl")):
        if not sf.exists() or sf.read_text() != setup:
            raise SystemExit(f"{d} holds traces of another library, forward or config")
    sf.write_text(setup)

    def one(k):
        tmp, f = d / f"{k}.tmp", d / f"{k}.jsonl"
        tmp.unlink(missing_ok=True)
        t = time.time()
        sc, st = play(ds, deals[2 * k:2 * k + 2], dict(ex, move_trace=str(tmp)), 2)
        (d / f"{k}.work.json").write_text(json.dumps({x: st[x] for x in WORK}))
        tmp.rename(f)
        return float(sc[0]), st["PoDecisions"], time.time() - t
    todo = [k for k in range(a.from_, a.to) if not (d / f"{k}.jsonl").exists()]
    n = 0
    for k, (sc, dec, s) in run_pairs(a, todo, one):
        n += 1
        print(f"PROGRESS {a.tag} pair {k} ({n}/{len(todo)}): {dec} searched moves, {s:.0f} s", flush=True)
    if n < len(todo):
        raise SystemExit(f"out of time: {n} of {len(todo)} pairs played")


def do_same(a):
    tags = a.tag.split(",")
    if len(set(tags)) < 2 or len(set(tags)) != len(tags):
        raise SystemExit("same needs --tag REF,NEW[,NEW...], all different")
    names = [{int(f.stem) for f in (a.out / t).glob("*.jsonl") if (a.out / t / f"{f.stem}.work.json").exists()} for t in tags]
    want = set(range(a.from_, a.to))
    if not want:
        raise SystemExit("no pairs to compare")
    ok, res = all(n >= want for n in names), {}
    for t in tags[1:]:
        moves = differ = games = 0
        for k in sorted(want & names[0] & names[tags.index(t)]):
            r, n = (load_trace(a.out / x / f"{k}.jsonl") for x in (tags[0], t))
            c = compare_traces(r, n)
            wr, wn = (json.loads((a.out / x / f"{k}.work.json").read_text()) for x in (tags[0], t))
            if a.moves:
                wr = wn
            if wr != wn:
                c["diffs"].append({"pair": k, "search": [wr, wn]})
            bad = (wr != wn) + c["differing"] + len(c["missing"]) + (len(r) != 2)
            if bad:
                print(f"pair {k}, {tags[0]} against {t}: {json.dumps(c['diffs'] or c['missing'])}")
            differ += bad
            games += c["compared"]
            moves += sum(len(x["moves"]) for x in r.values())
        res[t] = {"games": games, "moves": moves, "differ": differ}
        ok &= games == 2 * len(want) and differ == 0
    print(json.dumps({"ref": tags[0], "pairs": len(want), "same": ok, **res}))
    if not ok:
        raise SystemExit(1)


def do_same_mh3(a):
    ref, new = (a.out / t for t in a.tag.split(","))
    (r, lost_r, nr), (n, lost_n, nn) = chunks(ref), chunks(new)
    c = compare_traces(r, n)
    ok = nr == nn == a.to and c["compared"] > 0 and not c["differing"] and not c["missing"] and lost_r == lost_n
    print(json.dumps({"pairs": [nr, nn], "wanted": a.to, "same": ok, "games": c["compared"], "differ": c["differing"],
                      "missing": c["missing"], "crashed": [sorted(lost_r), sorted(lost_n)], "diffs": c["diffs"][:5]}))
    if not ok:
        raise SystemExit(1)


def tail_ms(h, q):
    """Quantile q of the times in ms, linear inside its bin."""
    c = np.cumsum(h)
    k = min(int(np.searchsorted(c, q * c[-1])), len(h) - 1)
    return BIN_MS * (k + (q * c[-1] - (c[k] - h[k])) / max(h[k], 1))


def summary(rows):
    """Both bots' times in the same games. The ranges resample whole pairs: moves of one game are alike, and a few long
    games hold most of the time (exp 305)."""
    rows = [r for r in rows if min(r["PoSeatDecisions"]) > 0]
    if not rows:
        return {"pairs": 0}
    ns, dec, h = (np.array([r[k] for r in rows], float) for k in KEYS[:3])
    n = len(rows)

    def stats(i):
        ms = ns[i].sum(0) / dec[i].sum(0) / 1e6
        hh = h[i].sum(0)
        p99 = [tail_ms(hh[s], 0.99) for s in (0, 1)]
        return [ms[0] / ms[1], p99[0] / p99[1]]
    rng = np.random.default_rng(0)
    boot = np.array([stats(rng.integers(n, size=n)) for _ in range(2000)])
    mean, p99 = stats(np.arange(n))
    lg = np.log((ns[:, 0] / dec[:, 0]) / (ns[:, 1] / dec[:, 1]))
    typ, se = lg.mean(), lg.std(ddof=1) / np.sqrt(n) if n > 1 else float("nan")
    H = h.sum(0)
    bots = {}
    for s, who in enumerate(("bundle", "base")):
        bots[who] = {"moves": int(dec[:, s].sum()), "ms_mean": round(ns[:, s].sum() / dec[:, s].sum() / 1e6, 1),
                     "ms_p99": round(tail_ms(H[s], 0.99)), "share_over_1s": round(float(H[s][20:].sum() / H[s].sum()), 4),
                     "over_9.95s": int(H[s][-1]), "slowest_ms": round(max(r["PoSeatMaxNanos"][s] for r in rows) / 1e6)}

    def rg(k):
        return [round(float(x), 3) for x in np.quantile(boot[:, k], (0.025, 0.975))]
    return {"pairs": n, "mean_ratio": round(mean, 3), "mean_ratio95": rg(0), "typical_pair_ratio": round(float(np.exp(typ)), 3),
            "typical_pair95": [round(float(np.exp(typ + z * se)), 3) for z in (-1.96, 1.96)],
            "slowest_1pct_ratio": round(p99, 3), "slowest_1pct95": rg(1), **bots}


def read_rows(f):
    """The whole lines of a results file. A kill can cut the last one off: it is dropped, and its pair is played again."""
    if not f.exists():
        return []
    rows = []
    for ln in f.read_text().splitlines():
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            print(f"{f}: dropped a cut-off line", flush=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r) + "\n" for r in rows))
    tmp.rename(f)
    return rows


def do_time(a):
    ds = held_out("open")
    deals = paired_deals(a.to, len(ds), SEED_TIME)
    ex = config(a.base, True, json.loads(a.extra))
    check_lib([k for k in ex if k not in ("search", "go_net")] + ["PoSeatMsHist"])
    a.out.mkdir(parents=True, exist_ok=True)
    f = a.out / "time.jsonl"
    a.workers = max(1, a.workers // 2)   # pairs at once
    setup = json.dumps([a.workers, setup_of(ex)])
    rows = read_rows(f)
    if any(r["setup"] != setup for r in rows):
        raise SystemExit(f"{f} holds times of another setup")
    done = {r["pair"] for r in rows}

    def one(k):
        sc, st = play(ds, deals[2 * k:2 * k + 2], ex, 2)
        return {"pair": k, "setup": setup, **{x: st[x] for x in KEYS}}   # no score: this isn't a match
    with f.open("a") as fh:
        for k, r in run_pairs(a, [k for k in range(a.from_, a.to) if k not in done], one):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            rows.append(r)
            print(f"PROGRESS time pair {k}: {len(rows)}/{a.to - a.from_}", flush=True)
    res = {"planned": a.to - a.from_, "pairs_at_once": a.workers, "base_folder": a.base, "extra": json.loads(a.extra), **summary(rows)}
    (a.out / "time.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)
    if len(rows) < a.to - a.from_:
        raise SystemExit(3)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["trace", "same", "same-mh3", "time"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--base", default="", help="folder of the bot to compare with (default: a8)")
    ap.add_argument("--tag", default="new", help="trace: this run's name; same: REF,NEW[,NEW...]")
    ap.add_argument("--who", choices=["base", "bundle"], default="base")
    ap.add_argument("--extra", default="{}")
    ap.add_argument("--moves", action="store_true", help="same: compare the games only, not the amount of search")
    ap.add_argument("--from", dest="from_", type=int, default=0)
    ap.add_argument("--to", type=int, required=True)
    ap.add_argument("--workers", type=int, default=int(float(os.environ.get("CORES", "4"))),
                    help="cores to use")
    ap.add_argument("--hours", type=float, default=9.3)
    a = ap.parse_args()
    if a.mode in ("trace", "time") and os.environ.get("ORGANIC_GONET") == "vec":
        need_vec()
    {"trace": do_trace, "same": do_same, "same-mh3": do_same_mh3, "time": do_time}[a.mode](a)


if __name__ == "__main__":
    main()
