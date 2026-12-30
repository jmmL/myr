"""Exp 117 Stage A: fit BottomNet (306 -> 64 -> 32 -> 1) on centered within-hand branch outcomes.

  python organic/bottom_fit.py --labels organic/runs/117-mulligan-and-bottoming/bottom_labels \
      --out organic/runs/117-mulligan-and-bottoming/bottom_fit [--passes 12] [--seed 21171]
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
    # Offset hand_idx per chunk so hands stay distinct
    Xs, ys, hs = [], [], []
    off = 0
    for p in parts:
        Xs.append(p["f"])
        ys.append(p["centered"])
        h = p["hand_idx"] + off
        hs.append(h)
        off = int(h.max()) + 1 if len(h) else off + 1
    return np.concatenate(Xs).astype(np.float32), np.concatenate(ys).astype(np.float32), np.concatenate(hs)


def export(net, mean, std, path):
    lins = [m for m in net if isinstance(m, torch.nn.Linear)]
    doc = {"nf": int(mean.shape[0]), "mean": mean.tolist(), "std": std.tolist(),
           "w": [l.weight.detach().cpu().numpy().astype(np.float32).ravel().tolist() for l in lins],
           "b": [l.bias.detach().cpu().numpy().astype(np.float32).tolist() for l in lins],
           "out": [l.out_features for l in lins], "threshold": 0.0}
    Path(path).write_text(json.dumps(doc))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--passes", type=int, default=12)
    ap.add_argument("--seed", type=int, default=21171)
    ap.add_argument("--hidden", type=int, default=64)
    ap.add_argument("--hidden2", type=int, default=32)
    ap.add_argument("--dropout", type=float, default=0.25)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--wd", type=float, default=1e-2)
    ap.add_argument("--batch", type=int, default=1024)
    ap.add_argument("--std-floor", type=float, default=0.1)
    ap.add_argument("--alarm-share", type=float, default=0.05)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(a.seed)
    rng = np.random.default_rng(a.seed)

    X, y, h = load_labels(a.labels)
    nf = X.shape[1]
    uh = np.unique(h)
    rng.shuffle(uh)
    n_alarm_h = int(len(uh) * a.alarm_share)
    alarm_hands = set(uh[:n_alarm_h].tolist())
    alarm_mask = np.array([hi in alarm_hands for hi in h], dtype=bool)
    train = np.nonzero(~alarm_mask)[0]
    alarm = np.nonzero(alarm_mask)[0]

    mean = X[train].mean(0)
    raw_std = X[train].std(0)
    std = np.where(raw_std < 1e-4, 1.0, np.maximum(raw_std, a.std_floor)).astype(np.float32)
    Xs = torch.from_numpy((X - mean) / std)
    yt = torch.from_numpy(y)

    net = torch.nn.Sequential(
        torch.nn.Linear(nf, a.hidden), torch.nn.ReLU(), torch.nn.Dropout(a.dropout),
        torch.nn.Linear(a.hidden, a.hidden2), torch.nn.ReLU(), torch.nn.Dropout(a.dropout),
        torch.nn.Linear(a.hidden2, 1),
    )
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=a.wd)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=a.passes, eta_min=a.lr * 0.01)

    meta = {"args": vars(a), "nf": nf, "branches": len(y), "hands": len(uh), "train": len(train), "alarm": len(alarm)}
    (out / "fit_meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta), flush=True)
    log = open(out / "fit_log.jsonl", "a")
    al_const = float((y[alarm] ** 2).mean()) if len(alarm) else float("nan")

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
        al = float(((pred[alarm] - y[alarm]) ** 2).mean()) if len(alarm) else float("nan")
        row = {"pass": p, "lr": round(cur_lr, 6), "train_mse": round(tot / len(train), 5),
               "alarm_mse": round(al, 5), "alarm_r2": round(1.0 - al / al_const, 5) if len(alarm) and al_const > 0 else None}
        log.write(json.dumps(row) + "\n")
        log.flush()
        print(json.dumps(row), flush=True)
        export(net, mean, std, out / f"bottom_p{p:02d}.json")


if __name__ == "__main__":
    main()
