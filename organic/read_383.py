"""Experiment 383: load what TestEst383 wrote and score c1's win estimate.  read_383.py DIR   (h_SET_GROUP_n, s_SET_n, g_SET_GROUP.jsonl)
One row a position. p: c1's estimate from what a 17Lands row shows; for c1's own games also pt, from the true position."""
import glob, hashlib, json, sys
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier as GB
from sklearn.linear_model import LogisticRegression as LR
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline

FN = [a + b for a in ("my_", "op_") for b in ("life", "hand", "lands", "creat", "power", "tough", "other", "grave")]
Z = np.zeros(128, np.float32)
BANDS = [(1, 2), (3, 4), (5, 6), (7, 8), (9, 99)]


def load(D, names=False):
    """the positions; c1's inner state at them, read from the row; the same from the true position (c1's own games, else zero)"""
    R, P, PT = [], [], []
    G = {}
    for f in glob.glob(f"{D}/g_*_*.jsonl"):
        for l in open(f):
            g = json.loads(l); s, gr = f.split("/")[-1][2:-6].split("_"); G[s, gr, g["id"]] = g
    for f in sorted(glob.glob(f"{D}/[hs]_*.jsonl")):
        b = f.split("/")[-1][:-6].split("_"); s = b[1]; gr = b[2] if b[0] == "h" else "self"
        x = np.fromfile(f[:-6] + ".bin", "<f4").reshape(-1, 129); xt = np.fromfile(f[:-6] + ".true.bin", "<f4").reshape(-1, 129) if gr == "self" else None
        for i, l in enumerate(open(f)):
            r = json.loads(l)
            if gr == "self":
                if r.get("vr", -1) < 0 or r["won"] == .5: continue
                y, p, pt, left = r["won"], r["vr"], r["v"], (r["end"] - r["turn"]) // 2; play = r["turn"] % 2; gid = f"{f[-7]}self{r['id']}"
                q = dict(hand=r.get("hand"), bd=[z.split(";") if z else [] for z in r["bd"]]); col = ocol = ""; wr = 0
            else:
                g = G[s, gr, r["id"]]; q = next(z for z in g["pos"] if z["k"] == r["k"])
                y, p, pt = float(g["won"]), r["v"], np.nan; play = int(g["play"]); gid = r["id"]
                left = sum(1 for z in g["pos"] if z["k"] > r["k"]); col, ocol, wr = g["col"], g["ocol"], g["wr"]
            R.append((s, gr, gid, r["id"].split("-")[0], r["seat"], (r["turn"] + 1) // 2, play, y, p, pt, left, col, ocol, wr, *r["f"]) + ((q["hand"] or [], q["bd"][0], q["bd"][1]) if names else ()))
            P.append(x[i, :128]); PT.append(xt[i, :128] if gr == "self" else Z)
    d = pd.DataFrame(R, columns=["set", "grp", "gid", "draft", "seat", "turn", "play", "y", "p", "pt", "left", "col", "ocol", "wr"] + FN + (["hand", "mine", "theirs"] if names else []))
    d["B"] = [int(hashlib.md5(x.encode()).hexdigest(), 16) % 2 for x in d.draft]
    d["band"] = np.select([(d.turn >= a) & (d.turn <= b) for a, b in BANDS], range(5))
    lo = lambda p: np.log(np.clip(p, .005, .995) / (1 - np.clip(p, .005, .995)))
    d["z"], d["zt"] = lo(d.p), lo(d.pt.fillna(.5))
    return d, np.asarray(P, np.float32), np.asarray(PT, np.float32)


def boots(gid, vals, reps=1000, seed=1):
    """95% range of a ratio-of-sums statistic, resampling games: vals = list of per-row arrays; the statistic is the mean of each."""
    u, ix = np.unique(gid, return_inverse=True); n = np.bincount(ix)
    S = np.stack([np.bincount(ix, v) for v in vals]); r = np.random.default_rng(seed); out = []
    for _ in range(reps):
        w = np.bincount(r.integers(0, len(u), len(u)), minlength=len(u)); out.append(S @ w / (n @ w))
    return np.percentile(out, [2.5, 97.5], axis=0).T


def auc_range(g, y, p, reps=200):
    u, ix = np.unique(g, return_inverse=True); r = np.random.default_rng(2); o = np.argsort(ix, kind="stable"); st = np.searchsorted(ix[o], np.arange(len(u) + 1)); a = []
    for _ in range(reps):
        k = r.integers(0, len(u), len(u)); i = np.concatenate([o[st[j]:st[j + 1]] for j in k]); a.append(roc_auc_score(y[i], p[i]))
    return np.percentile(a, [2.5, 97.5])


ll = lambda y, p: -(y * np.log(np.clip(p, 1e-3, 1)) + (1 - y) * np.log(np.clip(1 - p, 1e-3, 1)))


def yard(d):
    return d[["turn", "play"] + FN].to_numpy(float)


if __name__ == "__main__":
    d, _, _ = load(sys.argv[1])
    print(d.groupby(["set", "grp"]).agg(rows=("y", "size"), games=("gid", "nunique"), won=("y", "mean"), said=("p", "mean")).round(3))
    for (s, gr), x in d.groupby(["set", "grp"]):
        if gr == "ids": continue
        A, B = x[x.B == 0], x[x.B == 1].copy()
        few = ["my_life", "op_life", "my_hand", "op_hand", "my_creat", "op_creat", "my_power", "op_power", "my_lands", "op_lands", "play", "turn"]
        B["simple"] = make_pipeline(StandardScaler(), LR(max_iter=500)).fit(A[few], A.y).predict_proba(B[few])[:, 1]
        B["trees"] = GB(max_iter=200, learning_rate=.05, min_samples_leaf=100, l2_regularization=1).fit(yard(A), A.y).predict_proba(yard(B))[:, 1]
        # one shift and one stretch a turn band, fitted on A
        X = lambda q: np.hstack([np.eye(5)[q.band], np.eye(5)[q.band] * q.z.to_numpy()[:, None]])
        B["shifted"] = LR(C=1e4, fit_intercept=False, max_iter=500).fit(X(A), A.y).predict_proba(X(B))[:, 1]
        print(f"\n{s} {gr}: half B, {B.gid.nunique()} games")
        for i in list(range(5)) + [-1]:
            q = B if i < 0 else B[B.band == i]; y = q.y.to_numpy(); com = max(y.mean(), 1 - y.mean())
            right = ((q.p > .5) == (y == 1)).to_numpy(float); lo, hi = boots(q.gid, [right])[0]; a, b = auc_range(q.gid.to_numpy(), y, q.p.to_numpy())
            row = f"  {'all' if i < 0 else BANDS[i]}: n {len(q)} right {right.mean():.3f} ({lo:.3f}-{hi:.3f}) commoner {com:.3f} simple {((q.simple > .5) == (y == 1)).mean():.3f} trees {((q.trees > .5) == (y == 1)).mean():.3f}"
            row += f" | AUC c1 {roc_auc_score(y, q.p):.3f} ({a:.3f}-{b:.3f}) simple {roc_auc_score(y, q.simple):.3f} trees {roc_auc_score(y, q.trees):.3f}" + (f" true {roc_auc_score(y, q.pt):.3f}" if gr == "self" else "")
            row += f" | loss c1 {ll(y, q.p).mean():.4f} shifted {ll(y, q.shifted).mean():.4f} simple {ll(y, q.simple).mean():.4f} trees {ll(y, q.trees).mean():.4f} | said {q.p.mean():.3f} won {y.mean():.3f}"
            print(row)
        e = [0, .1, .2, .3, .4, .5, .6, .7, .8, .9, 1.001]; k = np.digitize(x.p, e) - 1
        print("  said->won:", " ".join(f"{x.p[k == j].mean():.2f}->{x.y[k == j].mean():.2f}(n{(k == j).sum()})" for j in range(10) if (k == j).sum()))
