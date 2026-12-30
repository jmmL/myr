"""Exp 312: widen a network (64 -> 128) so that it plays as before and its new units can learn different things.

  python organic/widen_312.py SRC.pt OUT.pt [--d 128] [--ff 256] [--seed 31201] [--positions 1024]     # heads keep their size
  ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 python organic/widen_312.py J2.pt OUT.pt      # the MH3 format (card_x, player counters)
  python organic/widen_312.py units NET.pt --batch B.npz [--old 64]     # what the added units hold that the old ones do not

grow.py (exp 083, 183) copied every number, and the copies got the same gradient, so they stayed nearly identical: the
trained 083 network was still about 64 wide. Here nothing is copied. Three kinds of new entry:
  hidden units (feed-forward, attention heads, the hidden layers of every mlp, option vectors): independent random input
    weights, and the old part reads them with weight zero. They hold new features from the start.
  the residual stream (tokens and summary): each new unit starts equal to the mean of the old ones. That is the one value a
    layer norm turns into zero without moving the old units, apart from a constant sqrt(2), which its scale takes back.
  readers of the stream: random weights for the new units, different for every reader, so each new unit gets its own
    gradient from the first step. Readers that see the stream before a layer norm have weights that sum to zero.
One step is not exact: the tokens enter the trunk straight from a layer norm, whose old half has a small mean of its own. The
play that comes out differs from the source's by far less than one training update changes it, and the tool checks that.
Adam's averages: old entries keep theirs (a7's, as exp 206 started); new ones start at 0 with the tensor's mean square, so
their first steps are not inflated.
Refuses to write a network that differs from its source.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import Model, ModelConfig, save, to_tensors  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
KEYS = ("tok_f", "tok_i", "ntok", "glo_f", "glo_i", "opt_i", "opt_f", "nopt")

# embeddings and linear layers that write to the residual stream
STREAM = ("zone", "ctrl", "stack_kind", "tok_lin", "ptr_att", "ptr_blk", "ptr_tgt", "glo_lin", "decision", "choice", "step",
          "tgt_slot", "cards.ab_mlp.2", "cards.card_mlp.2")
RAW = ("ptr_att", "ptr_blk", "ptr_tgt", "opt_ab")   # linear layers that read stream vectors before a layer norm
SMALL = ("cards.op", "cards.ref", "cards.vkind", "cards.ictrl", "cards.ins_lin", "cards.ins_mlp",   # width d_ins: unchanged
         "cards.fx_pred", "cards.fx_sub", "cards.fx_nsub", "cards.fx_owner", "cards.fx_word", "cards.fx_lin", "cards.fx_mlp", "cards.fx_ins")


def is_stream(mod):
    return mod in STREAM or mod.startswith("trunk.") and mod.endswith((".out_proj", ".linear2"))


def reads_stream(mod):
    """Layers whose input's new half is silent at the start; every other layer reads new hidden units, at weight zero."""
    return mod in RAW or mod in ("opt_src", "opt_tgt", "value.0") or mod.startswith("trunk.") and mod.endswith((".linear1", ".in_proj"))


def places(n_old, n_new, block_old, block_new):
    """Where the old entries of an axis go: it is a row of blocks (such as q, k, v), and each block grows at its end."""
    if n_old == n_new:
        return torch.arange(n_old)
    assert n_old % block_old == 0 and n_old // block_old * block_new == n_new, (n_old, n_new, block_old, block_new)
    i = torch.arange(n_old)
    return i // block_old * block_new + i % block_old


def tensor_places(name, old, new, c0, c1):
    ff = ".linear1." in name or ".linear2.weight" in name
    out = []
    for ax, (a, b) in enumerate(zip(old.shape, new.shape)):
        is_ff = ff and ax == (1 if ".linear2." in name else 0)
        out.append(places(a, b, c0.ff if is_ff else c0.d, c1.ff if is_ff else c1.d))
    return out


