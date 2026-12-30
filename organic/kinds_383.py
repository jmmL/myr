"""Experiment 383: kinds of position in which results differ from c1's estimate again and again.  kinds_383.py DIR
After one shift and one stretch per turn band (fitted on half A of each group), the mean of won minus expected, in points, for each kind:
found on half A of the people's games, confirmed on half B, then looked up in c1's own games."""
import collections, json, sys
import numpy as np, pandas as pd
from scipy.stats import norm
from sklearn.linear_model import LogisticRegression as LR
from read_383 import load

D = sys.argv[1]; d, _, _ = load(D, names=True); d = d[d.grp != "ids"].reset_index(drop=True)
X = lambda q, z="z": np.hstack([np.eye(5)[q.band], np.eye(5)[q.band] * q[z].to_numpy()[:, None]])
d["r"] = 0.; d["rt"] = np.nan   # rt: c1's own games, judged from the true position
for _, x in d.groupby(["set", "grp"]):
    A = x[x.B == 0]; d.loc[x.index, "r"] = 100 * (x.y - LR(C=1e4, fit_intercept=False, max_iter=500).fit(X(A), A.y).predict_proba(X(x))[:, 1])
    if x.grp.iloc[0] == "self": d.loc[x.index, "rt"] = 100 * (x.y - LR(C=1e4, fit_intercept=False, max_iter=500).fit(X(A, "zt"), A.y).predict_proba(X(x, "zt"))[:, 1])

mv = {}
import duckdb
for n, f, m, t, c in duckdb.sql(f"select name,front_name,any_value(mana_value),any_value(type_line),any_value(colors) from '{D}/hf/cards.parquet' group by all").fetchall(): mv[(f or n).split(' // ')[0]] = (m or 0, t or "", c or "")
is_c = lambda x: "Creature" in mv.get(x, (0, "", ""))[1]; is_l = lambda x: "Land" in mv.get(x, (0, "", ""))[1]
trick = lambda x: "Instant" in mv.get(x, (0, "", ""))[1] or "Sorcery" in mv.get(x, (0, "", ""))[1]
K = collections.defaultdict(list)   # kind -> rows
def cols(names):
    return {c for x in names for c, l in zip("WUBRG", ("Plains", "Island", "Swamp", "Mountain", "Forest")) if x == l}
def b(x, cuts): return sum(x >= c for c in cuts)
lab = lambda n, cuts, i: f"{n} " + (f"under {cuts[0]}" if i == 0 else f"{cuts[-1]}+" if i == len(cuts) else f"{cuts[i-1]} to {cuts[i]-1}")
for i, q in enumerate(d.itertuples(index=False)):
    def bk(n, v, cuts): K["shape", lab(n, cuts, b(v, cuts))].append(i)
    K["shape", "on the play" if q.play else "on the draw"].append(i)
    bk("my life", q.my_life, (6, 11, 16, 21)); bk("their life", q.op_life, (6, 11, 16, 21)); bk("life ahead", q.my_life - q.op_life, (-9, -3, 4, 10))
    bk("my creatures", q.my_creat, (1, 2, 4, 6)); bk("their creatures", q.op_creat, (1, 2, 4, 6)); bk("creatures ahead", q.my_creat - q.op_creat, (-2, 0, 1, 3))
    bk("power ahead", q.my_power - q.op_power, (-5, -1, 2, 6)); bk("all creatures on board", q.my_creat + q.op_creat, (3, 6, 9, 12))
    bk("my hand", q.my_hand, (1, 3, 5, 7)); bk("their hand", q.op_hand, (1, 3, 5, 7)); bk("cards in hand ahead", q.my_hand - q.op_hand, (-2, 0, 2, 4))
    bk("my lands", q.my_lands, (3, 4, 6, 8)); bk("lands ahead", q.my_lands - q.op_lands, (-1, 1, 2)); bk("my other permanents", q.my_other, (1, 2, 4)); bk("their other permanents", q.op_other, (1, 2, 4))
    bk("my graveyard", q.my_grave, (3, 7)); bk("their graveyard", q.op_grave, (3, 7))
    hl = sum(is_l(x) for x in q.hand); hs = sum(trick(x) for x in q.hand); bk("lands in my hand", hl, (1, 2, 3)); bk("creatures in my hand", sum(is_c(x) for x in q.hand), (1, 2, 3)); bk("instants and sorceries in my hand", hs, (1, 2, 3))
    if q.turn >= 4 and q.my_lands < min(q.turn, 5) - 1: K["shape", "short of lands (turn 4 on)"].append(i)
    if q.turn >= 4 and q.op_lands < min(q.turn, 5) - 1: K["shape", "they are short of lands (turn 4 on)"].append(i)
    if q.turn >= 5 and hl >= 3: K["shape", "3+ lands stuck in hand (turn 5 on)"].append(i)
    for c in cols(q.mine): K["colour", "my " + c].append(i)
    for c in cols(q.theirs): K["colour", "their " + c].append(i)
    for w, l in (("my board", q.mine), ("their board", q.theirs), ("my hand", q.hand)):
        for x in set(l):
            if x not in ("Plains", "Island", "Swamp", "Mountain", "Forest"): K["card " + w, x.split("|")[0]].append(i)
