"""Exp 090: fit the opening-hand model on open_gen.py's paired labels.

A small network reads the focal seat's OpenFeatures (its own first seven, its own deck, play or draw, a5's value)
and predicts the score gained by redrawing instead of keeping (the paired label, redraw minus keep). At play the
seat redraws its first hand when the prediction is above 0 (liborganic-090 Config.OpenNet). No hand-written rule
decides; the network learns from a5's own games.

  python organic/open_fit.py --labels organic/runs/090-learned-mulligan/labels --out organic/runs/090-learned-mulligan/fit \
      [--passes 12] [--seed 20901] [--hidden 64]

Saves OUT/open_pNN.json after every pass (the Go file format). Checkpoints are chosen by games (open_eval.py), never
by loss; the losses printed are a divergence alarm only.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import torch


def load_labels(d):
    parts = [np.load(p) for p in sorted(Path(d).glob("chunk_*.npz"))]
    if not parts:
        raise SystemExit(f"no chunks in {d}")
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0].files}


def export(net, mean, std, path, threshold=0.0, zero_cols=()):
    lins = [m for m in net if isinstance(m, torch.nn.Linear)]
    ws = [l.weight.detach().cpu().numpy().astype(np.float32).copy() for l in lins]
    if len(zero_cols):
        ws[0][:, list(zero_cols)] = 0  # an ablated input must stay unread at play too, where it is not zero (exp 144)
    doc = {"nf": int(mean.shape[0]), "mean": mean.tolist(), "std": std.tolist(),
           "w": [w.ravel().tolist() for w in ws],
           "b": [l.bias.detach().cpu().numpy().astype(np.float32).tolist() for l in lins],
           "out": [l.out_features for l in lins], "threshold": threshold}
    Path(path).write_text(json.dumps(doc))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--passes", type=int, default=12)
    ap.add_argument("--seed", type=int, default=20901)
    ap.add_argument("--hidden", type=int, default=64)
    ap.add_argument("--hidden2", type=int, default=32)
    ap.add_argument("--dropout", type=float, default=0.25)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--wd", type=float, default=1e-2)
    ap.add_argument("--batch", type=int, default=1024)
    ap.add_argument("--std-floor", type=float, default=0.1, help="minimum feature std to stop sparse bits exploding")
    ap.add_argument("--alarm-share", type=float, default=0.05, help="share of openings kept out for the loss alarm")
    ap.add_argument("--no-deck", action="store_true", help="zero the own-deck features (ablation), including the "
                    "exp 144 possible-hands block when present (it is dealt from the own deck)")
    ap.add_argument("--drop-poss", action="store_true", help="exp 144: fit on the first 218 features only (the 117 "
                    "layout) when the labels carry the possible-hands block")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(a.seed)
    rng = np.random.default_rng(a.seed)
    L = load_labels(a.labels)
    X = L["f"].astype(np.float32)
    if a.drop_poss:
        X = np.ascontiguousarray(X[:, :218])
    nf = X.shape[1]
    deck_cols = list(range(80, 160))
    if nf >= 218:
        deck_cols += list(range(178, 184)) + [185] + list(range(196, 202))
    if nf > 218:
        deck_cols += list(range(218, nf))  # exp 144 possible-hands block
    if a.no_deck:
        X[:, deck_cols] = 0
    y = (L["redraw_score"] - L["keep_score"]).astype(np.float32)
    n = len(y)
    perm = rng.permutation(n)
    n_alarm = int(n * a.alarm_share)
    alarm, train = perm[:n_alarm], perm[n_alarm:]
    mean = X[train].mean(0)
    raw_std = X[train].std(0)
    std = np.where(raw_std < 1e-4, 1.0, np.maximum(raw_std, a.std_floor)).astype(np.float32)
    if a.no_deck:
        mean[deck_cols], std[deck_cols] = 0, 1
    Xs = torch.from_numpy((X - mean) / std)
    yt = torch.from_numpy(y)
    net = torch.nn.Sequential(
        torch.nn.Linear(nf, a.hidden), torch.nn.ReLU(), torch.nn.Dropout(a.dropout),
        torch.nn.Linear(a.hidden, a.hidden2), torch.nn.ReLU(), torch.nn.Dropout(a.dropout),
        torch.nn.Linear(a.hidden2, 1),
    )
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=a.wd)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=a.passes, eta_min=a.lr * 0.01)
    land_n = L["f"][:, 0].round().astype(int)  # the hand's land count (first card fact: the land type bit)
    meta = {"args": vars(a), "nf": nf, "openings": n, "train": len(train), "alarm": n_alarm,
            "label_mean": float(y.mean()),
            "on_play_share": float(L["on_play"].mean()),
            "label_mean_by_lands": {int(k): [int((land_n == k).sum()), round(float(y[land_n == k].mean()), 4)]
                                    for k in np.unique(land_n)}}
    (out / "fit_meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta), flush=True)
    log = open(out / "fit_log.jsonl", "a")
    al_const = float(((y[alarm] - y[train].mean()) ** 2).mean()) if n_alarm else float("nan")
    for p in range(1, a.passes + 1):
        net.train()
        order = torch.from_numpy(rng.permutation(train))
        tot = 0.0
        for k in range(0, len(order), a.batch):
            idx = order[k:k + a.batch]
            loss = ((net(Xs[idx]).squeeze(1) - yt[idx]) ** 2).mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
            tot += loss.item() * len(idx)
        cur_lr = opt.param_groups[0]["lr"]
        sched.step()
        net.eval()
        with torch.no_grad():
            pred = net(Xs).squeeze(1).numpy()
        al = float(((pred[alarm] - y[alarm]) ** 2).mean()) if n_alarm else float("nan")
        redraw = pred > 0
        al_red = redraw[alarm] if n_alarm else np.zeros(0, bool)
        al_y = y[alarm] if n_alarm else np.zeros(0, np.float32)
        al_red_share = float(al_red.mean()) if n_alarm else float("nan")
        al_red_gain = float(al_y[al_red].mean()) if n_alarm and al_red.any() else None
        row = {"pass": p, "lr": round(cur_lr, 6), "train_mse": round(tot / len(train), 5),
               "alarm_mse": round(al, 5), "alarm_mse_const": round(al_const, 5) if n_alarm else None,
               "alarm_r2": round(1.0 - al / al_const, 5) if n_alarm and al_const > 0 else None,
               "redraw_share": round(float(redraw.mean()), 4),
               "alarm_redraw_share": round(al_red_share, 4) if n_alarm else None,
               "alarm_label_mean_where_redraw": round(al_red_gain, 4) if al_red_gain is not None else None,
               "alarm_expected_gain": round(al_red_share * al_red_gain, 5) if al_red_gain is not None else None,
               "redraw_share_by_lands": {int(k): round(float(redraw[land_n == k].mean()), 3) for k in np.unique(land_n)},
               "redraw_share_play_draw": [round(float(redraw[L["on_play"] == v].mean()), 3) for v in (1, 0)],
               "label_mean_where_redraw": round(float(y[redraw].mean()), 4) if redraw.any() else None}
        print(json.dumps(row), flush=True)
        log.write(json.dumps(row) + "\n")
        log.flush()
        export(net, mean, std, out / f"open_p{p:02d}.json", zero_cols=deck_cols if a.no_deck else ())
    torch.save({"state": net.state_dict(), "mean": mean, "std": std, "args": vars(a)}, out / "final.pt")


if __name__ == "__main__":
    main()