def widen(src: Model, cfg: ModelConfig, spec, tables, seed=31201) -> Model:
    c0 = src.cfg
    assert cfg.d > c0.d and cfg.ff >= c0.ff and cfg.layers == c0.layers and cfg.d_ins == c0.d_ins
    assert cfg.heads * c0.d == c0.heads * cfg.d, "each head keeps its size"
    for k in ("incoming_targets", "own_deck", "opt_layers", "inputs3"):
        assert not getattr(c0, k), f"{k}: not written"
    torch.manual_seed(seed)
    dst = Model(spec, tables, cfg)
    old, new = src.state_dict(), dst.state_dict()
    shrink = math.sqrt(c0.d / cfg.d)
    for name, fresh in new.items():
        o = old[name].cpu()
        if o.shape == fresh.shape:
            new[name] = o.clone()
            continue
        mod = name.replace("in_proj_weight", "in_proj.weight").replace("in_proj_bias", "in_proj.bias").rsplit(".", 1)[0]
        assert not mod.startswith(SMALL), name
        at = tensor_places(name, o, fresh, c0, cfg)
        w = fresh.clone()
        if "norm" in mod:
            w[:] = float(o.mean()) * shrink if name.endswith("weight") else 0.0
            w[at[0]] = o * shrink if name.endswith("weight") else o
            if name == "tok_norm.bias":  # its output goes straight into the stream, with the new half at 0: centre the old half
                w[at[0]] -= o.mean()     # the later norms remove a constant anyway, so the source would play the same
        elif name == "none":     # read after the last norm only, where the new half is zero
            w[:] = 0.0
            w[at[0]] = o
        elif isinstance(dict(dst.named_modules()).get(mod), nn.Embedding):
            w[:, at[1]] = o
            if is_stream(mod):
                keep = torch.zeros(w.shape[1], dtype=torch.bool)
                keep[at[1]] = True
                w[:, ~keep] = o.mean(1, keepdim=True)
        elif w.dim() == 1:       # biases
            keep = torch.zeros(len(w), dtype=torch.bool)
            keep[at[0]] = True
            w[at[0]] = o
            if is_stream(mod):
                w[~keep] = o.mean()
        else:                    # a linear layer [out, in]
            rows = torch.zeros(w.shape[0], dtype=torch.bool)
            rows[at[0]] = True
            cols = torch.zeros(w.shape[1], dtype=torch.bool)
            cols[at[1]] = True
            part = w[rows]
            if reads_stream(mod):
                v = part[:, ~cols]
                if mod in RAW:
                    v = v - v.mean(1, keepdim=True)
                part[:, ~cols] = v
            else:
                part[:, ~cols] = 0.0
            if mod == "score.0":   # [option vector, summary]: the option half is hidden units, the summary half the stream
                late = (~cols) & (torch.arange(len(cols)) >= cfg.d)
                part[:, late] = fresh[rows][:, late]
            part[:, at[1]] = o
            w[rows] = part
            if is_stream(mod):
                w[~rows] = part.mean(0)
        new[name] = w
    dst.load_state_dict(new)
    return dst


def widen_opt(sd: dict, src: Model, dst: Model) -> dict:
    """Adam's state: old entries keep theirs; new ones get no momentum and the tensor's mean square."""
    names = [n for n, _ in src.named_parameters()]
    assert names == [n for n, _ in dst.named_parameters()] and len(sd["param_groups"]) == 1
    old = dict(src.named_parameters())
    out = {}
    for i, (n, p) in enumerate(dst.named_parameters()):
        if i not in sd["state"]:   # never trained yet (exp 347's code vectors after a conversion): Adam starts it by itself
            continue
        s = sd["state"][i]
        at = torch.meshgrid(*tensor_places(n, old[n], p, src.cfg, dst.cfg), indexing="ij")
        m, v = torch.zeros(p.shape), torch.full(p.shape, float(s["exp_avg_sq"].mean()))
        m[at], v[at] = s["exp_avg"].cpu().float(), s["exp_avg_sq"].cpu().float()
        out[i] = {"step": s["step"].clone(), "exp_avg": m, "exp_avg_sq": v}
    return {"state": out, "param_groups": copy.deepcopy(sd["param_groups"])}


@torch.no_grad()
def same_play(a: Model, b: Model, o: dict) -> dict:
    n = len(o["ntok"])
    t = to_tensors(o, np.arange(n), "cpu", tmax=o["tok_i"].shape[1], omax=o["opt_i"].shape[1])
    out = []
    for m in (a, b):
        for train in (False, True):     # the acting path and the training path
            m.train(train)
            m.clear_cache()
            l, v = m(t)
            out.append((torch.nan_to_num(l, neginf=-1e4), v))
    ref = out[0]
    real = torch.arange(t["opt_i"].shape[1])[None] < t["nopt"][:, None]
    lp = [torch.log_softmax(x[0].masked_fill(~real, -1e9), 1) for x in out]
    many = t["nopt"] > 1     # only positions with a choice
    kl = max(float(((lp[0].exp() * (lp[0] - x)).sum(1))[many].mean()) for x in lp[1:])
    return {"positions": n, "with_a_choice": int(many.sum()), "kl": kl, "max_logit_diff": max(float((x[0] - ref[0]).abs().max()) for x in out[1:]),
            "max_value_diff": max(float((x[1] - ref[1]).abs().max()) for x in out[1:]),
            "same_top_option": min(float((x[0].argmax(1) == ref[0].argmax(1)).float().mean()) for x in out[2:])}


