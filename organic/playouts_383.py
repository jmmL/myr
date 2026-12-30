"""Experiment 383: c1's instant estimate beside its play-outs on experiment 382's turns (same positions).  playouts_383.py DIR 382-FULL-DIR"""
import glob, json, sys, numpy as np
from sklearn.metrics import roc_auc_score
from read_383 import boots, ll
D, F = sys.argv[1:3]; R = []
for s in ("fdn", "mh3"):
    est = {(r["id"], r["k"]): r for l in open(f"{D}/h_{s}_ids_0.jsonl") for r in [json.loads(l)]}
    for f in glob.glob(f"{F}/{s}_*.jsonl"):
        for l in open(f):
            r = json.loads(l)
            if r["k"] < 0 or not r["bot"]: continue
            e = est.get((r["id"], r["k"]))
            if e: R.append((s, r["id"], r["turn"], float(r["won"]), e["v"], np.mean(r["bot"]), len(r["bot"]), e["f"][0] == r["life"][0] and e["f"][8] == r["life"][1]))
            else: R.append((s, r["id"], 0, np.nan, 0, 0, 0, True))
n = len(R); R = [r for r in R if r[2]]; print(n, "turns,", len(R), "with an estimate; same life totals", np.mean([r[7] for r in R]))
g = np.array([r[1] for r in R]); t, y, v, p, k = (np.array([r[i] for r in R], float) for i in (2, 3, 4, 5, 6)); S = np.array([r[0] for r in R])
for name, q in [("all", t > 0), ("fdn", S == "fdn"), ("mh3", S == "mh3"), ("24 deals", k == 24)] + [(f"turn {a}-{b}", (t >= a) & (t <= b)) for a, b in ((1, 2), (3, 4), (5, 6), (7, 8), (9, 99))]:
    a = ((v > .5) == (y == 1))[q].astype(float); b = np.where(p == .5, .5, (p > .5) == (y == 1))[q].astype(float); r = boots(g[q], [a, b, a - b], 1000); sm = (p * k + 1) / (k + 2)
    print(f"{name}: n {q.sum()} games {len(set(g[q]))} instant right {a.mean():.3f} ({r[0][0]:.3f}-{r[0][1]:.3f}) play-outs {b.mean():.3f} ({r[1][0]:.3f}-{r[1][1]:.3f}) difference {(a - b).mean():+.3f} ({r[2][0]:+.3f} to {r[2][1]:+.3f}) commoner {max(y[q].mean(), 1 - y[q].mean()):.3f} | AUC {roc_auc_score(y[q], v[q]):.3f} v {roc_auc_score(y[q], p[q]):.3f} | loss {ll(y[q], v[q]).mean():.3f} v {ll(y[q], sm[q]).mean():.3f} | said {v[q].mean():.3f} played {p[q].mean():.3f} won {y[q].mean():.3f}")