grp, B, st, r = d.grp.to_numpy(), d.B.to_numpy(), d.set.to_numpy(), d.r.to_numpy(); gix = d.gid.astype("category").cat.codes.to_numpy()
rt = d.rt.to_numpy()
def eff(ix, r=r):
    if len(ix) < 30: return np.nan, np.nan, 0
    v = r[ix]; m = v.mean(); g = gix[ix]; o = np.argsort(g); s = np.add.reduceat((v - m)[o], np.unique(g[o], return_index=True)[1]); return m, np.sqrt((s ** 2).sum()) / len(v), len(s)
out = []
for (fam, k), ix in K.items():
    ix = np.asarray(ix)
    for S in ("fdn", "mh3"):
        j = ix[st[ix] == S]; hum = j[grp[j] != "self"]; a = eff(hum[B[hum] == 0])
        if a[2] < 150: continue
        out.append(dict(set=S, fam=fam, kind=k, nA=len(hum), games=a[2], A=a[0], seA=a[1], **{n + x: v for n, w in (("B", hum[B[hum] == 1]), ("eq", j[grp[j] == "equal"]), ("st", j[grp[j] == "strong"]), ("self", j[grp[j] == "self"])) for x, v in zip(("", "_se"), eff(w)[:2])}))
        out[-1].update(zip(("true", "true_se"), eff(j[grp[j] == "self"], rt)[:2]))
o = pd.DataFrame(out); o["p"] = 2 * norm.sf(abs(o.A / o.seA)); o = o.sort_values("p").reset_index(drop=True)
o["found"] = False; m = o.p <= .05 * (np.arange(len(o)) + 1) / len(o)
if m.any(): o.loc[:np.max(np.nonzero(m)[0]), "found"] = True
o["found"] &= abs(o.A) >= 2
o["held"] = o.found & (np.sign(o.A) == np.sign(o.B)) & (abs(o.B) > 1.96 * o.B_se)
o["own"] = o.held & (np.sign(o.A) == np.sign(o.true)) & (abs(o.true) > 1.96 * o.true_se)   # on the true position: a row lacks counters and attachments
o.to_csv(f"{D}/kinds.csv", index=False)
print(len(o), "kinds tried;", o.found.sum(), "found on A;", o.held.sum(), "held on B;", o.own.sum(), "also in c1's own games, true positions")
hum = o[o.found]; print("B against A over found kinds: slope", round(np.polyfit(hum.A, hum.B, 1)[0], 2) if len(hum) > 2 else None)
h = o[o.held & o.self.notna()]
for c in ("self", "true"): print("own games against people, over held kinds,", "read from a row:" if c == "self" else "true positions:", "correlation", round(np.corrcoef((h.A + h.B) / 2, h[c])[0, 1], 2) if len(h) > 2 else None, "same sign", round((np.sign(h.B) == np.sign(h[c])).mean(), 2), "mean size", round(abs(h[c]).mean(), 1), "v", round(abs(h.B).mean(), 1))
for fam in ("shape", "colour", "card my board", "card their board", "card my hand"):
    x = o[o.held & (o.fam == fam)].copy(); print(f"\n{fam}: {len(x)} held of {(o.fam == fam).sum()} tried")
    print(x.assign(ab=abs(x.B)).sort_values("ab", ascending=False).head(26)[["set", "kind", "games", "A", "B", "B_se", "eq", "st", "self", "true", "true_se", "own"]].round(1).to_string(index=False))
