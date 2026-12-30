"""Exp 200: score opening and bottoming rules exactly on the counterfactual tables, fit the small models, pick.

Every rule is scored on real game results only, on hands held out of its fit (5 folds by hand), with intervals
clustered by hand (both luck replicates of a hand belong to one cluster).

  bottom (stage A table): a rule picks the card to put back; its score is the mean result of the branch it picks.
    b0    a7's own choice (expected result under a7's probabilities: the baseline, today's play)
    b1    put back the card whose resulting six-card position a7 values highest (no fitting)
    b2-*  a set model on a7's vectors of each resulting position, fitted to the result centred within the hand
          (wl), to a7's value at the focal seat's own turn 3 (v3), or their average (mix)
    bref  117's 306-fact model refitted (yardstick only; never picked)
    Pick: best of b1 / b2-* whose gain over b0 has a 95% low end above +1 point; within one paired standard error
    of the best, the simpler (b1 first). Otherwise none (a7 keeps choosing).

  open (stage B table): a rule says keep or redraw; gain = mean over hands of [redraw] x (redraw - keep result).
    k0    always keep (gain 0)
    k1    redraw when a7's value of the hand is below a learned threshold (one on the play, one on the draw)
    k2-*  a set model on a7's hand-card vectors and pooled vector (targets wl / v3 / mix as above)
    k3-*  k2 plus 144's 32-other-hands block (a7's values of other sevens from the same deck)
    kref  144's 218-fact opener refitted (yardstick only)
    Also: the true per-hand gain's spread from the two replicates (mean of the product of their redraw-minus-keep
    differences = E[g^2]), and each rule's share of it.
    Pick: highest held-out gain; within one paired standard error of it, the simpler (k1, k2-wl, k2-v3, k2-mix,
    k3-wl, ...). Gate metric gain_low = the pick's 95% low end.

  python organic/fit_200.py bottom --table DIR --out DIR
  python organic/fit_200.py open --table DIR --out DIR [--bottom-pick DIR/bottom_pick.json]
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cores  # noqa: E402

TURN_UNSEEN = 9.0
FOLDS = 5
TARGETS = ("wl", "v3", "mix")


def load(d):
    parts = [dict(np.load(p)) for p in sorted(Path(d).glob("chunk_[0-9][0-9][0-9][0-9].npz"))]
    if not parts:
        raise SystemExit(f"no chunks in {d}")
    t = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    ok = t["ok"]
    return {k: v[ok] for k, v in t.items()}


def turn3(tv, score):
    """a7's value at the focal seat's own turn 3 in score units; the game's result where it never got there."""
    v = tv[..., 1]
    return np.where(v >= TURN_UNSEEN - 0.5, score, (v + 1) / 2)


def folds_of(n, seed):
    return np.random.default_rng(seed).permutation(n) % FOLDS


