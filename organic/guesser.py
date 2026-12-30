"""Exp 056: train and score an offline guesser of the opponent's deck type and hand.

  python organic/guesser.py --data organic/runs/056-guesser --out organic/runs/056-guesser/result.json

Reads <data>/train, <data>/evalA (held-out corpus decks) and <data>/randB (organic/randdecks.py decks), recorded by
organic/guesser_record.py. Trains, on train positions only (a slice of train games held back for early stopping):
  - the guesser: the organic model's reading layers with fresh weights + two outputs (the opponent's main colours as
    a class over the 32 colour masks; their hand as a distribution over pool cards);
  - the probe: linear outputs on the playing model's own summary vector (recorded; the playing model is frozen).
Scores on both test sets against three baselines on the same positions:
  - seen-colour count: the two colours most seen among the opponent's seen cards (fewer seen: the commonest training
    deck type that fits);
  - colour-only frequency: the card frequency of training decks of the guessed colours, minus seen cards;
  - the list: dirac's closed list (search/belief.go) in expectation: training decks whose colours cover every seen
    card's colours, uniformly, minus the seen cards.
Metrics by the player's own turn (1-3, 4-6, 7+): main-colour accuracy; Brier score for "holds at least one removal /
sweeper / counterspell / combat trick" (P = 1 - (1 - q_kind)^hand size, the same rule for every method); card-level
hand cross-entropy; top-5 recall. Answer kinds come from the cards' rules programs (scoring only, never trained on).
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, sample_decks  # noqa: E402
from model import Model, ModelConfig  # noqa: E402

KINDS = ("removal", "sweeper", "counter", "trick")


def load_split(d: Path):
    shards = sorted(d.glob("shard*.npz"))
    zs = [dict(np.load(s)) for s in shards]
    z = {k: np.concatenate([x[k] for x in zs]) for k in zs[0]}
    z["tok_off"] = np.concatenate([[0], np.cumsum(z["ntok"].astype(np.int64))[:-1]])
    meta = json.loads((d / "meta.json").read_text())
    return z, meta


def card_kinds(spec, tables):
    """Answer kinds per pool card + 1 (row 0 = none), read off the rules programs (as organic/rollout.py Behaviour)."""
    c, A, ops = tables, spec["all_ops"], spec["ops"]
    ins, ab, cf = c["ins_i"], c["ab_i"], c["card_f"]
    spell_ab = ab[..., 0] == spec["kinds"]["Spell"]
    not_mine = ab[..., 5] != 2
    rem = np.isin(ins[..., 0], list(ops.values())) & np.isin(ins[..., 1], [2, 3, 4])
    etb = (ab[..., 0] == spec["kinds"]["Triggered"]) & (ab[..., 1] == spec["trigs"]["ETB"]) & not_mine
    removal = (rem.any(-1) & ((spell_ab & not_mine) | etb)).any(1)

    def spell_has(op):
        return ((ins[..., 0] == A[op]) & spell_ab[..., None]).any((1, 2))

    k = {"removal": removal, "sweeper": spell_has("DestroyAll") | spell_has("DamageAll"),
         "counter": spell_has("Counter"), "trick": (cf[:, 5] > 0) & spell_has("PumpUntilEOT")}
    return {n: np.concatenate([[False], v]) for n, v in k.items()}


def deck_counts(meta, names):
    """Per deck: card counts over pool card + 1 [n_decks, n_pool + 1]."""
    idx = {n: i + 1 for i, n in enumerate(names)}
    D = np.zeros((len(meta["decks"]), len(names) + 1), np.float32)
    for k, p in enumerate(meta["decks"]):
        for e in json.loads(Path(p).read_text())["cards"]:
            if e["name"] in idx:
                D[k, idx[e["name"]]] += e["count"]
    return D


def main_colours(D, col, land):
    """A deck's main colours: colours carried by at least a fifth of its non-land cards (and 3 or more). -> mask"""
    nl = D * ~land[None]
    per = np.stack([(nl * ((col >> c) & 1)[None]).sum(1) for c in range(5)], 1)  # [decks, 5]
    tot = nl.sum(1, keepdims=True)
    main = (per >= np.maximum(3, 0.2 * tot)) * (1 << np.arange(5))[None]
    return main.sum(1).astype(np.int64)


def own_turn_bucket(turn):
    t = (turn + 1) // 2
    return np.where(t <= 3, 0, np.where(t <= 6, 1, 2))