@torch.no_grad()
def units(m: Model, o: dict, old=64) -> dict:
    """For each layer, over the tokens of o (Batch.tensors): the share of the units' variance that the added units hold, and the part of the
    added units' variance that no linear mix of the old ones gives (a copy or a rotated copy: 0; unrelated: 1)."""
    m.eval()
    m.clear_cache()
    seen, hooks = {}, []

    def watch(name, mod):
        hooks.append(mod.register_forward_hook(lambda _m, _i, out: seen.__setitem__(name, out)))
    # eval() may take PyTorch's fused path, which skips hooks inside a layer: use the written-out training path
    m.train()
    watch("stream after the input", m.tok_norm)
    for i, l in enumerate(m.trunk.layers):
        watch(f"layer {i + 1} feed-forward input", l.norm2)
    watch("stream after the trunk", m.out_norm)
    n = len(o["ntok"])
    m(o)
    for h in hooks:
        h.remove()
    T = o["tok_i"].shape[1]
    real = torch.arange(T)[None] < o["ntok"][:, None]
    res = {}
    for k, h in seen.items():
        mask = real if h.shape[1] == T else torch.cat([torch.ones(n, 1, dtype=torch.bool), real], 1)
        x = h[mask].double()
        x = x - x.mean(0)
        a, b = x[:, :old], x[:, old:]
        fit, test = slice(0, len(x) // 2), slice(len(x) // 2, None)
        g = a[fit].T @ a[fit]
        w = torch.linalg.solve(g + 1e-6 * g.trace() / old * torch.eye(old, dtype=g.dtype), a[fit].T @ b[fit])
        ev = torch.linalg.eigvalsh(x.T @ x).clamp(min=0)
        res[k] = {"share": round(float(b.var(0).sum() / x.var(0).sum()), 4),
                  "new_information": round(float(((b[test] - a[test] @ w) ** 2).sum() / (b[test] ** 2).sum().clamp(min=1e-12)), 4),
                  "effective_width": round(float(ev.sum() ** 2 / (ev ** 2).sum()), 1)}
    return res


def verdict(sets):
    """The rule for the wide network against 301's at the same number of updates (report, section 2), in points of match score.
    sets: {set: (score, 95% half-width)}; every set counts the same."""
    d = 100 * sum(x - 0.5 for x, _ in sets.values()) / len(sets)
    e = 100 * math.sqrt(sum(c * c for _, c in sets.values())) / len(sets)
    reading = ("climbs faster" if d >= 1.0 and d - e > 0.5 else "broken" if d + e < -1.0 else
               "clearly behind" if d + e < 0 else "no clear lead")
    return {"lead": round(d, 2), "low": round(d - e, 2), "high": round(d + e, 2), "reading": reading}


def rows_of(batch, n):
    from rollout import Batch
    z = np.load(batch)
    b = Batch({k: z[k] for k in z.files if k != "_res"})
    return b.tensors(np.sort(np.random.default_rng(1).choice(b.n, min(n, b.n), replace=False)), "cpu")


def env():
    """Decks to make positions from: Foundations, or MH3 when the MH3 format is on (ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1)."""
    import os
    from env import Env
    pool = ROOT / f"draft-zero/data/gorge{'-mh3' if 'mh3' in os.environ.get('ORGANIC_SET', '') else ''}/pool.tsv"
    d = [pool.parent / "decks" / (r.split("\t")[0] + ".json") for r in pool.read_text().splitlines()[1:65]]
    return Env(d, batch=32, seed=3)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", help="the network to widen, or the word units")
    ap.add_argument("out", help="the file to write, or the network to look at")
    ap.add_argument("--d", type=int, default=128)
    ap.add_argument("--ff", type=int, default=0, help="default: grown as much as the width")
    ap.add_argument("--seed", type=int, default=31201)
    ap.add_argument("--positions", type=int, default=1024)
    ap.add_argument("--batch", help="units: rows from bench_train.py collect")
    ap.add_argument("--old", type=int, default=64)
    a = ap.parse_args()
    from export_go import export
    e = env()
    load = lambda p: torch.load(p, map_location="cpu", weights_only=False)
    if a.src == "units":
        ck = load(a.out)
        m = Model(e.spec, e.cards(), ModelConfig(**ck["cfg"]))
        m.load_state_dict(ck["state"])
        return print(json.dumps(units(m, rows_of(a.batch, a.positions), a.old), indent=1))
    from grow import sample_obs
    ck = load(a.src)
    src = Model(e.spec, e.cards(), ModelConfig(**ck["cfg"]))
    src.load_state_dict(ck["state"])
    c0 = src.cfg
    if a.d <= c0.d or a.d * c0.heads % c0.d or a.d * c0.ff % c0.d:
        ap.error(f"--d {a.d}: more than {c0.d}, and a whole number of heads of {c0.d // c0.heads}")
    dst = widen(src, ModelConfig(**dict(ck["cfg"], d=a.d, heads=c0.heads * a.d // c0.d, ff=a.ff or c0.ff * a.d // c0.d)), e.spec, e.cards(), a.seed)
    rep = {"weights": [sum(p.numel() for p in m.parameters()) for m in (src, dst)], **same_play(src, dst, sample_obs(e, a.positions))}
    print(json.dumps(rep), flush=True)
    if rep["kl"] > 1e-4 or rep["max_value_diff"] > 0.05 or rep["same_top_option"] < 0.99:   # one update moves kl by 0.004
        sys.exit("the wide network does not play like its source")
    extra = {"widened_from": a.src, "seed": a.seed}
    if (ck.get("extra") or {}).get("opt"):
        extra["opt"] = widen_opt(ck["extra"]["opt"], src, dst)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    dst.eval()
    dst.clear_cache()
    save(dst, out, extra)
    export(dst, out.with_suffix(".orgw"))
    out.with_suffix(".json").write_text(json.dumps(rep, indent=1) + "\n")


if __name__ == "__main__":
    main()
