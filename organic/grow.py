"""Grow an organic model to a bigger size that starts out computing the same function (exp 083).

  python organic/grow.py SRC.pt OUT.pt [--d 128] [--layers 4] [--heads 8] [--ff 512] [--parity 256]

How (so training continues from the parent's play instead of from scratch):
  - width d -> k*d: every d-sized vector x becomes [x, x, ...] (k copies). Embeddings and biases are copied; a weight
    that reads a widened vector is copied and divided by k (both copies feed it, so the sum is unchanged); LayerNorm
    of [x, x] equals [LN(x), LN(x)], so its scale and shift are copied. Attention keeps the per-head size (heads are
    multiplied by k, so heads k..: copies of the old ones) and the scores are unchanged.
  - feed-forward width ff -> FF: the old units keep their weights; new units get fresh input weights and zero output
    weights (they add nothing until trained).
  - layers L -> L': the new layers come after the old ones with zero output weights (attention out and feed-forward
    out), so each starts as a pass-through.
The copies stop being identical once training starts (new units and layers read them with different weights).
Adam's state is carried by the same index map (new entries start at zero), so the first updates are not a cold start.
Prints the largest logit / value difference against SRC on sampled positions (should be ~1e-5) and writes OUT.orgw.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env  # noqa: E402
from model import Model, ModelConfig, to_tensors  # noqa: E402
from export_go import export  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def axis_map(name: str, axis: int, old: int, new: int, d0: int, d1: int, linear_in: bool):
    """Index into the old axis for each new position (-1: no old entry), and the divisor for read-side copies."""
    if old == new:
        return np.arange(new), 1.0
    k = d1 // d0
    is_ff = (".linear1.weight" in name and axis == 0) or (".linear1.bias" in name) or \
            (".linear2.weight" in name and axis == 1)
    if is_ff:  # old units first, new units after
        idx = np.full(new, -1)
        idx[:old] = np.arange(old)
        return idx, 1.0
    parts = old // d0
    assert old == parts * d0 and new == parts * d1, (name, axis, old, new)
    j = np.arange(new)
    idx = (j // d1) * d0 + (j % d1) % d0          # [a, b] -> [a, a, b, b] for concatenated d-vectors
    return idx, (float(k) if linear_in else 1.0)


def grow_tensor(name, old: torch.Tensor, fresh: torch.Tensor, d0, d1, linear_w: bool, zero_fresh=False):
    """Map old into fresh's shape; entries with no old counterpart keep fresh's values (or zero)."""
    out = torch.zeros_like(fresh) if zero_fresh else fresh.clone()
    idxs, div = [], 1.0
    for ax in range(old.dim()):
        idx, k = axis_map(name, ax, old.shape[ax], fresh.shape[ax], d0, d1, linear_in=(linear_w and ax == 1))
        idxs.append(idx)
        div *= k
    valid = [ix >= 0 for ix in idxs]
    src = old
    for ax, ix in enumerate(idxs):
        src = src.index_select(ax, torch.from_numpy(np.where(ix >= 0, ix, 0)))
    mask = torch.ones(fresh.shape, dtype=torch.bool)
    for ax, v in enumerate(valid):
        shape = [1] * fresh.dim()
        shape[ax] = -1
        mask = mask & torch.from_numpy(v).view(shape)
    return torch.where(mask, src / div, out)


def grow(src: Model, cfg: ModelConfig, spec, tables, seed=83) -> tuple[Model, dict]:
    torch.manual_seed(seed)
    c0 = src.cfg
    assert cfg.d % c0.d == 0 and cfg.heads * c0.d == c0.heads * cfg.d, "keep the per-head size: heads x k with d x k"
    assert cfg.layers >= c0.layers and cfg.ff >= c0.ff and cfg.d_ins == c0.d_ins and cfg.card_ids == c0.card_ids
    dst = Model(spec, tables, cfg)
    linear_w = {f"{n}.weight" for n, m in dst.named_modules() if isinstance(m, nn.Linear)}
    linear_w |= {n for n in dict(dst.named_parameters()) if n.endswith("in_proj_weight")}
    old = src.state_dict()
    new = dst.state_dict()
    maps = {}
    for name, fresh in new.items():
        if name in old:
            new[name] = grow_tensor(name, old[name].cpu(), fresh, c0.d, cfg.d, name in linear_w)
            if name.endswith("linear2.weight"):  # new feed-forward units write nothing until trained
                new[name][:, old[name].shape[1]:] = 0.0
            maps[name] = name
        elif name.startswith("trunk.layers."):  # a new layer: pass-through until trained
            if name.endswith(("out_proj.weight", "out_proj.bias", "linear2.weight", "linear2.bias")):
                new[name] = torch.zeros_like(fresh)
        else:
            raise KeyError(name)
    dst.load_state_dict(new)
    return dst, maps


def grow_opt(opt_sd: dict, src: Model, dst: Model, maps: dict, d0, d1) -> dict:
    """Adam state for dst's parameters (param order = named_parameters order), via the same index map."""
    sn = [n for n, _ in src.named_parameters()]
    dn = [(n, p) for n, p in dst.named_parameters()]
    linear_w = {f"{n}.weight" for n, m in dst.named_modules() if isinstance(m, nn.Linear)}
    linear_w |= {n for n, _ in dn if n.endswith("in_proj_weight")}
    any_step = next(iter(opt_sd["state"].values()))["step"]
    state = {}
    for i, (n, p) in enumerate(dn):
        s = {"step": any_step.clone()}
        if n in maps:
            o = opt_sd["state"][sn.index(n)]
            for k in ("exp_avg", "exp_avg_sq"):
                # same entries as the parameter, no division (Adam's step does not depend on the gradient's scale)
                s[k] = grow_tensor(n, o[k].cpu(), torch.zeros_like(p), d0, d1, linear_w=False, zero_fresh=True)
        else:
            s["exp_avg"], s["exp_avg_sq"] = torch.zeros_like(p), torch.zeros_like(p)
        state[i] = s
    groups = [dict(opt_sd["param_groups"][0], params=list(range(len(dn))))]
    return {"state": state, "param_groups": groups}


