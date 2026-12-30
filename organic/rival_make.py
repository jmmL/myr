#!/usr/bin/env python3
"""Makes a rival at (nearly) full strength that differs from a network in one habit, and its control, in which as much is changed at random.

  rival_make.py OUT --base NET.pt --positions TRAIN.npz [...] --check HELD.npz [...] --habit guard [--control] [--steps 1500] [--device cuda]

A copy of the network learns its own odds back, except that in the habit's situations the odds of the plays the rule avoids (habits.py) go to the
other options, in proportion; its win chances stay the network's. OUT.orgw plays as any other frozen opponent does (train_a4.py --pool-paths).
--control: the same with other plays instead: the engine's same kind of play (attacks for a habit about attacks), but of a random set of cards,
chosen so that about the same odds move. A rival that teaches the learner something must beat its control at that, not just be different.
OUT.json: how much of the habit is left on the held-out positions (--check, games it wasn't made from) and how far the rest moved.
Habits of habits.HELD_OUT are for judging only: their hash goes into rivals/held_out.json, and the trainer refuses that file as an opponent.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import habits as H  # noqa: E402

LEFT, REST = 0.25, 0.02     # at most this share of the habit's odds left, and at most this mean change (KL) in all other positions


class Data:
    def __init__(self, files, card_f):
        self.batch, _, self.metas = H.load_positions(files)
        self.card_f = card_f

    def chunks(self, size=2048):
        for i in range(0, self.batch.n, size):
            rows = np.arange(i, min(i + size, self.batch.n))
            yield rows, H.Seen(self.batch.tensors_host(rows), self.card_f)

    def flat(self, rule):
        """rule over all positions: for every option as stored, may it be played no more?"""
        return np.concatenate([H.avoid(rule, s)[s.opt] for _, s in self.chunks()])


def row_of(batch):
    return np.repeat(np.arange(batch.n), batch.a["nopt"].astype(int))


def move(odds, avoid, row, n):
    """The odds with the avoided options' share given to the row's others; and that share."""
    gone = np.bincount(row, weights=odds * avoid, minlength=n)
    new = np.where(avoid, 0.0, odds / np.maximum(1 - gone, 1e-9)[row])
    # what a rule leaves may have had no odds at all: then all of them alike
    lost = (gone > 1 - 1e-6)[row] & ~avoid
    new[lost] = (1 / np.maximum(np.bincount(row, weights=~avoid, minlength=n), 1))[row][lost]
    return new.astype(np.float32), gone


def like_at_random(data, odds, avoid, seed):
    """A rule that avoids the same kinds of play, but from a random set of cards, moving about as much of the odds as `avoid` does."""
    b = data.batch
    row = row_of(b)
    kinds = np.unique(b.a["opt_i"][avoid, 0])
    kinds = kinds[(kinds != H.PASS) & (kinds != H.DONE)]
    if not len(kinds):
        kinds = np.unique(b.a["opt_i"][np.isin(row, np.unique(row[avoid])), 0])
        kinds = kinds[(kinds != H.PASS) & (kinds != H.DONE)]
    want = float((odds * avoid).sum())
    source = np.concatenate([s.source_card[s.opt] for _, s in data.chunks()])
    each = np.bincount(source, weights=odds * np.isin(b.a["opt_i"][:, 0], kinds) * (source > 0))
    order = np.random.default_rng(seed).permutation(np.flatnonzero(each > 0))
    total = np.cumsum(each[order])
    if not len(total) or total[-1] < want:
        raise SystemExit("[rival] no random set of cards moves as much as this habit does")
    k = int(np.abs(total - want).argmin()) + 1
    cards = np.sort(order[:k])
    return (lambda s: np.isin(s.act, kinds) & np.isin(s.source_card, cards)), {"cards": cards.tolist(), "kinds": kinds.tolist(), "moves": float(total[k - 1]), "wanted": want}


def left(model_odds, odds, avoid, row, n):
    """How much of the habit is left, and the mean change (KL from the base) over the positions the rule doesn't touch."""
    touched = np.bincount(row, weights=avoid, minlength=n) > 0
    kl = np.bincount(row, weights=odds * (np.log(odds + 1e-9) - np.log(model_odds + 1e-9)), minlength=n)
    was = float((odds * avoid).sum())
    return {"positions": int(touched.sum()), "odds before": round(was / max(touched.sum(), 1), 4), "odds after": round(float((model_odds * avoid).sum()) / max(touched.sum(), 1), 4),
            "share left": round(float((model_odds * avoid).sum()) / max(was, 1e-9), 4), "change elsewhere (KL)": round(float(kl[~touched].mean()), 5)}


