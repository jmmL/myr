"""Experiment 393: is c1's win forecast further off in games it starts with six cards than with seven?

c1's network plays itself without search, its own opening rules on both seats, on the held-out decks of both sets. Nothing
is trained. Report and mark: experiments/2026-12-30_393_six-card-hands.md (fixed before any game).

  six_card_393.py play   --set fdn --shard 0 --shards 4 --games 30000 --out DIR
  six_card_393.py report --out DIR

A deal with a learner seat records only that seat's rows, so the measured games have none (-1). --log-check plays with one
(i % 2) to have the engine's opening log, which covers that seat only, to check the cards-kept rule.

A seat's forecast is (value + 1) / 2 at its first decision outside the opening (summary float 15 = 0); its result is 1, 0,
or 0.5 for a game that did not end naturally. Cards kept: the rule redraws in the engine without a row; the network's own
later keep-or-redraw of a redrawn hand is a row, so a seat with such a row has 6 cards, and 5 if it redrew again there
(a seat with none has 7). A --log-check run compares that rule with the engine's opening log.
Seeds: deals 393001 + set (+100 for --repeat), resampling 393002.
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, END_NATURAL, OPP_SELF, build_info  # noqa: E402
import match_sets as M  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SETS = ("fdn", "mh3")
DK_MULLIGAN, AK_MULLIGAN = 8, 11      # dirac/types.go
NET = "organic/bots/345/avg5-27dec.orgw"   # c1's weights with the rows of the current card list (bots/c1w.json)
BOTTOM = "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"
BASE_REDRAW = {"fdn": 0.19, "mh3": 0.22}


def play(a):
    decks = M.eval_decks(a.set, "open")
    g = np.random.default_rng(393001 + SETS.index(a.set) + 100 * a.repeat)
    pairs = g.integers(len(decks), size=(a.games, 2))
    seeds = g.integers(1, 2**62, size=a.games)
    lo, hi = a.games * a.shard // a.shards, a.games * (a.shard + 1) // a.shards
    # only this shard's decks are loaded
    used = sorted(set(pairs[lo:hi].ravel().tolist()))
    at = {d: i for i, d in enumerate(used)}
    deals = [(at[int(pairs[i, 0])], at[int(pairs[i, 1])], int(seeds[i]), i % 2 if a.log_check else -1) for i in range(lo, hi)]
    rules = json.loads((ROOT / "organic/bots/c1w.json").read_text())["rules"][a.set]
    extra = {"search": True, "record": True, "deal_rng": True, "open_log": True, "go_net": [str(ROOT / NET)] * 2,
             "open_rule": [str(ROOT / rules["open_rule"])] * 2, "bottom_rule": [str(ROOT / BOTTOM)] * 2,
             "go_threads": 1, "split_seats": False, "all_options": True, "opp_all_options": True, "keep_hand": [True, True]}
    files = [decks[i] for i in used]
    env = Env(files, batch=a.slots, opp=OPP_SELF, deals=deals, extra=extra)
    env.bind_search()
    env.bind_record()
    env.bind_record_act()
    n = len(deals)
    f1 = np.full((n, 2), np.nan)      # forecast at the first decision outside the opening
    f4 = np.full((n, 2), np.nan)      # ... at the first decision of the seat's own fourth turn
    pre = np.zeros((n, 2), np.int8)   # keep-or-redraw rows
    again = np.zeros((n, 2), np.int8)
    onplay = np.full((n, 2), -1, np.int8)
    result = np.full((n, 2), np.nan)
    code = np.full(n, -1, np.int16)
    logged = np.full((n, 2), -1, np.int8)
    done, t0 = 0, time.time()
    obs = env.search_reset()
    while True:
        rec = np.nonzero(env.rbuf["record"] > 0)[0]
        for i in rec.tolist():
            d, s = int(obs["deal"][i]), int(obs["seat"][i])
            glo = obs["glo_f"][i]
            if glo[15] > 0:
                if int(obs["glo_i"][i, 0]) == DK_MULLIGAN:
                    pre[d, s] += 1
                    if int(obs["opt_i"][i, int(env.rbuf["act"][i]), 0]) == AK_MULLIGAN:
                        again[d, s] += 1
                continue
            v = (float(env.rbuf["val"][i]) + 1) / 2
            if np.isnan(f1[d, s]):
                f1[d, s] = v
                # input layout 1 has no "I started" (summary float 3 is the seat's number): from the turn's parity
                onplay[d, s] = int((round(float(glo[0]) * 20) % 2 == 1) == (glo[1] > 0))
            if np.isnan(f4[d, s]) and glo[1] > 0 and round(float(glo[0]) * 20) == (7 if onplay[d, s] else 8):
                f4[d, s] = v
        ends = np.nonzero(obs["end_game"] >= 0)[0]
        for i in ends.tolist():
            d, w, c = int(obs["end_deal"][i]), int(obs["end_winner"][i]), int(obs["end_code"][i])
            code[d] = c
            result[d] = [1.0 if w == s else 0.0 for s in (0, 1)] if c == END_NATURAL else [0.5, 0.5]
            done += 1
        for r in env.open_log():
            logged[r["deal"], r["seat"]] = r["mulls"]
        if len(ends) and done % 1000 < len(ends):
            print(json.dumps({"set": a.set, "shard": a.shard, "games": done, "s": round(time.time() - t0)}), flush=True)
        if obs["active"].any():
            raise RuntimeError("a row reached Python although both seats are in Go")
        if len(ends) == 0 and len(rec) == 0 and done >= n:
            break
        obs = env.search_step()
    for r in env.open_log():
        logged[r["deal"], r["seat"]] = r["mulls"]
    stats = env.stats()
    env.close()
    np.savez_compressed(Path(a.out) / f"{a.set}_{a.shard}.npz", f1=f1, f4=f4, pre=pre, again=again, onplay=onplay,
                        result=result, code=code, logged=logged, deal=np.arange(lo, hi))
    meta = {"set": a.set, "shard": a.shard, "games": n, "wall_s": time.time() - t0, "stats": stats,
            "decks_held": len(decks), "net_sha256": M.sha(ROOT / NET), "build": build_info(files)}
    (Path(a.out) / f"{a.set}_{a.shard}.json").write_text(json.dumps(meta, default=str))


def load(out, name):
    parts = [np.load(f) for f in sorted(glob.glob(f"{out}/{name}_*.npz"))]
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0].files}


def cards_kept(d):
    """(n, 2): 7, 6 or 5."""
    return np.where(d["pre"] == 0, 7, np.where(d["again"] == 0, 6, 5))


def mean(err, sel, w):
    """Mean error of the sel seats under game weights w (B, n)."""
    x = np.where(sel & ~np.isnan(err), 1.0, 0.0)
    y = np.where(x > 0, err, 0.0)
    return (w @ y.sum(1)) / (w @ x.sum(1))


def gap(err, sel6, sel7, w):
    return mean(err, sel6, w) - mean(err, sel7, w)


def report(a):
    rng = np.random.default_rng(393002)
    B = a.boot
    out, boots = {"sets": {}}, {}
    for name in SETS:
        d = load(a.out, name)
        n = len(d["code"])
        kept = cards_kept(d)
        assert (d["code"] >= 0).all(), "a deal did not end"
        learner = d["logged"] >= 0
        log_kept = 7 - d["logged"]
        ones = np.ones((1, n))
        w = rng.multinomial(n, np.full(n, 1 / n), size=B).astype(float)
        err = d["f1"] - d["result"]
        err4 = d["f4"] - d["result"]
        planted = err + 0.03 * (kept == 6)
        rows = {"main": (err, kept == 6, kept == 7), "planted": (planted, kept == 6, kept == 7),
                "on_play": (err, (kept == 6) & (d["onplay"] == 1), (kept == 7) & (d["onplay"] == 1)),
                "on_draw": (err, (kept == 6) & (d["onplay"] == 0), (kept == 7) & (d["onplay"] == 0)),
                "five": (err, kept == 5, kept == 7), "turn4": (err4, kept == 6, kept == 7),
                "squared": (err**2, kept == 6, kept == 7)}
        res = {"games": n, "not_natural": int((d["code"] != END_NATURAL).sum()),
               "redraw_share": float((kept < 7).mean()), "seats": {str(k): int((kept == k).sum()) for k in (7, 6, 5)},
               "no_forecast": int(np.isnan(d["f1"]).sum()),
               "log_check": {"seats": int(learner.sum()), "differ": int((kept[learner] != log_kept[learner]).sum())}}
        for k in (7, 6, 5):
            sel = (kept == k) & ~np.isnan(d["f1"])
            res[f"kept{k}"] = {"forecast": 100 * float(d["f1"][sel].mean()), "result": 100 * float(d["result"][sel].mean()),
                               "squared": float((err[sel] ** 2).mean())} if sel.any() else None
        for key, (e, s6, s7) in rows.items():
            scale = 1 if key == "squared" else 100
            point = float(gap(e, s6, s7, ones)[0]) * scale
            bs = gap(e, s6, s7, w) * scale
            res[key] = {"value": point, "ci95": [float(np.quantile(bs, q)) for q in (0.025, 0.975)]}
            boots.setdefault(key, []).append((point, bs))
        for k in (7, 6):
            e = 100 * mean(err, kept == k, w)
            res[f"error{k}"] = {"value": 100 * float(mean(err, kept == k, ones)[0]),
                               "ci95": [float(np.quantile(e, q)) for q in (0.025, 0.975)]}
        res["checks"] = {"redraw_within_2": abs(res["redraw_share"] - BASE_REDRAW[name]) <= 0.02,
                         "seven_within_1": abs(res["error7"]["value"]) <= 1}
        out["sets"][name] = res
    out["average"] = {}
    for key, v in boots.items():
        bs = (v[0][1] + v[1][1]) / 2
        out["average"][key] = {"value": (v[0][0] + v[1][0]) / 2, "ci95": [float(np.quantile(bs, q)) for q in (0.025, 0.975)]}
    m = out["average"]["main"]
    lo, hi = m["ci95"]
    out["verdict"] = ("go" if abs(m["value"]) >= 2 and (lo > 0 or hi < 0) else "stop" if lo > -2 and hi < 2 else "unclear")
    print(json.dumps(out, indent=1))
    Path(a.out, "report.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["play", "report"])
    ap.add_argument("--set", choices=SETS)
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=4)
    ap.add_argument("--games", type=int, default=30000)
    ap.add_argument("--repeat", type=int, default=0)   # 1: the second batch after an unclear reading
    ap.add_argument("--slots", type=int, default=64)
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--log-check", action="store_true")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    {"play": play, "report": report}[a.cmd](a)