class Guesser(nn.Module):
    def __init__(self, spec, tables, n_cards):
        super().__init__()
        self.body = Model(spec, tables, ModelConfig())
        self._x = {}
        self.body.value.register_forward_pre_hook(lambda m, inp: self._x.__setitem__("x", inp[0]))
        d2 = 2 * self.body.cfg.d
        self.colours = nn.Sequential(nn.Linear(d2, d2), nn.GELU(), nn.Linear(d2, 32))
        self.hand = nn.Sequential(nn.Linear(d2, d2), nn.GELU(), nn.Linear(d2, n_cards))

    def forward(self, ob):
        self.body(ob)
        x = self._x["x"]
        return self.colours(x), self.hand(x)


def batch_tensors(z, rows, device):
    nt = z["ntok"][rows].astype(np.int64)
    T = max(int(nt.max()), 1)
    tf = np.zeros((len(rows), T, z["tok_f"].shape[1]), np.float32)
    ti = np.zeros((len(rows), T, z["tok_i"].shape[1]), np.int64)
    for j, (r, n) in enumerate(zip(rows, nt)):
        o = z["tok_off"][r]
        tf[j, :n] = z["tok_f"][o:o + n]
        ti[j, :n] = z["tok_i"][o:o + n]
    B = len(rows)
    ob = {"tok_f": tf, "tok_i": ti, "ntok": nt, "glo_f": z["glo_f"][rows].astype(np.float32),
          "glo_i": z["glo_i"][rows].astype(np.int64), "opt_i": np.zeros((B, 1, 6), np.int64),
          "opt_f": np.zeros((B, 1, 4), np.float32), "nopt": np.ones(B, np.int64)}
    return {k: torch.from_numpy(v).to(device) for k, v in ob.items()}


def hand_loss(logits, hand):
    """Mean -log q(card) over the hand's cards (rows with a hand)."""
    logq = torch.log_softmax(logits, -1)
    h = hand.long()
    m = (h > 0).float()
    ll = torch.gather(logq, 1, h) * m
    n = m.sum(1)
    has = n > 0
    return -(ll.sum(1)[has] / n[has]).mean()


