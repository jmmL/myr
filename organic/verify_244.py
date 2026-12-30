"""Exp 244: check that train_a4's --chunk-backward gives the same update as the one joint backward.

  python organic/verify_244.py synthetic                       # a toy model and batch (anywhere, no Go library)
  python organic/verify_244.py real BATCH.npz --ckpt M.pt --deck-pool POOL [--devices cpu,mps] [--rows 8192]

Both modes run train_a4.update() twice from the same weights, optimizer state and random seeds, once with the joint
backward and once with --chunk-backward, and compare (1) the gradients the optimizer receives at the first minibatch
(clipped, as the optimizer sees them), (2) every minibatch's loss stats, (3) the weights after the whole update.
Pass: first-minibatch gradients agree to float rounding (max relative error per tensor <= 1e-4 on CPU, 2e-3 on MPS)
and the final weight difference is tiny next to the update itself (<= 1% of the weight change). The 219 arm C path
(--id-consist, a second card reading) is checked too. Speed only matters elsewhere; this is about the maths.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_a4  # noqa: E402  (imports env first: heavy_guard + cores on the Mac)
import torch  # noqa: E402
import torch.nn as nn  # noqa: E402
from rollout import Batch  # noqa: E402


def ns(**kw):
    d = dict(adv_norm=1, value_blend=0.0, epochs=1, minibatch=2048, len_chunks=8, clip=0.2, search_w=1.0, vf=1.0,
             ent=0.01, ref_beta=0.0, aux=0.0, aux_lib=0.0, grad_clip=1.0, target_kl=1e9, amp="none", cpu_share=0.0,
             id_consist=0.0, id_drop=0.0, look_tau=0.0, chunk_backward=False)
    d.update(kw)
    return argparse.Namespace(**d)


class Recorder:
    """Wraps opt.step: keeps the gradients of the first minibatch."""

    def __init__(self, opt, params):
        self.opt, self.params, self.first = opt, params, None
        self._step = opt.step
        opt.step = self.step

    def step(self, *a, **k):
        if self.first is None:
            self.first = [None if p.grad is None else p.grad.detach().cpu().double()
                          for p in self.params]
        return self._step(*a, **k)


def run(model0, opt_state, batch, adv, ret, args, dev, seed=0):
    model = copy.deepcopy(model0).to(dev)
    opt = torch.optim.Adam(model.parameters(), lr=3e-4, eps=1e-5)
    if opt_state is not None:
        opt.load_state_dict(opt_state)
    params = list(model.parameters())
    rec = Recorder(opt, params)
    np.random.seed(seed)
    torch.manual_seed(seed)
    st = train_a4.update(model, None, None, opt, batch, adv, ret, None, args, dev)
    w = [p.detach().cpu().double() for p in params]
    st.pop("ent_kind_raw", None)
    return rec.first, w, st


def compare(model0, a, b, w0, tol):
    (g1, w1, s1), (g2, w2, s2) = a, b
    names = [n for n, _ in model0.named_parameters()]
    worst_g, worst_name, n_g = 0.0, None, 0
    for n, x, y in zip(names, g1, g2):
        if x is None and y is None:
            continue
        if (x is None) != (y is None):
            return {"ok": False, "why": f"gradient present in one mode only: {n}"}
        scale = max(float(x.abs().max()), float(y.abs().max()), 1e-12)
        e = float((x - y).abs().max()) / scale
        n_g += 1
        if e > worst_g:
            worst_g, worst_name = e, n
    dw = max(float((x - y).abs().max()) for x, y in zip(w1, w2))
    step = max(float((x - z).abs().max()) for x, z in zip(w1, w0))
    stats = {k: (round(s1[k], 7), round(s2[k], 7)) for k in s1 if isinstance(s1[k], float)}
    stat_err = max((abs(x - y) / max(abs(x), abs(y), 1e-9) for x, y in stats.values()), default=0.0)
    ok = worst_g <= tol and dw <= 0.01 * max(step, 1e-12) and stat_err <= max(tol, 1e-4) * 10
    return {"ok": bool(ok), "grad_rel_err_max": worst_g, "grad_worst": worst_name, "grads_compared": n_g,
            "weight_diff_max": dw, "weight_step_max": step, "stat_rel_err_max": stat_err, "stats": stats}


def check(model0, batch, adv, ret, dev, tol, extra=None):
    w0 = [p.detach().cpu().double() for p in model0.parameters()]
    out = {}
    for tag, kw in (("plain", {}), ("id_consist", {"id_consist": 0.5, "id_drop": 0.3})):
        if kw and not hasattr(model0.cards, "id_keep"):
            continue
        kw = dict(kw, **(extra or {}))
        a = run(model0, None, batch, adv, ret, ns(chunk_backward=False, **kw), dev)
        b = run(model0, None, batch, adv, ret, ns(chunk_backward=True, **kw), dev)
        out[tag] = compare(model0, a, b, w0, tol)
    return out


# ---- synthetic -------------------------------------------------------------------------------------------------------
class ToyCards(nn.Module):
    def __init__(self, C=50, A=3, d=16):
        super().__init__()
        self.ids = nn.Embedding(C, d)
        self.mix = nn.Linear(d, d)
        self.ab = nn.Linear(d, A * d)
        self.A, self.d = A, d
        self.id_keep = None

    def forward(self):
        x = self.ids.weight
        if self.id_keep is not None:
            x = x * self.id_keep[:, None]
        card = torch.tanh(self.mix(x))
        return card, self.ab(card).view(-1, self.A, self.d)


class ToyModel(nn.Module):
    """Reads the same padded tensors as Model: card vectors gathered by token card id, a small attention layer, an
    option scorer and a value head. Enough to exercise _part_loss / _run_parts / update()."""

    def __init__(self, nf=5, d=16):
        super().__init__()
        self.cards = ToyCards(d=d)
        self.tok = nn.Linear(nf, d)
        self.att = nn.MultiheadAttention(d, 2, batch_first=True)
        self.opt = nn.Linear(4 + d, d)
        self.value = nn.Linear(d, 1)
        self._cards = None

    def clear_cache(self):
        self._cards = None

    def forward(self, ob, cards=None):
        card, ab = cards if cards is not None else self.cards()
        ti, tf = ob["tok_i"].long(), ob["tok_f"].float()
        B, T = ti.shape[:2]
        keep = torch.arange(T)[None].to(ti.device) < ob["ntok"][:, None]
        x = card[ti[..., 0]] + ab[ti[..., 0], ti[..., 1] % 3] + self.tok(tf)
        h, _ = self.att(x, x, x, key_padding_mask=~keep)
        s = (h * keep[..., None]).sum(1) / keep.sum(1, keepdim=True).clamp(min=1)
        O = ob["opt_i"].shape[1]
        of = torch.cat([ob["opt_f"].float(), s[:, None].expand(-1, O, -1)], -1)
        logits = (self.opt(of) * s[:, None]).sum(-1)
        om = torch.arange(O)[None].to(ti.device) < ob["nopt"][:, None]
        logits = logits.masked_fill(~om, float("-inf"))
        return logits, torch.tanh(self.value(s).squeeze(-1))


def toy_batch(n=3000, seed=1):
    r = np.random.default_rng(seed)
    ntok = r.integers(3, 40, n).astype(np.int16)
    nopt = r.integers(2, 7, n).astype(np.int16)
    T, O = int(ntok.sum()), int(nopt.sum())
    a = {"tok_f": r.normal(size=(T, 5)).astype(np.float16), "tok_i": r.integers(0, 50, (T, 2)).astype(np.int16),
         "opt_i": r.integers(0, 9, (O, 1)).astype(np.int16), "opt_f": r.normal(size=(O, 4)).astype(np.float16),
         "tgt": np.full(O, -1, np.float16), "glo_f": r.normal(size=(n, 3)).astype(np.float32),
         "glo_i": r.integers(0, 9, (n, 6)).astype(np.int16), "game": (np.arange(n) // 30).astype(np.int64),
         "seat": (np.arange(n) % 2).astype(np.int8), "ntok": ntok, "nopt": nopt,
         "act": (r.integers(0, 1 << 30, n) % nopt).astype(np.int16), "logp": -r.random(n).astype(np.float32),
         "value": r.uniform(-1, 1, n).astype(np.float32), "rec": np.full(n, 2, np.int8),
         "rootq": np.zeros(n, np.float32)}
    srch = r.random(n) < 0.2  # some search-target rows, to exercise the cross-entropy path
    a["rec"][srch] = 1
    off = np.concatenate([[0], np.cumsum(nopt.astype(np.int64))])
    for i in np.nonzero(srch)[0]:
        t = r.random(int(nopt[i]))
        a["tgt"][off[i]:off[i + 1]] = (t / t.sum()).astype(np.float16)
    res = {g: (int(r.integers(0, 2)), 0, 10) for g in np.unique(a["game"]).tolist()}
    return a, res


def synthetic():
    torch.manual_seed(0)
    model = ToyModel()
    a, res = toy_batch()
    batch = Batch(a)
    adv, ret = train_a4.gae(a, res, 0.95)
    out = check(model, batch, adv, ret, "cpu", 1e-4, extra={"minibatch": 1024, "epochs": 2})
    return {"cpu": out}


# ---- real ------------------------------------------------------------------------------------------------------------
def real(args):
    from env import Env
    from model import Model, ModelConfig
    z = np.load(args.batch)
    a = {k: z[k] for k in z.files if k != "_res"}
    res = {int(r[0]): (int(r[1]), int(r[2]), int(r[3])) for r in z["_res"]}
    if args.rows and args.rows < len(a["act"]):  # whole games only, so the returns are the real ones
        g = a["game"]
        last = np.searchsorted(np.unique(g), g[args.rows])
        keep = np.isin(g, np.unique(g)[:max(1, last)])
        b = Batch(a).select(keep)
        a = b.a
        res = {k: v for k, v in res.items() if k in set(np.unique(a["game"]).tolist())}
    batch = Batch(a)
    adv, ret = train_a4.gae(a, res, 0.95)
    pool = Path(args.deck_pool)
    prow = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    dk = [pool.parent / "decks" / f"{r[0]}.json" for r in prow if r[1] == "train"][:2]
    probe = Env(dk, batch=1)
    spec, tables = probe.spec, probe.cards()
    probe.close()
    ck = torch.load(args.ckpt, map_location="cpu", weights_only=False)
    model = Model(spec, tables, ModelConfig(**ck["cfg"]))
    model.load_state_dict(ck["state"])
    out = {"rows": batch.n}
    for dev in args.devices.split(","):
        tol = 1e-4 if dev == "cpu" else 2e-3
        out[dev] = check(model, batch, adv, ret, dev, tol, extra={"minibatch": 2048, "len_chunks": 8, "vf": 1.0})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["synthetic", "real"])
    ap.add_argument("batch", nargs="?")
    ap.add_argument("--ckpt")
    ap.add_argument("--deck-pool")
    ap.add_argument("--devices", default="cpu")
    ap.add_argument("--rows", type=int, default=8192)
    ap.add_argument("--out")
    args = ap.parse_args()
    out = synthetic() if args.mode == "synthetic" else real(args)
    oks = [r["ok"] for dv in out.values() if isinstance(dv, dict) for r in dv.values()]
    out["pass"] = bool(oks) and all(oks)
    s = json.dumps(out, indent=1, default=float)
    print(s, flush=True)
    if args.out:
        Path(args.out).write_text(s + "\n")
    sys.exit(0 if out["pass"] else 1)


if __name__ == "__main__":
    main()
