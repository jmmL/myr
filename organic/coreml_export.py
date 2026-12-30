"""Exp 073: a3 through Core ML (Neural Engine) vs PyTorch and Go/Accelerate. Speed and parity only.

Step 1, in the main venv (needs the engine library):
  draft-zero/.venv/bin/python organic/coreml_export.py dump --out organic/runs/073-ane
    a3 self-play on eval-split decks; saves 2,048 real positions (one in 8 decisions) with their options, a3's
    PyTorch outputs, the spec and the card tables.
Step 2, in organic/.venv-coreml (coremltools):
  organic/.venv-coreml/bin/python organic/coreml_export.py convert --out organic/runs/073-ane
    builds a3 from the dump, converts a dense, fixed-shape copy of its forward pass (card tables baked in as
    constants; padding masked with -1e4 instead of -inf), checks parity on the 2,048 positions, and times
    microseconds per position at batch 1, 16 and 128 on Core ML (CPU only, CPU + GPU, CPU + Neural Engine) and
    PyTorch (CPU, MPS).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import Model, ModelConfig, to_tensors  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
A3 = ROOT / "organic/runs/055-wide/final.pt"
T, O = 96, 32  # fixed shapes for Core ML: tokens (env max 96), options (positions with more are skipped and counted)


def dump(out: Path, n=2048, every=8, seed=7301):
    from env import Env, OPP_SELF
    from guesser_record import split_decks
    from model import load
    from rollout import act
    out.mkdir(parents=True, exist_ok=True)
    decks = split_decks("eval", ROOT / "draft-zero/data/gorge/pool.tsv", None)
    env = Env(decks, batch=128, seed=seed, opp=OPP_SELF, mulligans=2)
    tables = env.cards()
    m = load(str(A3), env.spec, tables).eval()
    if getattr(m.cfg, "own_deck", False):
        raise SystemExit("coreml_export does not carry the own-deck input (exp 099)")
    m.set_cache()
    rng = np.random.default_rng(seed)
    keys = ["tok_f", "tok_i", "ntok", "glo_f", "glo_i", "opt_i", "opt_f", "nopt"]
    rows = {k: [] for k in keys}
    over, seen = 0, 0
    obs = env.reset()
    acts = np.zeros(env.B, np.int32)
    while len(rows["ntok"]) < n:
        with torch.inference_mode():
            idx, a, _, _ = act(m, obs, "cpu")
        for i in idx[rng.random(len(idx)) < 1.0 / every]:
            seen += 1
            if obs["nopt"][i] > O:
                over += 1
                continue
            for k in keys:
                v = obs[k][i]
                rows[k].append(v[:O].copy() if k in ("opt_i", "opt_f") else v.copy())
        acts[:] = 0
        acts[idx] = a
        obs = env.step(acts)
    z = {k: np.stack(v[:n]) for k, v in rows.items()}
    with torch.inference_mode():
        lg, val = m({k: torch.from_numpy(np.ascontiguousarray(v)) for k, v in z.items()})
    z["logits"], z["value"] = lg.numpy(), val.numpy()
    np.savez(out / "positions.npz", **z)
    np.savez(out / "tables.npz", **tables)
    (out / "spec.json").write_text(json.dumps(env.spec))
    info = {"positions": n, "skipped_over_O": over, "seen": seen, "ntok_mean": float(z["ntok"].mean()),
            "ntok_max": int(z["ntok"].max()), "nopt_mean": float(z["nopt"].mean()), "nopt_max": int(z["nopt"].max())}
    (out / "dump.json").write_text(json.dumps(info, indent=1))
    print(json.dumps(info))


def iclamp(x, lo, hi):
    """Integer clamp built from min/max: torch.clamp converts to Core ML's float-only clip, and float16 index
    arithmetic is exact only up to 2048 (flattened indices here reach ~12,000)."""
    return torch.minimum(torch.maximum(x, torch.tensor(lo, dtype=x.dtype)), torch.tensor(hi, dtype=x.dtype))


class Dense(nn.Module):
    """a3's forward pass with fixed shapes and no data-dependent ops: same weights, same function (up to rounding)
    as Model.forward for positions with ntok <= T and nopt <= O. Inputs as float masks instead of counts."""

    def __init__(self, m: Model, B: int):
        super().__init__()
        if getattr(m.cfg, "opt_layers", 0):  # exp 208: this dense rewrite has no option-attention layers
            raise SystemExit("coreml_export: option-attention models (exp 208) are not supported")
        self.m, self.B = m, B  # fixed batch: every shape is a Python constant, so tracing records no shape ops
        with torch.no_grad():
            card, ab = m.cards()
        self.register_buffer("card", card)
        self.register_buffer("abf", ab.reshape(-1, ab.shape[-1]))
        self.A = ab.shape[1]

    def gather(self, h, idx):
        """Model.gather with constant shapes: h [B, N, d], idx [B, K] -> [B, K, d]."""
        N, d = T + 1, self.m.cfg.d  # every gathered table here is [B, T + 1, d] (row 0 = none)
        base = torch.arange(self.B, dtype=torch.long)[:, None] * N
        return F.embedding(iclamp(idx, 0, N - 1) + base, h.reshape(self.B * N, d))

    def forward(self, tok_f, tok_i, tmask, glo_f, glo_i, opt_i, opt_f, omask):
        m, A = self.m, self.A
        tok_i, glo_i, opt_i = tok_i.long(), glo_i.long(), opt_i.long()
        B = self.B
        card, abf = self.card, self.abf
        cid = tok_i[..., 0]
        abil = iclamp(tok_i[..., 3] - 1, 0, A - 1)
        x = (F.embedding(cid, card) + m.zone(tok_i[..., 1]) + m.ctrl(iclamp(tok_i[..., 2], 0, 1))
             + m.stack_kind(tok_i[..., 6]) + m.tok_lin(tok_f)
             + F.embedding(cid * A + abil, abf) * (tok_i[..., 3] > 0).unsqueeze(-1).float())
        pad = torch.cat([m.none.expand(B, 1, -1), x], 1)
        x = x + m.ptr_att(self.gather(pad, tok_i[..., 4])) * (tok_i[..., 4] > 0).unsqueeze(-1).float()
        x = x + m.ptr_blk(self.gather(pad, tok_i[..., 5])) * (tok_i[..., 5] > 0).unsqueeze(-1).float()
        x = x + m.ptr_tgt(self.gather(pad, tok_i[..., 7])) * (tok_i[..., 7] > 0).unsqueeze(-1).float()
        x = m.tok_norm(x)
        g = (m.glo_lin(glo_f) + m.decision(glo_i[:, 0]) + m.choice(glo_i[:, 1]) + m.step(glo_i[:, 2])
             + F.embedding(glo_i[:, 3], card)
             + F.embedding(glo_i[:, 3] * A + iclamp(glo_i[:, 4] - 1, 0, A - 1), abf) * (glo_i[:, 4] > 0).unsqueeze(-1).float()
             + m.tgt_slot(iclamp(glo_i[:, 5], 0, 15)))
        h = torch.cat([g.unsqueeze(1), x], 1)
        keep = torch.cat([torch.ones(B, 1, dtype=tmask.dtype, device=tmask.device), tmask], 1)
        # m.encode with a finite mask (fp16-safe)
        d = m.cfg.d
        H = m.cfg.heads
        dh = d // H
        Tt = T + 1
        bias = ((1.0 - keep) * -1e4)[:, None, None, :]
        for lay in m.trunk.layers:
            at = lay.self_attn
            qkv = F.linear(lay.norm1(h), at.in_proj_weight, at.in_proj_bias).view(B, Tt, 3, H, dh)
            q, k, v = qkv[:, :, 0].transpose(1, 2), qkv[:, :, 1].transpose(1, 2), qkv[:, :, 2].transpose(1, 2)
            w = torch.softmax(q @ k.transpose(-1, -2) * dh ** -0.5 + bias, -1)
            h = h + at.out_proj((w @ v).transpose(1, 2).reshape(B, Tt, d))
            h = h + lay.linear2(F.gelu(lay.linear1(lay.norm2(h))))
        h = m.out_norm(h)
        hg = h[:, 0]
        hpool = (h[:, 1:] * tmask.unsqueeze(-1)).sum(1) / tmask.sum(1, keepdim=True).clamp(min=1)
        hp = torch.cat([m.none.expand(B, 1, -1), h[:, 1:]], 1)
        src = self.gather(hp, opt_i[..., 1])
        tgt = self.gather(hp, opt_i[..., 2])
        cidp = torch.cat([torch.zeros(B, 1, dtype=cid.dtype), cid], 1)  # token+1 indexing: 0 reads card 0 (none)
        src_card = torch.gather(cidp, 1, opt_i[..., 1])
        abv = F.embedding(src_card * A + iclamp(opt_i[..., 3] - 1, 0, A - 1), abf) * (opt_i[..., 3] > 0).unsqueeze(-1).float()
        o = (m.act(opt_i[..., 0]) + m.mode(opt_i[..., 4]) + m.opt_lin(opt_f) + m.opt_src(src) + m.opt_tgt(tgt)
             + m.opt_ab(abv))
        s = m.score(torch.cat([o, hg.unsqueeze(1).expand(-1, O, -1)], -1)).squeeze(-1)
        logits = s * omask + (1.0 - omask) * -1e4
        value = torch.tanh(m.value(torch.cat([hg, hpool], -1)).squeeze(-1))
        return logits, value


def dense_inputs(z, rows, Bfix=None):
    """Padded fixed-shape numpy inputs for Dense / Core ML from the dump."""
    n = len(rows)
    Bn = Bfix or n
    def pad(a, shape, dtype):
        out = np.zeros(shape, dtype)
        out[:n] = a
        return out
    tok_f = pad(z["tok_f"][rows][:, :T], (Bn, T, z["tok_f"].shape[2]), np.float32)
    tok_i = pad(z["tok_i"][rows][:, :T], (Bn, T, z["tok_i"].shape[2]), np.int32)
    tmask = pad((np.arange(T)[None] < z["ntok"][rows][:, None]).astype(np.float32), (Bn, T), np.float32)
    glo_f = pad(z["glo_f"][rows], (Bn, z["glo_f"].shape[1]), np.float32)
    glo_i = pad(z["glo_i"][rows], (Bn, z["glo_i"].shape[1]), np.int32)
    opt_i = pad(z["opt_i"][rows], (Bn, O, z["opt_i"].shape[2]), np.int32)
    opt_f = pad(z["opt_f"][rows], (Bn, O, z["opt_f"].shape[2]), np.float32)
    omask = pad((np.arange(O)[None] < z["nopt"][rows][:, None]).astype(np.float32), (Bn, O), np.float32)
    return {"tok_f": tok_f, "tok_i": tok_i, "tmask": tmask, "glo_f": glo_f, "glo_i": glo_i, "opt_i": opt_i,
            "opt_f": opt_f, "omask": omask}


NAMES = ["tok_f", "tok_i", "tmask", "glo_f", "glo_i", "opt_i", "opt_f", "omask"]


def parity(lg, val, z, rows, tag):
    nopt = z["nopt"][rows]
    ref_l, ref_v = z["logits"][rows][:, :O], z["value"][rows]
    om = np.arange(O)[None] < nopt[:, None]
    dl = np.abs(np.where(om, lg[:len(rows)] - ref_l, 0)).max()
    dv = np.abs(val[:len(rows)] - ref_v).max()
    multi = nopt > 1
    pick = np.where(om, lg[:len(rows)], -1e9).argmax(1)
    refm = np.where(om, ref_l, -1e9)
    top_same = (refm[np.arange(len(rows)), pick] >= refm.max(1) - 1e-3)[multi].mean()  # ties count as same
    return {"tag": tag, "max_logit_diff": float(dl), "max_value_diff": float(dv), "top_same": float(top_same),
            "positions_with_choice": int(multi.sum())}


def timeit(fn, reps, min_s=3.0):
    fn()
    n, t0 = 0, time.perf_counter()
    while n < reps or time.perf_counter() - t0 < min_s:
        fn()
        n += 1
    return (time.perf_counter() - t0) / n


def convert(out: Path):
    import coremltools as ct
    spec = json.loads((out / "spec.json").read_text())
    tables = dict(np.load(out / "tables.npz"))
    z = dict(np.load(out / "positions.npz"))
    ck = torch.load(A3, map_location="cpu", weights_only=False)
    m = Model(spec, tables, ModelConfig(**ck["cfg"]))
    m.load_state_dict(ck["state"])
    m.eval()
    keep = np.nonzero(z["ntok"] <= T)[0]  # positions that fit this export's token count
    z = {k: v[keep] for k, v in z.items()}
    N = len(z["ntok"])
    dense = Dense(m, N).eval()
    res = {"positions": N, "T": T, "O": O, "results": [], "parity": []}

    # parity of the dense torch copy (fp32) on all positions
    with torch.no_grad():
        x = dense_inputs(z, np.arange(N))
        lg, val = dense(*[torch.from_numpy(x[k]) for k in NAMES])
    res["parity"].append(parity(lg.numpy(), val.numpy(), z, np.arange(N), "torch-dense-fp32"))
    print(json.dumps(res["parity"][-1]), flush=True)

    units = {"cpu": ct.ComputeUnit.CPU_ONLY, "gpu": ct.ComputeUnit.CPU_AND_GPU, "ane": ct.ComputeUnit.CPU_AND_NE}
    for B in (1, 16, 128):
        x = dense_inputs(z, np.arange(B))
        ex = tuple(torch.from_numpy(x[k]) for k in NAMES)
        traced = torch.jit.trace(Dense(m, B).eval(), ex)
        path = out / f"a3_t{T}_b{B}.mlpackage"
        if not path.exists():
            ml = ct.convert(traced, inputs=[ct.TensorType(name=k, shape=x[k].shape, dtype=x[k].dtype) for k in NAMES],
                            outputs=[ct.TensorType(name="logits"), ct.TensorType(name="value")],
                            convert_to="mlprogram", minimum_deployment_target=ct.target.macOS15,
                            compute_precision=ct.precision.FLOAT16)
            ml.save(str(path))
        for uname, cu in units.items():
            ml = ct.models.MLModel(str(path), compute_units=cu)
            if B == 128:  # parity on all positions, in batches of 128
                L, V = [], []
                for s in range(0, N, B):
                    rows = np.arange(s, min(s + B, N))
                    o = ml.predict(dense_inputs(z, rows, B))
                    L.append(o["logits"][:len(rows)])
                    V.append(o["value"][:len(rows)])
                res["parity"].append(parity(np.concatenate(L), np.concatenate(V), z, np.arange(N), f"coreml-{uname}-fp16"))
                print(json.dumps(res["parity"][-1]), flush=True)
            sec = timeit(lambda: ml.predict(x), reps=20)
            res["results"].append({"engine": f"coreml-{uname}", "batch": B, "us_per_pos": sec / B * 1e6, "ms_per_call": sec * 1e3})
            print(json.dumps(res["results"][-1]), flush=True)
        # PyTorch, the model's own forward on the real (trimmed) shapes
        rows = np.arange(B)
        obs = {k: z[k] for k in ["tok_f", "tok_i", "ntok", "glo_f", "glo_i", "opt_i", "opt_f", "nopt"]}
        m.set_cache()
        for dev in ("cpu", "mps"):
            mm = m.to(dev)
            mm.set_cache()
            tt = to_tensors(obs, rows, dev)

            def run():
                with torch.inference_mode():
                    lg_, v_ = mm(tt)
                    v_.cpu()
            sec = timeit(run, reps=20)
            res["results"].append({"engine": f"torch-{dev}", "batch": B, "us_per_pos": sec / B * 1e6, "ms_per_call": sec * 1e3})
            print(json.dumps(res["results"][-1]), flush=True)
        m.to("cpu")
        m.set_cache()
    (out / f"result_t{T}.json").write_text(json.dumps(res, indent=1))


def main():
    global T, A3
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["dump", "convert"])
    ap.add_argument("--out", default=str(ROOT / "organic/runs/073-ane"))
    ap.add_argument("--tokens", type=int, default=96, help="fixed token count of the export (positions with more are left out)")
    ap.add_argument("--ckpt", default=None, help="checkpoint (exp 145: a5); default a3 as in 073")
    ap.add_argument("--n", type=int, default=2048, help="positions to dump (exp 157: shards of fresh positions)")
    ap.add_argument("--every", type=int, default=8, help="keep about one decision in this many")
    ap.add_argument("--seed", type=int, default=7301)
    a = ap.parse_args()
    out = Path(a.out)
    T = a.tokens
    A3 = Path(a.ckpt) if a.ckpt else A3
    if a.cmd == "dump":
        dump(out, n=a.n, every=a.every, seed=a.seed)
    else:
        torch.set_num_threads(4)
        convert(out)


if __name__ == "__main__":
    main()
