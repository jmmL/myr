"""Exp 247 deciding match and timing (experiments/2026-12-20_247_reply-look-search.md, section 1c; 21 Dec 2026:
no fork screen, 1,000 pairs against a8 on the Mac before 239's training).

Model 0 = a8 + the extended look inside its imagined games (run_247.sh cand_json); model 1 = a8 as crowned. Both seats
use the same network, search settings, opening rules and Mac speed switches (fork_268.a8_vs_a8).

  timing  both seats a8, then both seats the candidate, the same training-deck deals, one game at a time at arena
          threads: mean / p95 / p99 ms per searched move (50 ms bins). Reported, never a stop: the match runs either way.
  match   seat-swapped pairs on the sealed crowning decks (organic/sealed.py), resumable by pair; one look at --look
          pairs (stop only if the 99% range is clear of 0.50); keep if the 95% low end at the end is above 0.50.
  read    re-score the pairs on disk.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import islice
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from anchor_280 import decks as held_out, paired_deals  # noqa: E402
from fork_268 import A7, BELIEF, POOL_TSV, a8_vs_a8, cpu, split_decks  # noqa: E402

Z95, Z99 = 1.96, 2.576


def base_config(rows, go_threads):
    ex = {"search": True, "go_net": [str(A7), str(A7)], "deal_rng": True, "opp_belief": BELIEF,
          "opp_belief_pool": str(POOL_TSV)}
    ex.update(a8_vs_a8(rows, go_threads))
    return ex


def check_lib(keys):
    lib = Path(os.environ.get("ORGANIC_LIB", "")).read_bytes()
    missing = [k for k in keys if k.encode() not in lib]
    if missing:  # an older library would silently ignore them
        raise SystemExit(f"{os.environ.get('ORGANIC_LIB')} does not know {missing}")


def play(ds, deals, ex, parallel):
    from env import END_NATURAL, OPP_SELF, Env  # noqa: E402
    env = Env(ds, batch=min(len(deals), parallel) * (1 + ex["playout_rows"]), opp=OPP_SELF, deals=deals,
              max_decisions=4000, mulligans=2, extra=ex)
    env.bind_search()
    obs = env.search_reset()
    score = {}
    while True:
        e = np.nonzero(obs["end_game"] >= 0)[0]
        for i in e:
            d, w, c, s = (int(obs[k][i]) for k in ("end_deal", "end_winner", "end_code", "end_seat"))
            score[d] = (1.0 if w == s else 0.0) if c == END_NATURAL else 0.5
        if obs["active"].any():
            raise RuntimeError("a row reached Python although both models are in Go")
        if len(e) == 0:
            break
        obs = env.search_step()
    st = env.stats()
    env.close()
    if len(score) != len(deals):
        raise RuntimeError(f"{len(deals) - len(score)} deals reported no end")
    return np.array([score[d] for d in range(len(deals))]).reshape(-1, 2).mean(1), st


def ms_stats(ns, dec, hist):
    h = np.array(hist, dtype=float)
    cum = np.cumsum(h) / max(h.sum(), 1)
    return {"searched_moves": dec, "mean_ms": round(ns / max(dec, 1) / 1e6, 1),
            "p95_ms_le": int(50 * (np.searchsorted(cum, 0.95) + 1)), "p99_ms_le": int(50 * (np.searchsorted(cum, 0.99) + 1)),
            "over_1s": round(float(h[20:].sum() / max(h.sum(), 1)), 4)}


def timing(a, cand):
    ds = split_decks("train")
    deals = paired_deals(a.pairs, len(ds), a.seed)
    both = {k: ([v[0], v[0]] if isinstance(v, list) else v) for k, v in cand.items()}
    res = {"go_threads": a.go_threads, "pairs": a.pairs, "seed": a.seed}
    acc = {"a8": [0, 0, None], "cand": [0, 0, None]}
    for p in range(a.pairs):  # arms alternate pair by pair, order swapped, so drift hits both alike
        for name in (("a8", "cand") if p % 2 == 0 else ("cand", "a8")):
            ex = base_config(a.rows, a.go_threads)
            if name == "cand":
                ex.update(both)
            _, st = play(ds, deals[2 * p:2 * p + 2], ex, 1)
            h = np.array(st["PoMsHist"], dtype=float)
            x = acc[name]
            x[0] += st["PoNanos"]
            x[1] += st["PoDecisions"]
            x[2] = h if x[2] is None else x[2] + h
        print(f"PROGRESS timing pairs={p + 1}/{a.pairs} " + " ".join(
            f"{n}_ms={x[0] / max(x[1], 1) / 1e6:.1f}" for n, x in acc.items()), flush=True)
    for n, x in acc.items():
        res[n] = ms_stats(*x)
    res["ratio_mean"] = round(res["cand"]["mean_ms"] / res["a8"]["mean_ms"], 3)
    res["p99_under_1s"] = bool(res["cand"]["p99_ms_le"] <= 1000)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "timing.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def load(out):
    by, ns, dec, hist, wall, cpu_s = {}, 0, 0, None, 0.0, 0.0
    f = out / "pairs.jsonl"
    for ln in f.read_text().splitlines() if f.exists() else []:
        try:
            r = json.loads(ln)
        except ValueError:  # a line cut off by a kill: that pair is played again
            continue
        if r["pair"] in by:
            continue
        by[r["pair"]] = r["score"]
        ns, dec, wall = ns + r["po_ns"], dec + r["po_dec"], max(wall, r["wall_total_s"])
        cpu_s = max(cpu_s, r["cpu_total_s"])
        h = np.array(r["po_ms_hist"], dtype=float)
        hist = h if hist is None else hist + h
    return by, ns, dec, hist, wall, cpu_s


def score(x):
    x = np.array(x)
    m = float(x.mean())
    se = float(x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else float("nan")
    return {"pairs": len(x), "score": round(m, 4), "ci95": round(Z95 * se, 4), "low95": round(m - Z95 * se, 4),
            "high95": round(m + Z95 * se, 4), "low99": round(m - Z99 * se, 4), "high99": round(m + Z99 * se, 4),
            "sweep_split_loss": [int((x == 1).sum()), int(((x > 0) & (x < 1)).sum()), int((x == 0).sum())]}


def verdict(a, final):
    by, ns, dec, hist, wall, cpu_s = load(a.out)
    if not by:
        return None
    s = score([by[k] for k in sorted(by)])
    s.update(planned=a.pairs, wall_h=round(wall / 3600, 3), cpu_h=round(cpu_s / 3600, 3),
             cores_used=round(cpu_s / max(wall, 1e-9), 2), both_seats_loaded_ms=ms_stats(ns, dec, hist))
    look = [by[k] for k in range(a.look) if k in by]
    if a.look and len(look) == a.look:
        L = score(look)
        L["stop"] = "keep" if L["low99"] > 0.5 else "discard" if L["high99"] < 0.5 else None
        s["look"] = L
    stopped = s.get("look", {}).get("stop")
    s["complete"] = bool(stopped or len(by) >= a.pairs)
    s["verdict"] = (stopped or ("keep" if s["low95"] > 0.5 else "discard" if s["high95"] < 0.5 else "inconclusive")) \
        if s["complete"] else "unfinished"
    if final:
        (a.out / "result.json").write_text(json.dumps(s, indent=1))
        print(json.dumps(s), flush=True)
    return s


def match(a, cand):
    ds = held_out("sealed")
    deals = paired_deals(a.pairs, len(ds), a.seed)
    ex = base_config(a.rows, a.go_threads)
    ex.update(cand)
    a.out.mkdir(parents=True, exist_ok=True)
    cfg = json.dumps({"config": ex, "lib": os.environ.get("ORGANIC_LIB"), "seed": a.seed, "pairs": a.pairs,
                      "look": a.look, "decks": "sealed", "n_decks": len(ds)}, indent=1, sort_keys=True)
    f = a.out / "config.json"
    if f.exists() and f.read_text() != cfg:
        raise SystemExit(f"{f} differs from this run's settings: not mixing two matches in one folder")
    f.write_text(cfg)
    # Every pair plays in an engine of its own, one game at a time, a.workers pairs at once. An engine with several games
    # returns only when all its running games have ended, so sharing one left most cores waiting for the longest game.
    # deal_rng seeds each game from its deal, so the grouping does not change the games.
    s = verdict(a, False)
    if s and s["complete"]:  # an earlier part finished the match or stopped at the look
        verdict(a, True)
        return
    done, _, _, _, wall0, cpu0 = load(a.out)
    t0, c0 = time.time(), cpu()
    todo = iter([k for k in range(a.pairs) if k not in done])

    def one(k):
        t = time.time()
        pair, st = play(ds, deals[2 * k:2 * k + 2], ex, 1)
        return {"pair": k, "score": float(pair[0]), "po_dec": st["PoDecisions"], "po_ns": st["PoNanos"],
                "po_ms_hist": [int(x) for x in st["PoMsHist"]], "pair_s": round(time.time() - t, 1),
                "ext": {x: int(v) for x, v in st.items() if x.startswith("Ext247") and np.isscalar(v)}}

    out_of_time = False
    with ThreadPoolExecutor(a.workers) as pool, (a.out / "pairs.jsonl").open("a") as f:
        if f.tell():
            f.write("\n")  # after a line cut off by a kill
        live = {pool.submit(one, k) for k in islice(todo, a.workers)}
        n = len(done)
        while live:
            ended, live = wait(live, return_when=FIRST_COMPLETED)
            for x in ended:
                r = x.result()
                r.update(wall_total_s=round(wall0 + time.time() - t0, 1), cpu_total_s=round(cpu0 + cpu() - c0, 1))
                f.write(json.dumps(r) + "\n")
                f.flush()
                n += 1
                if n % 10 == 0 or n == a.pairs:
                    s = verdict(a, False)
                    print(f"PROGRESS pairs={s['pairs']}/{a.pairs} score={s['score']:.4f} ci95={s['ci95']:.4f} "
                          f"ssl={'/'.join(map(str, s['sweep_split_loss']))} wall_h={s['wall_h']:.2f} "
                          f"cores={(cpu() - c0) / max(time.time() - t0, 1e-9):.2f}", flush=True)
                    if s.get("look", {}).get("stop"):
                        todo = iter(())
            if not out_of_time and time.time() - t0 > a.hours * 3600:
                out_of_time, todo = True, iter(())
                print(json.dumps({"stop": "hours"}), flush=True)
            live |= {pool.submit(one, k) for k in islice(todo, len(ended))}
    s = verdict(a, True)
    if not s or not s["complete"]:
        raise SystemExit("match unfinished: reset the job to go on from the pairs on disk")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["timing", "match", "read"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--cand", default="{}", help="JSON Config keys of the candidate, [model 0, model 1] lists")
    ap.add_argument("--pairs", type=int, default=1000)
    ap.add_argument("--look", type=int, default=500)
    ap.add_argument("--seed", type=int, default=24710)
    ap.add_argument("--workers", type=int, default=8, help="pairs played at once, one core each")
    ap.add_argument("--rows", type=int, default=128)
    ap.add_argument("--go-threads", type=int, default=1)
    ap.add_argument("--hours", type=float, default=7.5)
    a = ap.parse_args()
    cand = json.loads(a.cand)
    if a.mode == "read":
        verdict(a, True)
        return
    if not cand.get("look_ext"):
        raise SystemExit("--cand must switch look_ext on for model 0")
    check_lib([*cand, "playout_look_tau", "open_rule", "playout_batch", "look_cache_mb", "PoMsHist"])
    (timing if a.mode == "timing" else match)(a, cand)


if __name__ == "__main__":
    main()
