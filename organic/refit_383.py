"""Experiment 383: what a win estimate taught on human results could gain at most, and what the inner state knows of game length.  refit_383.py DIR
Heads on c1's frozen 128-number inner state, fitted on half A, read on half B."""
import sys
import numpy as np, pandas as pd, torch
from read_383 import load, boots, yard, ll
from sklearn.ensemble import HistGradientBoostingRegressor as GBR
from sklearn.linear_model import RidgeCV
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
torch.set_num_threads(4)
D = sys.argv[1]; d, P, PT = load(D); keep = (d.grp != "ids").to_numpy(); own = (d.grp == "self").to_numpy()
t = d[own].copy(); t["grp"], t["p"], t["z"] = "true", t.pt, t.zt   # c1's own games once more, read from the true position
d, P = pd.concat([d[keep], t], ignore_index=True), np.vstack([P[keep], PT[own]])
mu, sd = P.mean(0), P.std(0) + 1e-6; X = torch.tensor((P - mu) / sd); z = torch.tensor(d.z.to_numpy(np.float32)); y = torch.tensor(d.y.to_numpy(np.float32))
A = (d.B == 0).to_numpy(); band = torch.tensor(np.eye(5, dtype=np.float32)[d.band]); draft = d.draft.astype("category").cat.codes.to_numpy()


class Head(torch.nn.Module):   # c1's estimate, shifted and stretched by turn band, plus (deep) a small net on the inner state
    def __init__(s, deep):
        super().__init__(); s.a = torch.nn.Parameter(torch.zeros(5)); s.b = torch.nn.Parameter(torch.ones(5)); s.deep = deep
        s.n = torch.nn.Sequential(torch.nn.Linear(128, 64), torch.nn.GELU(), torch.nn.Linear(64, 1)); torch.nn.init.zeros_(s.n[2].weight); torch.nn.init.zeros_(s.n[2].bias)

    def forward(s, i):
        o = band[i] @ s.a + (band[i] @ s.b) * z[i]
        return o + s.n(X[i])[:, 0] if s.deep else o


def fit(ix, deep, seed=0):
    """stops early on a tenth of the drafts"""
    torch.manual_seed(seed); v = draft[ix] % 10 == seed; tr, va = torch.tensor(ix[~v]), torch.tensor(ix[v]); h = Head(deep); F = torch.nn.functional.binary_cross_entropy_with_logits
    opt = torch.optim.AdamW([{"params": h.n.parameters(), "weight_decay": .1, "lr": 5e-4}, {"params": [h.a, h.b], "weight_decay": 0, "lr": 1e-2}]); best, st, bad = 9, None, 0
    for ep in range(30):
        for i in tr[torch.randperm(len(tr))].split(2048): opt.zero_grad(); F(h(i), y[i]).backward(); opt.step()
        with torch.no_grad(): l = F(h(va), y[va]).item()
        if l < best - 1e-5: best, st, bad = l, {k: t.clone() for k, t in h.state_dict().items()}, 0
        else:
            bad += 1
            if bad == 4: break
    h.load_state_dict(st); return h


H = {}
ppl = d.grp.isin(["equal", "strong"])
for g, sel in (("people", ppl), ("equal", d.grp == "equal"), ("strong", d.grp == "strong"), ("self", d.grp == "self"), ("true", d.grp == "true")):
    ix = np.nonzero(sel.to_numpy() & A)[0]; H[g] = fit(ix, True, 0), fit(ix, True, 1), fit(ix, False)
for test in ("equal", "strong", "self", "true"):
    for s in ("fdn", "mh3"):
        q = np.nonzero(((d.grp == test) & (d.set == s)).to_numpy() & ~A)[0]; yy, i = d.y.to_numpy()[q], torch.tensor(q); base = None
        # the reference: c1's estimate with the shift and stretch of the group it is read on
        ref = H[test][2]
        with torch.no_grad(): l0 = ll(yy, torch.sigmoid(ref(i)).numpy())
        print(f"{test} {s}: {len(q)} positions; c1 as it is {ll(yy, d.p.to_numpy()[q]).mean():.4f}, shifted {l0.mean():.4f}, AUC {roc_auc_score(yy, d.p.to_numpy()[q]):.4f}")
        got = {}
        for g in H:
            with torch.no_grad():   # the extra term learned on group g, on top of the test group's own shift and stretch
                e = sum(h.n(X[i])[:, 0] + band[i] @ (h.a - H[g][2].a) + (band[i] @ (h.b - H[g][2].b)) * z[i] for h in H[g][:2]) / 2; p = torch.sigmoid(ref(i) + e).numpy()
            v = got[g] = l0 - ll(yy, p); lo, hi = boots(d.gid.to_numpy()[q], [v], 500)[0]
            print(f"   taught on {g:7s} gains {v.mean():+.4f} ({lo:+.4f} to {hi:+.4f})  AUC {roc_auc_score(yy, p):.4f}")
        v = got["people"] - got["self"]; lo, hi = boots(d.gid.to_numpy()[q], [v], 500)[0]; print(f"   people's results over c1's own (both read from rows): {v.mean():+.4f} ({lo:+.4f} to {hi:+.4f})")

print("\nTurns left (the player's own turns after this one); R2 on half B, and mean miss in turns")
Y = np.log1p(d.left.to_numpy()); feat = yard(d); inn = np.hstack([P, feat[:, :2]]); few = np.hstack([feat, d.z.to_numpy()[:, None], abs(d.z.to_numpy())[:, None]])
r2 = lambda t, p: 1 - ((t - p) ** 2).sum() / ((t - t.mean()) ** 2).sum()
M = {}
for g in ("self", "true", "people"):
    sel = (ppl if g == "people" else d.grp == g).to_numpy(); ix = np.nonzero(sel & A)[0]
    mk = lambda: GBR(max_iter=250, learning_rate=.06, min_samples_leaf=100)
    M[g] = dict(turn=mk().fit(feat[ix][:, :2], Y[ix]), board=mk().fit(feat[ix], Y[ix]), board_win=mk().fit(few[ix], Y[ix]), inner_line=make_pipeline(StandardScaler(), RidgeCV([1, 100, 1e4])).fit(inn[ix], Y[ix]), inner=mk().fit(inn[ix], Y[ix]), inner_board=mk().fit(np.hstack([P, few])[ix], Y[ix]))
F = dict(turn=feat[:, :2], board=feat, board_win=few, inner_line=inn, inner=inn, inner_board=np.hstack([P, few]))
for test, fr in (("true", ("true",)), ("self", ("self",)), ("equal", ("people", "self")), ("strong", ("people", "self"))):
    for s in ("fdn", "mh3"):
        q = np.nonzero(((d.grp == test) & (d.set == s)).to_numpy() & ~A)[0]; print(f"{test} {s}: {len(q)} positions, {d.left.to_numpy()[q].mean():.1f} turns left on average")
        for g in fr:
            pr = {n: M[g][n].predict(F[n][q]) for n in F}
            dif = (Y[q] - pr["board_win"]) ** 2 - (Y[q] - pr["inner"]) ** 2; lo, hi = boots(d.gid.to_numpy()[q], [dif / Y[q].var()], 300)[0]
            print(f"   learned on {g}: " + "  ".join(f"{n} {r2(Y[q], p):.3f}/{abs(np.expm1(p) - d.left.to_numpy()[q]).mean():.2f}" for n, p in pr.items()) + f"  | inner minus board_win {lo:+.3f} to {hi:+.3f}")