def sample_obs(env: Env, n: int, seed=5) -> dict:
    rng = np.random.default_rng(seed)
    obs = env.reset()
    rows = {k: [] for k in ("tok_f", "tok_i", "ntok", "glo_f", "glo_i", "opt_i", "opt_f", "nopt")}
    while len(rows["ntok"]) < n:
        idx = np.nonzero(obs["active"])[0]
        take = idx[rng.random(len(idx)) < 0.1]
        for k in rows:
            rows[k].extend(np.array(obs[k][take]))
        acts = np.zeros(env.B, np.int32)
        acts[idx] = rng.integers(0, np.maximum(obs["nopt"][idx], 1))
        obs = env.step(acts)
    return {k: np.stack(v[:n]) for k, v in rows.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--d", type=int, default=128)
    ap.add_argument("--layers", type=int, default=4)
    ap.add_argument("--heads", type=int, default=8)
    ap.add_argument("--ff", type=int, default=512)
    ap.add_argument("--parity", type=int, default=256, help="sampled positions for the same-function check")
    ap.add_argument("--seed", type=int, default=83)
    a = ap.parse_args()

    pool = ROOT / "draft-zero/data/gorge/pool.tsv"
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    decks = [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == "eval"][:64]
    env = Env(decks, batch=32, seed=3)
    spec, tables = env.spec, env.cards()
    ck = torch.load(a.src, map_location="cpu", weights_only=False)
    src = Model(spec, tables, ModelConfig(**ck["cfg"]))
    src.load_state_dict(ck["state"])
    cfg = ModelConfig(**dict(ck["cfg"], d=a.d, layers=a.layers, heads=a.heads, ff=a.ff))
    dst, maps = grow(src, cfg, spec, tables, a.seed)

    o = sample_obs(env, a.parity)
    t = to_tensors(o, np.arange(a.parity), "cpu", tmax=o["tok_i"].shape[1], omax=o["opt_i"].shape[1])
    res = {}
    with torch.no_grad():
        for tag, m in (("src", src), ("dst", dst)):
            m.eval()
            m.set_cache()
            lg, v = m(t)
            res[tag] = (torch.nan_to_num(lg, neginf=0.0), v)
        dst.train()  # the training path (plain-matrix attention) must agree too
        lg_t, v_t = dst(t)
    fin = torch.isfinite(res["src"][0]) & (res["src"][0] != 0)
    dl = (res["src"][0] - res["dst"][0]).abs().max().item()
    dv = (res["src"][1] - res["dst"][1]).abs().max().item()
    dlt = (res["src"][0] - torch.nan_to_num(lg_t, neginf=0.0)).abs().max().item()
    same_top = (res["src"][0].masked_fill(~fin, -1e9).argmax(1) == res["dst"][0].masked_fill(~fin, -1e9).argmax(1))
    n_src = sum(p.numel() for p in src.parameters())
    n_dst = sum(p.numel() for p in dst.parameters())
    report = {"src": a.src, "cfg": asdict(cfg), "params": [n_src, n_dst], "positions": a.parity,
              "max_logit_diff": dl, "max_value_diff": dv, "max_logit_diff_train_path": dlt,
              "same_top_option": float(same_top.float().mean())}
    print(json.dumps(report))
    assert dl < 1e-3 and dv < 1e-3 and dlt < 1e-3, "grown model does not match its parent"

    extra = {"grown_from": a.src, "games": ck.get("extra", {}).get("games", 0)}
    if ck.get("extra", {}).get("opt"):
        extra["opt"] = grow_opt(ck["extra"]["opt"], src, dst, maps, src.cfg.d, cfg.d)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    dst.clear_cache()
    save_cfg = {k: v for k, v in asdict(cfg).items() if cfg.opt_layers or k not in ("opt_layers", "opt_heads", "opt_ff")}
    torch.save({"cfg": save_cfg, "state": dst.state_dict(), "extra": extra}, out)  # exp 208: as model.save
    export(dst, out.with_suffix(".orgw"))
    (out.with_suffix(".grow.json")).write_text(json.dumps(report, indent=1) + "\n")
    env.close()


if __name__ == "__main__":
    main()