def score(q, z, deck_main, pred_main, kinds, n_cards):
    """q [N, n_cards] card distributions (col 0 unused); pred_main [N] masks (or None)."""
    hand = z["opp_hand"].astype(np.int64)
    hs = (hand > 0).sum(1)
    bucket = own_turn_bucket(z["turn"].astype(np.int64))
    q = q / np.clip(q[:, 1:].sum(1, keepdims=True), 1e-12, None)
    out = {}
    for b, name in enumerate(["t1-3", "t4-6", "t7+", "all"]):
        sel = (bucket == b) if b < 3 else np.ones(len(hand), bool)
        sel = sel & (hs > 0)
        r = {"positions": int(sel.sum())}
        if pred_main is not None:
            r["colour_acc"] = float((pred_main[sel] == deck_main[z["opp_deck"][sel]]).mean())
        qs, hh, hn = q[sel], hand[sel], hs[sel]
        lq = np.log(np.clip(np.take_along_axis(qs, hh, 1), 1e-9, None)) * (hh > 0)
        r["hand_xent"] = float((-lq.sum(1) / hn).mean())
        top5 = np.argsort(-qs[:, 1:], 1)[:, :5] + 1
        rec = [len(set(t.tolist()) & set(h[h > 0].tolist())) / len(set(h[h > 0].tolist())) for t, h in zip(top5, hh)]
        r["top5_recall"] = float(np.mean(rec))
        for k in KINDS:
            kv = kinds[k][:n_cards]
            qk = (qs * kv[None]).sum(1)
            p = 1 - (1 - qk) ** hn
            y = kv[hh].any(1) & (hh > 0).any(1)
            r[f"brier_{k}"] = float(((p - y) ** 2).mean())
            r[f"base_{k}"] = float(y.mean())
        out[name] = r
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default="mps")
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--batch", type=int, default=512)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--holdout", type=float, default=0.05, help="share of train games kept for early stopping")
    ap.add_argument("--max-train", type=int, default=0, help="cap train positions (smoke)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args()
    torch.manual_seed(a.seed)
    torch.set_num_threads(a.threads)
    rng = np.random.default_rng(a.seed)
    data = Path(a.data)
    t0 = time.time()
    tr, mtr = load_split(data / "train")
    tests = {k: load_split(data / k) for k in ("evalA", "randB") if (data / k / "meta.json").exists()}
    env = Env(sample_decks(2), batch=1)
    spec, tables = env.spec, env.cards()
    env.close()
    names = spec["names"]
    n_cards = len(names) + 1
    col = np.array(mtr["pool_colours"], np.int64)[:n_cards]
    land = np.concatenate([[False], tables["card_f"][:, 0] > 0])
    kinds = card_kinds(spec, tables)
    # decks, their main colours, and per-mask summaries of the training decks (the baselines' corpus)
    D_tr = deck_counts(mtr, names)
    main_tr = main_colours(D_tr, col, land)
    deck_col = np.bitwise_or.reduce(np.where(D_tr > 0, col[None], 0), 1)  # belief colours of each list (all cards)
    cover_mean = np.zeros((32, n_cards), np.float32)
    class_mean = np.zeros((32, n_cards), np.float32)
    for msk in range(32):
        c = (msk & ~deck_col) == 0
        cover_mean[msk] = D_tr[c].mean(0) if c.any() else D_tr.mean(0)
        k = main_tr == msk
        class_mean[msk] = D_tr[k].mean(0) if k.any() else D_tr.mean(0)
    class_freq = np.bincount(main_tr, minlength=32)
    print(f"train positions {len(tr['ntok'])}, decks {len(D_tr)}; main-colour classes used {int((class_freq > 0).sum())};"
          f" load {time.time() - t0:.0f}s", flush=True)

    def baselines(z, meta):
        seen = z["opp_seen"].astype(np.int64)
        N = len(seen)
        cnt = np.stack([(((col[seen] >> c) & 1) * (seen > 0)).sum(1) for c in range(5)], 1)
        seen_mask = np.bitwise_or.reduce(np.where(seen > 0, col[seen], 0), 1) & 31
        pred = np.zeros(N, np.int64)
        for i in range(N):
            nz = np.nonzero(cnt[i])[0]
            if len(nz) >= 2:
                top = nz[np.argsort(-cnt[i, nz], kind="stable")[:2]]
                pred[i] = (1 << top).sum()
            else:
                fits = [m for m in range(32) if class_freq[m] > 0 and (len(nz) == 0 or m >> nz[0] & 1)]
                pred[i] = max(fits, key=lambda m: class_freq[m])
        seen_cnt = np.zeros((N, n_cards), np.float32)
        np.add.at(seen_cnt, (np.repeat(np.arange(N), seen.shape[1]), seen.ravel()), 1)
        seen_cnt[:, 0] = 0
        lst = np.clip(cover_mean[seen_mask] - seen_cnt, 0, None)
        cls = np.clip(class_mean[pred] - seen_cnt, 0, None)
        lst[:, 0] = cls[:, 0] = 0
        return pred, lst + 1e-6, cls + 1e-6

    # held-back train games for early stopping
    games = np.unique(tr["game"])
    hold = set(rng.choice(games, max(1, int(len(games) * a.holdout)), replace=False).tolist())
    is_hold = np.array([g in hold for g in tr["game"]])
    tr_rows, ho_rows = np.nonzero(~is_hold)[0], np.nonzero(is_hold)[0]
    if a.max_train:
        tr_rows = tr_rows[:a.max_train]
    dev = torch.device(a.device)
    target_cls_tr = main_tr[tr["opp_deck"]]

    # --- the guesser
    g = Guesser(spec, tables, n_cards).to(dev)
    opt = torch.optim.Adam(g.parameters(), lr=a.lr)

    def run_rows(model, z, rows, train, tcls):
        tot = {"colour": 0.0, "hand": 0.0, "n": 0}
        order = rng.permutation(rows) if train else rows
        cl_out, hd_out = [], []
        for s in range(0, len(order), a.batch):
            rb = order[s:s + a.batch]
            ob = batch_tensors(z, rb, dev)
            with torch.set_grad_enabled(train):
                lc, lh = model(ob)
                yc = torch.from_numpy(tcls[rb]).to(dev)
                hand = torch.from_numpy(z["opp_hand"][rb].astype(np.int64)).to(dev)
                loss_c = nn.functional.cross_entropy(lc, yc)
                loss_h = hand_loss(lh, hand)
                if train:
                    opt.zero_grad(set_to_none=True)
                    (loss_c + loss_h).backward()
                    opt.step()
            tot["colour"] += loss_c.item() * len(rb)
            tot["hand"] += loss_h.item() * len(rb)
            tot["n"] += len(rb)
            if not train:
                cl_out.append(lc.argmax(-1).cpu().numpy())
                hd_out.append(torch.softmax(lh.float(), -1).cpu().numpy())
        res = {k: tot[k] / max(tot["n"], 1) for k in ("colour", "hand")}
        if not train:
            res["pred"] = np.concatenate(cl_out)
            res["q"] = np.concatenate(hd_out)
        return res

    best, best_state, log = 1e9, None, []
    for ep in range(a.epochs):
        g.train()
        t1 = time.time()
        r = run_rows(g, tr, tr_rows, True, target_cls_tr)
        g.eval()
        h = run_rows(g, tr, ho_rows, False, target_cls_tr)
        row = {"epoch": ep, "train_colour": r["colour"], "train_hand": r["hand"], "hold_colour": h["colour"],
               "hold_hand": h["hand"], "s": round(time.time() - t1, 1)}
        log.append(row)
        print(json.dumps(row), flush=True)
        if h["colour"] + h["hand"] < best:
            best = h["colour"] + h["hand"]
            best_state = {k: v.detach().clone() for k, v in g.state_dict().items()}
        else:
            break
    g.load_state_dict(best_state)
    g.eval()

    # --- the probe: linear outputs on the playing model's recorded summary
    probe = nn.ModuleDict({"c": nn.Linear(128, 32), "h": nn.Linear(128, n_cards)}).to(dev)
    popt = torch.optim.Adam(probe.parameters(), lr=1e-3)
    xs = torch.from_numpy(tr["summary"].astype(np.float32)).to(dev)
    yc_all = torch.from_numpy(target_cls_tr).to(dev)
    hand_all = torch.from_numpy(tr["opp_hand"].astype(np.int64)).to(dev)
    pbest, pstate = 1e9, None
    for ep in range(30):
        for s in range(0, len(tr_rows), 4096):
            rb = torch.from_numpy(rng.permutation(tr_rows)[:4096]).to(dev) if False else torch.from_numpy(tr_rows[s:s + 4096]).to(dev)
            loss = nn.functional.cross_entropy(probe["c"](xs[rb]), yc_all[rb]) + hand_loss(probe["h"](xs[rb]), hand_all[rb])
            popt.zero_grad(set_to_none=True)
            loss.backward()
            popt.step()
        with torch.no_grad():
            hb = torch.from_numpy(ho_rows).to(dev)
            hl = (nn.functional.cross_entropy(probe["c"](xs[hb]), yc_all[hb]) + hand_loss(probe["h"](xs[hb]), hand_all[hb])).item()
        if hl < pbest - 1e-4:
            pbest, pstate = hl, {k: v.detach().clone() for k, v in probe.state_dict().items()}
        else:
            break
    probe.load_state_dict(pstate)

    # --- score every method on each test set
    result = {"args": vars(a), "train_positions": int(len(tr_rows)), "hold_positions": int(len(ho_rows)),
              "guesser_log": log, "probe_hold_loss": pbest, "kind_cards": {k: int(v.sum()) for k, v in kinds.items()},
              "tests": {}}
    for name, (z, meta) in tests.items():
        D = deck_counts(meta, names)
        dmain = main_colours(D, col, land)
        rows = np.arange(len(z["ntok"]))
        gz = run_rows(g, z, rows, False, dmain[z["opp_deck"]])
        with torch.no_grad():
            xz = torch.from_numpy(z["summary"].astype(np.float32)).to(dev)
            pc = probe["c"](xz).argmax(-1).cpu().numpy()
            pq = torch.softmax(probe["h"](xz), -1).cpu().numpy()
        pred, lst, cls = baselines(z, meta)
        result["tests"][name] = {
            "positions": int(len(rows)), "decks": int(len(D)),
            "guesser": score(gz["q"], z, dmain, gz["pred"], kinds, n_cards),
            "probe": score(pq, z, dmain, pc, kinds, n_cards),
            "seen_count+class_freq": score(cls, z, dmain, pred, kinds, n_cards),
            "list": score(lst, z, dmain, None, kinds, n_cards)}
        print(name, json.dumps({m: {k: round(v, 4) for k, v in s["all"].items() if isinstance(v, float)}
                                for m, s in result["tests"][name].items() if isinstance(s, dict)}), flush=True)
    Path(a.out).write_text(json.dumps(result, indent=1))
    print(f"done in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