def mean_ci(x):
    x = np.asarray(x, float)
    m = float(x.mean())
    se = float(x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else float("nan")
    return {"mean": m, "se": se, "low": m - 1.96 * se, "high": m + 1.96 * se}


# ---------------------------------------------------------------- the set model (k2, k3, b2)

def set_net(card_in, ctx_extra, h1=64, h2=64, dropout=0.25):
    import torch

    class SetNet(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.card = torch.nn.Linear(card_in, h1)
            self.l1 = torch.nn.Linear(h1 + ctx_extra, h2)
            self.l2 = torch.nn.Linear(h2, 1)
            self.drop = torch.nn.Dropout(dropout)

        def forward(self, cards, mask, ctx):  # cards [B, n, card_in] standardised, mask [B, n], ctx [B, extra] std.
            h = torch.relu(self.card(cards)) * mask[..., None]
            x = torch.cat([h.sum(1), ctx], 1)
            return self.l2(self.drop(torch.relu(self.l1(x)))).squeeze(1)

    return SetNet()


class SetModel:
    """Fit / predict / export the set model. cards [N, n, 64], mask [N, n], ctx [N, extra] (pooled, on play[, poss])."""

    def __init__(self, seed, passes=12, lr=1e-3, wd=1e-2, batch=512, h1=64, h2=64):
        self.seed, self.passes, self.lr, self.wd, self.batch, self.h1, self.h2 = seed, passes, lr, wd, batch, h1, h2

    def fit(self, cards, mask, ctx, y):
        import torch
        torch.manual_seed(self.seed)
        rng = np.random.default_rng(self.seed)
        m = mask.astype(bool)
        self.cm = cards[m].mean(0).astype(np.float32)
        self.cs = np.maximum(cards[m].std(0), 1e-3).astype(np.float32)
        self.xm = ctx.mean(0).astype(np.float32)
        self.xs = np.where(ctx.std(0) < 1e-4, 1.0, np.maximum(ctx.std(0), 0.05)).astype(np.float32)
        C, M, X = self._tensors(cards, mask, ctx)
        Y = torch.from_numpy(y.astype(np.float32))
        self.net = set_net(cards.shape[2], ctx.shape[1], self.h1, self.h2)
        opt = torch.optim.AdamW(self.net.parameters(), lr=self.lr, weight_decay=self.wd)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=self.passes, eta_min=self.lr * 0.01)
        self.loss = []
        for _ in range(self.passes):
            self.net.train()
            tot = 0.0
            for idx in np.array_split(rng.permutation(len(y)), max(1, len(y) // self.batch)):
                i = torch.from_numpy(idx)
                loss = ((self.net(C[i], M[i], X[i]) - Y[i]) ** 2).mean()
                opt.zero_grad()
                loss.backward()
                opt.step()
                tot += loss.item() * len(idx)
            sched.step()
            self.loss.append(tot / len(y))
        return self

    def _tensors(self, cards, mask, ctx):
        import torch
        C = torch.from_numpy(((cards - self.cm) / self.cs).astype(np.float32))
        return C, torch.from_numpy(mask.astype(np.float32)), torch.from_numpy(((ctx - self.xm) / self.xs).astype(np.float32))

    def predict(self, cards, mask, ctx):
        import torch
        self.net.eval()
        with torch.no_grad():
            out = [self.net(*self._tensors(cards[i], mask[i], ctx[i])).numpy()
                   for i in np.array_split(np.arange(len(cards)), max(1, len(cards) // 8192))]
        return np.concatenate(out)

    def export(self, poss, threshold=0.0):
        """The Go OpenRule (set-model): ctx standardisation of [sum phi (identity), pooled, on play, poss]."""
        n = self.net
        f = lambda t: t.detach().numpy().astype(np.float32).ravel().tolist()  # noqa: E731
        return {"kind": "set-model", "card_in": int(len(self.cm)), "h1": self.h1, "h2": self.h2,
                "card_mean": self.cm.tolist(), "card_std": self.cs.tolist(), "card_w": f(n.card.weight),
                "card_b": f(n.card.bias), "ctx_mean": [0.0] * self.h1 + self.xm.tolist(),
                "ctx_std": [1.0] * self.h1 + self.xs.tolist(), "w1": f(n.l1.weight), "b1": f(n.l1.bias),
                "w2": f(n.l2.weight), "b2": float(n.l2.bias.item()), "poss": int(poss), "threshold": float(threshold)}


def mlp_fit_predict(Xtr, ytr, Xte, seed, passes=12, export=""):
    """The 090/117/144 yardstick model (fact inputs, 64-32 ReLU MLP) fitted on train rows, predicted on test rows;
    export: also write it as a Go OpenNet / BottomNet file (open_fit.py's format, threshold 0)."""
    import torch
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    m, s = Xtr.mean(0), Xtr.std(0)
    s = np.where(s < 1e-4, 1.0, np.maximum(s, 0.1))
    A = torch.from_numpy(((Xtr - m) / s).astype(np.float32))
    B = torch.from_numpy(((Xte - m) / s).astype(np.float32))
    Y = torch.from_numpy(ytr.astype(np.float32))
    net = torch.nn.Sequential(torch.nn.Linear(A.shape[1], 64), torch.nn.ReLU(), torch.nn.Dropout(0.25),
                              torch.nn.Linear(64, 32), torch.nn.ReLU(), torch.nn.Dropout(0.25), torch.nn.Linear(32, 1))
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=passes, eta_min=1e-5)
    for _ in range(passes):
        net.train()
        for idx in np.array_split(rng.permutation(len(ytr)), max(1, len(ytr) // 1024)):
            i = torch.from_numpy(idx)
            loss = ((net(A[i]).squeeze(1) - Y[i]) ** 2).mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
        sched.step()
    net.eval()
    if export:
        lins = [x for x in net if isinstance(x, torch.nn.Linear)]
        Path(export).write_text(json.dumps({
            "nf": int(A.shape[1]), "mean": m.astype(np.float32).tolist(), "std": s.astype(np.float32).tolist(),
            "w": [x.weight.detach().numpy().astype(np.float32).ravel().tolist() for x in lins],
            "b": [x.bias.detach().numpy().astype(np.float32).tolist() for x in lins],
            "out": [x.out_features for x in lins], "threshold": 0.0}))
    with torch.no_grad():
        return net(B).squeeze(1).numpy()


def pick_simplest(results, order, key="gain"):
    """The best rule by results[name][key]['mean']; within one paired SE of it (results[name]['vs'][best]), the
    first in order."""
    best = max(order, key=lambda n: results[n][key]["mean"])
    for n in order:
        if n == best:
            return best
        d = results[best]["per_hand"] - results[n]["per_hand"]
        if d.mean() <= d.std(ddof=1) / np.sqrt(len(d)):
            return n
    return best


def strip(res):
    return {k: {kk: vv for kk, vv in v.items() if kk != "per_hand"} for k, v in res.items()}


# ---------------------------------------------------------------- stage A

def bottom(a):
    t = load(a.table)
    H = len(t["u"])
    valid = t["cand"] >= 0  # [H, C]
    y = np.nanmean(t["score"], axis=1)  # [H, C] mean over replicates
    y = np.where(valid, y, 0.0)
    v3 = np.where(valid, np.nanmean(turn3(t["turnv"], t["score"]), axis=1), 0.0)
    cnt = valid.sum(1, keepdims=True)
    centre = lambda z: np.where(valid, z - (z * valid).sum(1, keepdims=True) / cnt, 0.0)  # noqa: E731
    targets = {"wl": centre(y), "v3": centre(v3)}
    targets["mix"] = (targets["wl"] + targets["v3"]) / 2
    p = np.where(valid, t["p"], 0.0)
    own = (p * y).sum(1) / np.maximum(p.sum(1), 1e-9)  # b0 per hand
    folds = folds_of(H, a.seed)
    res = {}

    def score_choice(name, choice):
        per = y[np.arange(H), choice] - own
        res[name] = {"gain": mean_ci(per), "score_after_mulligan": float(y[np.arange(H), choice].mean()),
                     "per_hand": per}

    res["b0"] = {"gain": mean_ci(np.zeros(H)), "score_after_mulligan": float(own.mean()), "per_hand": np.zeros(H)}
    score_choice("b1", np.where(valid, t["av"], -np.inf).argmax(1))
    # items: one per (hand, candidate)
    hi, ci = np.nonzero(valid)
    cards = t["hvec"][hi, ci].astype(np.float32)  # [N, 6, 64]
    mask = np.ones(cards.shape[:2], np.float32)
    ctx = np.concatenate([t["vec"][hi, ci].astype(np.float32), t["on_play"][hi, None].astype(np.float32)], 1)
    for tg in TARGETS:
        pred = np.full(valid.shape, -np.inf)
        for f in range(FOLDS):
            tr, te = folds[hi] != f, folds[hi] == f
            m = SetModel(a.seed + 2, passes=a.passes).fit(cards[tr], mask[tr], ctx[tr], targets[tg][hi[tr], ci[tr]])
            pred[hi[te], ci[te]] = m.predict(cards[te], mask[te], ctx[te])
        score_choice(f"b2-{tg}", pred.argmax(1))
    bf = t["bf"][hi, ci].astype(np.float32)
    pred = np.full(valid.shape, -np.inf)
    for f in range(FOLDS):
        tr, te = folds[hi] != f, folds[hi] == f
        pred[hi[te], ci[te]] = mlp_fit_predict(bf[tr], targets["wl"][hi[tr], ci[tr]], bf[te], a.seed + 3)
    score_choice("bref", pred.argmax(1))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    mlp_fit_predict(bf, targets["wl"][hi, ci], bf[:1], a.seed + 3, export=str(out / "bref_bottom_net.json"))
    order = ["b1"] + [f"b2-{tg}" for tg in TARGETS]
    eligible = [n for n in order if res[n]["gain"]["low"] > a.bottom_bar]
    pick = pick_simplest(res, eligible) if eligible else "b0"
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rule = ""
    if pick == "b1":
        rule = str(out / "bottom_rule.json")
        Path(rule).write_text(json.dumps({"kind": "afterstate-value"}))
    elif pick.startswith("b2-"):
        m = SetModel(a.seed + 2, passes=a.passes).fit(cards, mask, ctx, targets[pick[3:]][hi, ci])
        rule = str(out / "bottom_rule.json")
        Path(rule).write_text(json.dumps(m.export(0)))
    summ = {"stage": "bottom", "hands": H, "candidates_mean": float(valid.sum(1).mean()), "bar": a.bottom_bar,
            "pick": pick, "rule": rule, "rules": strip(res),
            "a7_put_back_best_share": float((np.where(valid, p, -1).argmax(1) == y.argmax(1)).mean())}
    (out / "bottom_pick.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ), flush=True)


# ---------------------------------------------------------------- stage B

def threshold_fit(value, on_play, dbar, idx):
    """k1: per play/draw, the value threshold (redraw below it) maximising the train hands' summed gain."""
    th = {}
    for op in (1, 0):
        s = idx[on_play[idx] == op]
        if len(s) == 0:
            th[op] = -2.0
            continue
        o = s[np.argsort(value[s])]
        cum = np.concatenate([[0.0], np.cumsum(dbar[o])])  # gain of redrawing the k lowest
        k = int(cum.argmax())
        th[op] = -2.0 if k == 0 else float((value[o[k - 1]] + (value[o[k]] if k < len(o) else value[o[k - 1]] + 1e-3)) / 2)
    return th


def open_(a):
    t = load(a.table)
    H = len(t["value"])
    D = t["redraw"] - t["keep"]  # [H, R]
    dbar = D.mean(1)
    v3 = (turn3(t["redraw_turnv"], t["redraw"]) - turn3(t["keep_turnv"], t["keep"])).mean(1)
    targets = {"wl": dbar, "v3": v3, "mix": (dbar + v3) / 2}
    folds = folds_of(H, a.seed)
    res = {}
    preds = {}

    def score_redraw(name, redraw, score=None):
        per = redraw * dbar
        res[name] = {"gain": mean_ci(per), "redraw_share": float(redraw.mean()),
                     "gain_per_redrawn_hand": float(dbar[redraw > 0].mean()) if redraw.any() else None,
                     "redraw_share_play_draw": [float(redraw[t["on_play"] == v].mean()) for v in (1, 0)],
                     "per_hand": per}
        if score is not None:
            preds[name] = score

    score_redraw("k0", np.zeros(H))
    red, thr = np.zeros(H), []
    for f in range(FOLDS):
        th = threshold_fit(t["value"], t["on_play"], dbar, np.nonzero(folds != f)[0])
        thr.append(th)
        te = folds == f
        lim = np.where(t["on_play"][te] == 1, th[1], th[0])
        red[te] = t["value"][te] < lim
    score_redraw("k1", red, -t["value"])
    res["k1"]["thresholds_by_fold"] = thr
    cards = t["hvec"].astype(np.float32)
    mask = (t["hcard"] >= 0).astype(np.float32)
    base_ctx = np.concatenate([t["vec"].astype(np.float32), t["on_play"][:, None].astype(np.float32)], 1)
    poss = t["f"][:, 218:224].astype(np.float32)
    ctxs = {"k2": base_ctx, "k3": np.concatenate([base_ctx, poss], 1)}
    for kind in ("k2", "k3"):
        for tg in TARGETS:
            pred = np.zeros(H)
            for f in range(FOLDS):
                tr, te = folds != f, folds == f
                m = SetModel(a.seed + 2, passes=a.passes).fit(cards[tr], mask[tr], ctxs[kind][tr], targets[tg][tr])
                pred[te] = m.predict(cards[te], mask[te], ctxs[kind][te])
            score_redraw(f"{kind}-{tg}", (pred > 0).astype(float), pred)
    pred = np.zeros(H)
    for f in range(FOLDS):
        tr, te = folds != f, folds == f
        pred[te] = mlp_fit_predict(t["f"][tr, :218], dbar[tr], t["f"][te, :218], a.seed + 3)
    score_redraw("kref", (pred > 0).astype(float), pred)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    mlp_fit_predict(t["f"][:, :218], dbar, t["f"][:1, :218], a.seed + 3, export=str(out / "kref_open_net.json"))
    # how much is there to find: E[g^2] from the replicates' product, and each rule's share of the true spread
    prod = D[:, 0] * D[:, 1]
    eg2 = mean_ci(prod)
    var_g = eg2["mean"] - float(dbar.mean()) ** 2
    for n, s in preds.items():
        c = np.cov(s, dbar)[0, 1]
        res[n]["true_spread_share"] = float(c * c / (np.var(s, ddof=1) * var_g)) if var_g > 0 else None
    order = ["k1"] + [f"k2-{tg}" for tg in TARGETS] + [f"k3-{tg}" for tg in TARGETS]
    pick = pick_simplest(res, order)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rule_path = out / "open_rule.json"
    if pick == "k1":
        th = threshold_fit(t["value"], t["on_play"], dbar, np.arange(H))
        rule_path.write_text(json.dumps({"kind": "value-threshold", "play": th[1], "draw": th[0]}))
    else:
        kind, tg = pick.split("-")
        m = SetModel(a.seed + 2, passes=a.passes).fit(cards, mask, ctxs[kind], targets[tg])
        rule_path.write_text(json.dumps(m.export(32 if kind == "k3" else 0)))
    bottom_rule = ""
    if a.bottom_pick and Path(a.bottom_pick).exists():
        bottom_rule = json.loads(Path(a.bottom_pick).read_text()).get("rule", "")
    g = res[pick]["gain"]
    summ = {"stage": "open", "hands": H, "pick": pick, "open_rule": str(rule_path), "bottom_rule": bottom_rule,
            "gain": g["mean"], "gain_low": g["low"], "gain_high": g["high"],
            "best_share_of_true_spread": res[pick].get("true_spread_share"),
            "mean_redraw_minus_keep": float(dbar.mean()), "e_g2": eg2, "var_true_gain": var_g,
            "kref_gain": res["kref"]["gain"], "note": "up to 7 eligible fits compared: the pick's table number is "
            "slightly flattering; the raw screen is the clean check", "rules": strip(res)}
    (out / "summary.json").write_text(json.dumps(summ, indent=1))
    (out / "open_pick.json").write_text(json.dumps({k: summ[k] for k in ("pick", "open_rule", "bottom_rule", "gain",
                                                                        "gain_low")}, indent=1))
    print(json.dumps({k: v for k, v in summ.items() if k != "rules"}), flush=True)
    for n in order + ["kref"]:
        print(n, json.dumps({k: v for k, v in strip(res)[n].items() if k in ("gain", "redraw_share",
                                                                              "true_spread_share")}), flush=True)


def rule_predict(r, cards, mask, vec, on_play, poss=None):
    """numpy twin of the Go OpenRule.predict (set-model) for a batch."""
    W = np.array(r["card_w"], np.float32).reshape(r["h1"], r["card_in"])
    x = (cards - np.array(r["card_mean"], np.float32)) / np.array(r["card_std"], np.float32)
    h = (np.maximum(x @ W.T + np.array(r["card_b"], np.float32), 0) * mask[..., None]).sum(1)
    parts = [h, vec, on_play[:, None].astype(np.float32)] + ([poss] if r["poss"] else [])
    z = (np.concatenate(parts, 1) - np.array(r["ctx_mean"], np.float32)) / np.array(r["ctx_std"], np.float32)
    W1 = np.array(r["w1"], np.float32).reshape(r["h2"], -1)
    return np.maximum(z @ W1.T + np.array(r["b1"], np.float32), 0) @ np.array(r["w2"], np.float32) + r["b2"]


def parity(a):
    """Smoke: a k3 set model exported to Go decides each first seven exactly as its Python twin and the torch model."""
    from env import OPP_SELF, Env
    from open_table_200 import A7, POOL_TSV, split_decks
    from rollout import paired_deals
    t = load(a.table)
    cards, mask = t["hvec"].astype(np.float32), (t["hcard"] >= 0).astype(np.float32)
    ctx = np.concatenate([t["vec"].astype(np.float32), t["on_play"][:, None].astype(np.float32),
                          t["f"][:, 218:224].astype(np.float32)], 1)
    dbar = (t["redraw"] - t["keep"]).mean(1)
    m = SetModel(a.seed, passes=3).fit(cards, mask, ctx, dbar)
    thr = float(np.median(m.predict(cards, mask, ctx)))
    rule = m.export(32, threshold=thr)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "rule.json").write_text(json.dumps(rule))
    twin = rule_predict(rule, cards, mask, t["vec"].astype(np.float32), t["on_play"], t["f"][:, 218:224].astype(np.float32))
    torch_gap = float(np.abs(twin - m.predict(cards, mask, ctx)).max())
    decks, net = split_decks("train", a.deck_pool or POOL_TSV), str(a.net or A7)
    deals = paired_deals(64, len(decks), a.seed + 9, None)
    used = sorted({d[0] for d in deals} | {d[1] for d in deals})
    loc = {d: k for k, d in enumerate(used)}
    env = Env([decks[d] for d in used], batch=64, opp=OPP_SELF, deals=[(loc[x], loc[y], s, l) for x, y, s, l in deals],
              extra={"search": True, "go_net": [net, net], "open_log": True, "deal_rng": True, "open_vecs": True,
                     "open_possible": 32, "open_rule": [str(out / "rule.json")]})
    env.bind_search()
    obs = env.search_reset()
    logs = {}
    while True:
        for r in env.open_log():
            logs[r["deal"]] = r
        if not (obs["end_game"] >= 0).any():
            break
        obs = env.search_step()
    for r in env.open_log():
        logs[r["deal"]] = r
    refused = env.stats()["BadDeals"]
    env.close()
    L = [logs[k] for k in sorted(logs)]
    hv = np.zeros((len(L), 7, 64), np.float32)
    mk = np.zeros((len(L), 7), np.float32)
    for i, r in enumerate(L):
        hv[i, :len(r["hand_vec"])] = r["hand_vec"]
        mk[i, :len(r["hand_vec"])] = 1
    pr = rule_predict(rule, hv, mk, np.array([r["vec"] for r in L], np.float32), np.array([r["on_play"] for r in L]),
                      np.array([r["f"][218:224] for r in L], np.float32))
    clear = np.abs(pr - thr) > 1e-4
    go = np.array([bool(r.get("rule_mull")) for r in L])
    mism = int(((pr > thr) != go)[clear].sum())
    res = {"openings": len(L), "go_redrew": int(go.sum()), "python_redraw": int((pr > thr).sum()),
           "mismatch": mism, "torch_vs_numpy_maxdiff": torch_gap,
           "pass": int(len(L) == len(deals) - refused and refused <= 0.1 * len(deals) and mism == 0 and torch_gap < 1e-3 and 0 < go.sum() < len(L))}
    (out / "parity.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["bottom", "open", "parity"])
    ap.add_argument("--table", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=22002)
    ap.add_argument("--bottom-bar", type=float, default=0.01, help="stage A: a rule's gain low end must clear this")
    ap.add_argument("--bottom-pick", default="")
    ap.add_argument("--net", default="", help="parity: the network the table was made with (default a7)")
    ap.add_argument("--deck-pool", default="", help="parity: pool.tsv of the table's set (default Foundations)")
    ap.add_argument("--passes", type=int, default=12, help="set-model training passes (090/117's 12)")
    a = ap.parse_args()
    import warnings
    import torch  # noqa: F401  (loaded before cores.threads sets its thread count)
    warnings.filterwarnings("ignore", message="Mean of empty slice")
    cores.setup()
    cores.threads(None, old=4)
    t0 = time.time()
    {"bottom": bottom, "open": open_, "parity": parity}[a.stage](a)
    print(json.dumps({"wall_s": round(time.time() - t0, 1)}), flush=True)


if __name__ == "__main__":
    main()
