"""Exp 191 analysis of the prefix / depth log (gorge-organic organic/prefixdepth.go; one line per searched decision).

Part A (191 section 8, the sole primary comparison): cap 64 vs the actual adaptive 144-cap search.
  saving     1 - candidate-world evaluations at cap 64 / actual, over all searched decisions
  loss       mean over all searched decisions of Q(t) - Q(c), fresh worlds (c != t decisions; c = t contributes 0)
  retention  sum w (Q(c) - Q(b)) / sum w (Q(t) - Q(b)), w = 1 on c != t, 5 on the 20% sample of c = t != b
  screen     saving >= 25%, loss < 0.10 points per searched decision, < 0.5 points on favourite odds >= 0.99,
             retention >= 95% (Neon's line and section 7's); held if the denominator's interval includes zero.
  95% intervals: whole games resampled with both quantities together (2,000 resamples).
  Other caps (8 / 16 / 32): savings and disagreement rates, descriptive only.
Part B: on the hashed share of overrules, each shortened horizon's agreement with t and recovery
  sum (Q(pick) - Q(b)) / sum (Q(t) - Q(b)), fresh worlds; d1/d2 >= 65% -> tactics; d4 < 35% -> planning (section 2a).

  python organic/analyze_191.py organic/runs/191-search-prefix-depth/run/prefix.jsonl [--out summary.json]
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict

import numpy as np

CAPS = (8, 16, 32, 64)
DEPTHS = ("d1", "d2", "d4", "d8", "t1")


def load(path):
    return [json.loads(l) for l in open(path) if l.startswith("{")]


def fresh(r, c):
    return r.get("fresh", {}).get(str(c))


def boot(games, vals, B=2000, seed=21910):
    """vals: dict name -> per-decision arrays; returns per-resample sums per name over resampled games."""
    u, inv = np.unique(games, return_inverse=True)
    rng = np.random.default_rng(seed)
    W = np.stack([np.bincount(rng.integers(0, len(u), len(u)), minlength=len(u)) for _ in range(B)])
    return {k: W @ np.bincount(inv, weights=v, minlength=len(u)) for k, v in vals.items()}


def ci(x):
    x = x[np.isfinite(x)]
    if not len(x):
        return [None, None]
    lo, hi = np.percentile(x, [2.5, 97.5])
    return [round(float(lo), 6), round(float(hi), 6)]


def part_a(recs):
    N = len(recs)
    games = np.array([r["game"] for r in recs])
    C = np.array([r["ncand"] for r in recs], float)
    worlds = np.array([r["worlds"] or r["cost"][-1] for r in recs], float)
    actual = (C * worlds)
    out = {"decisions": N, "games": int(len(np.unique(games))), "caps": {}}
    for i, x in enumerate(CAPS):
        cost = np.array([r["cost"][i] for r in recs], float) * C
        out["caps"][x] = {"saving": round(1 - cost.sum() / actual.sum(), 4),
                          "differs_from_t": round(float(np.mean([r["pick"][i] != r["best"] for r in recs])), 5)}
    loss = np.zeros(N)
    num = np.zeros(N)
    den = np.zeros(N)
    hv = np.array([r.get("pfav", 0) >= 0.99 for r in recs])
    missing = 0
    for j, r in enumerate(recs):
        b, c, t, w = r["top"], r["pick"][3], r["best"], r["sel"]
        if not w:
            continue
        qb, qc, qt = fresh(r, b), fresh(r, c), fresh(r, t)
        if None in (qb, qc, qt):
            missing += 1
            continue
        if c != t:
            loss[j] = qt - qc
        num[j] = w * (qc - qb)
        den[j] = w * (qt - qb)
    bs = boot(games, {"loss": loss, "num": num, "den": den, "n": np.ones(N), "hv_loss": loss * hv, "hv_n": hv.astype(float)})
    ret = num.sum() / den.sum() if den.sum() else float("nan")
    a = {"loss_points": round(100 * loss.mean(), 4), "loss_points_ci": [round(100 * v, 4) if v is not None else None for v in ci(bs["loss"] / bs["n"])],
         "loss_points_pfav99": round(100 * loss[hv].sum() / max(hv.sum(), 1), 4),
         "loss_points_pfav99_ci": [round(100 * v, 4) if v is not None else None for v in ci(bs["hv_loss"] / np.maximum(bs["hv_n"], 1))],
         "retention": round(float(ret), 4), "retention_ci": ci(bs["num"] / np.where(bs["den"] != 0, bs["den"], np.nan)),
         "teacher_gain_points_per_decision": round(100 * den.sum() / N, 4),
         "teacher_gain_ci": [round(100 * v, 4) if v is not None else None for v in ci(bs["den"] / bs["n"])],
         "scored": int(sum(1 for r in recs if r["sel"])), "c_ne_t": int(sum(1 for r in recs if r["pick"][3] != r["best"])),
         "sampled_c_eq_t": int(sum(1 for r in recs if r["sel"] == 5)), "missing_scores": missing}
    den_ci = a["teacher_gain_ci"]
    unresolved = den_ci[0] is None or den_ci[0] <= 0
    s = out["caps"][64]["saving"]
    a["screen"] = {"saving_ge_25pct": s >= 0.25, "loss_lt_0.10": a["loss_points"] < 0.10,
                   "loss_pfav99_lt_0.5": a["loss_points_pfav99"] < 0.5, "retention_ge_95pct": a["retention"] >= 0.95,
                   "denominator_unresolved": unresolved}
    a["verdict"] = ("hold: denominator unresolved" if unresolved else
                    "pass: earns a 3,500-pair match only (seed 21911), needs approval" if all(
                        v for k, v in a["screen"].items() if k != "denominator_unresolved")
                    else "keep 144")
    out["cap64"] = a
    out["prefix_err_max"] = max(r.get("prefix_err", 0) for r in recs)
    out["prefix_same_all"] = all(r.get("prefix_same", True) for r in recs)
    return out


def part_b(recs):
    rb = [r for r in recs if r.get("depth_pick")]
    if not rb:
        return {"decisions": 0}
    games = np.array([r["game"] for r in rb])
    den = np.array([(fresh(r, r["best"]) or 0) - (fresh(r, r["top"]) or 0) for r in rb])
    vals = {"den": den}
    out = {"decisions": len(rb), "variants": {}}
    for v in DEPTHS:
        num = np.array([(fresh(r, r["depth_pick"][v]) if fresh(r, r["depth_pick"][v]) is not None else fresh(r, r["top"]))
                        - fresh(r, r["top"]) if r["depth_pick"][v] >= 0 else 0.0 for r in rb])
        agree = np.array([r["depth_pick"][v] == r["best"] for r in rb], float)
        vals[v], vals[v + "_agree"] = num, agree
    bs = boot(games, {**vals, "n": np.ones(len(rb))})
    for v in DEPTHS:
        out["variants"][v] = {"agree": round(float(vals[v + "_agree"].mean()), 4), "agree_ci": ci(bs[v + "_agree"] / bs["n"]),
                              "recovery": round(float(vals[v].sum() / den.sum()), 4) if den.sum() else None,
                              "recovery_ci": ci(bs[v] / np.where(bs["den"] != 0, bs["den"], np.nan)),
                              "mean_worlds": round(float(np.mean([r["depth_worlds"][v] for r in rb])), 1)}
    rec = {v: out["variants"][v]["recovery"] for v in DEPTHS}
    out["reading"] = ("tactics: depth <= 2 recovers >= 65%" if max(rec["d1"] or 0, rec["d2"] or 0) >= 0.65 else
                      "planning: depth <= 4 recovers < 35%" if (rec["d4"] or 0) < 0.35 else "between the two rules")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("log")
    ap.add_argument("--out", default="")
    o = ap.parse_args()
    recs = load(o.log)
    res = {"part_a": part_a(recs), "part_b": part_b(recs)}
    s = json.dumps(res, indent=1, default=lambda x: x.item() if hasattr(x, "item") else str(x))
    if o.out:
        open(o.out, "w").write(s + "\n")
    print(s)


if __name__ == "__main__":
    main()