def fit(model, data, target, value, touched, a):
    """A quarter of every step's rows are from the habit's situations: they are few."""
    import torch
    b = data.batch
    opt = torch.optim.Adam(model.parameters(), lr=a.lr, eps=1e-5)
    r = np.random.default_rng(a.seed)
    hit, rest = np.flatnonzero(touched), np.flatnonzero(~touched)
    model.train()
    for step in range(a.steps):
        for g in opt.param_groups:
            g["lr"] = a.lr * min(1, (step + 1) / 50) * max(0.05, 1 - step / a.steps)
        some = min(a.rows // 4, 4 * len(hit))
        rows = np.sort(np.concatenate([r.choice(hit, some), r.choice(rest, a.rows - some)]))
        ob = b.tensors(rows, a.device)
        logits, v = model(ob)
        t = torch.from_numpy(H.pad(target, b, rows, logits.shape[1])).to(a.device)
        logp = logits.float().log_softmax(-1).clamp(min=-30)
        ce = -(t * logp).sum(-1).mean()
        loss = ce + ((v.float().reshape(-1) + 1) / 2 - torch.from_numpy(value[rows]).to(a.device)).square().mean() * 4
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        if step % 100 == 0 or step == a.steps - 1:
            print(f"[rival] step {step}: {loss.item():.4f}", flush=True)
    return model.eval()


def list_held_out(name, file, path=None):
    path = path or HERE / "rivals/held_out.json"
    had = json.loads(path.read_text())
    had["rivals"] = [x for x in had["rivals"] if x["name"] != name] + [{"name": name, "sha256": H.sha(file)}]
    path.write_text(json.dumps(had, indent=1) + "\n")


def main():
    import env  # noqa: F401 - first: cores.py may restart this script to set the thread variables
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--base", required=True)
    ap.add_argument("--positions", nargs="+", required=True)
    ap.add_argument("--check", nargs="+", required=True)
    ap.add_argument("--habit", required=True, help=" ".join([*H.TRAIN, *H.HELD_OUT]) + "; or two of them, as all_in+never_block")
    ap.add_argument("--plant", action="store_true", help="a learner with a weakness planted on purpose, for a test of the method: not a judge, whatever the habit")
    ap.add_argument("--control", action="store_true")
    ap.add_argument("--steps", type=int, default=1500)
    ap.add_argument("--rows", type=int, default=1024)
    ap.add_argument("--lr", type=float, default=1.5e-4)
    ap.add_argument("--seed", type=int, default=356)
    ap.add_argument("--device", default="cpu")
    a = ap.parse_args()
    every = {**H.TRAIN, **H.HELD_OUT}
    if set(a.habit.split("+")) - set(every) or (a.plant and a.control):
        ap.error(f"--habit is one of {', '.join(every)}; and a planted weakness has no control")
    judge = not a.plant and not a.control and bool(set(a.habit.split("+")) & set(H.HELD_OUT))
    import torch
    import card_rows
    from export_go import export
    from model import load, save
    torch.manual_seed(a.seed)
    torch.set_num_threads(int(os.environ.get("CORES") or os.cpu_count()))
    probe = card_rows.probe()
    cards = probe.cards()
    model = load(a.base, probe.spec, cards, a.device).eval()
    made, held = Data(a.positions, cards["card_f"]), Data(a.check, cards["card_f"])
    if {(m["pool"], m["seed"]) for m in made.metas} & {(m["pool"], m["seed"]) for m in held.metas}:
        ap.error("--check has positions of --positions")
    parts = [every[h] for h in a.habit.split("+")]
    rule = parts[0] if len(parts) == 1 else lambda s: np.any([f(s) for f in parts], 0)
    avoid = made.flat(rule)
    odds, value = H.answers(model, made.batch)
    info = {}
    if a.control:
        rule, info = like_at_random(made, odds, avoid, a.seed)
        avoid = made.flat(rule)
    row = row_of(made.batch)
    target, gone = move(odds, avoid, row, made.batch.n)
    touched = np.bincount(row, weights=avoid, minlength=made.batch.n) > 0
    if touched.sum() < 50:
        raise SystemExit(f"[rival] only {touched.sum()} positions have {a.habit}'s situation: more games")
    odds2, _ = H.answers(model, held.batch)
    model = fit(model, made, target, value, touched, a)
    after, _ = H.answers(model, held.batch)
    got = left(after, odds2, held.flat(rule), row_of(held.batch), held.batch.n)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    pt, go = out.with_suffix(".pt"), out.with_suffix(".orgw")
    save(model, pt, {"rival": a.habit, "control": a.control})
    export(model, go)
    ok = got["share left"] <= LEFT and got["change elsewhere (KL)"] <= REST
    report = {"habit": a.habit, "what": " ".join(f.__doc__ for f in parts) if not a.control else f"control for {a.habit}", "control": info or None, "base": H.sha(a.base), "sha256": H.sha(go), "made from": made.metas, "positions touched": int(touched.sum()),
              "held out": got, "marks": {"share left": LEFT, "change elsewhere (KL)": REST}, "ok": ok, "steps": a.steps, "for judging only": judge}
    out.with_suffix(".json").write_text(json.dumps(report, indent=1))
    if judge:
        list_held_out(out.name, go)
    print("[rival]", json.dumps({k: report[k] for k in ("habit", "held out", "ok", "positions touched")}), flush=True)
    os._exit(0 if ok else 1)


if __name__ == "__main__":
    main()
