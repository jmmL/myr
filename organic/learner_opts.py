"""Learner switches measured by exp 250 and adopted by exp 273 (stage 1), shared by train_a4.py and bench_train.py.

  patch_nb_copies()        CPU -> accelerator Tensor.to() copies become non_blocking
  patch_sdpa(backend="")   Model.encode / Model.attend_options through F.scaled_dot_product_attention
  patch_embed_select()     F.embedding's gradient through index_select (exp 300)
  load_opt_state(opt, sd)  opt.load_state_dict(sd) keeping opt's own `fused` setting

Each is off unless asked for (train_a4 --nb-copies / --sdpa / --fused-adam). Same weights, same masks, same maths up
to float rounding: 250 checked the patches in the cloud (CPU, torch 2.16: SDPA outputs equal to 5e-7, gradients to
1e-6) and its smoke on the Mac gave identical losses with all switches on.

Why load_opt_state: Optimizer.load_state_dict takes every group's hyperparameters from the saved state, `fused`
included. A checkpoint saved by plain Adam (fused None) therefore turned Adam(fused=True) back into the plain loop
without a word; 250's "fused Adam" arms loaded M2's optimizer state and so most likely never ran fused (found 21 Dec).
"""
from __future__ import annotations

import contextlib

import torch
import torch.nn.functional as F


def patch_nb_copies():
    """Make CPU -> accelerator Tensor.to() copies non_blocking (the copy keeps its source alive until it runs)."""
    orig = torch.Tensor.to
    if getattr(orig, "_nb_copies", False):
        return

    def to(self, *a, **k):
        if self.device.type == "cpu" and "non_blocking" not in k and len(a) < 3:  # Module.to passes it 3rd
            tgt = k.get("device", a[0] if a and isinstance(a[0], (str, torch.device)) else None)
            if tgt is not None and torch.device(tgt).type in ("mps", "cuda"):
                k["non_blocking"] = True
        return orig(self, *a, **k)
    to._nb_copies = True
    torch.Tensor.to = to


def patch_sdpa(backend: str = ""):
    """Model.encode / attend_options with F.scaled_dot_product_attention (same weights, same masks). backend: force
    one torch.nn.attention.SDPBackend (e.g. EFFICIENT_ATTENTION: torch 2.16's Metal kernels); a refusal fails the run.
    Training only: acting goes through self.trunk (model.py), which these do not touch."""
    from model import Model
    if backend:
        from torch.nn.attention import SDPBackend, sdpa_kernel
        ctx = lambda: sdpa_kernel(getattr(SDPBackend, backend))  # noqa: E731
    else:
        ctx = contextlib.nullcontext

    def encode(self, h, keep):
        B, T, d = h.shape
        H = self.cfg.heads
        dh = d // H
        bias = torch.zeros(B, 1, 1, T, device=h.device, dtype=h.dtype).masked_fill(~keep[:, None, None, :],
                                                                                  float("-inf"))
        for lay in self.trunk.layers:
            at = lay.self_attn
            q, k, v = F.linear(lay.norm1(h), at.in_proj_weight, at.in_proj_bias).view(B, T, 3, H, dh).unbind(2)
            q, k, v = q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2)
            with ctx():
                o = F.scaled_dot_product_attention(q, k, v, attn_mask=bias)
            h = h + at.out_proj(o.transpose(1, 2).reshape(B, T, d))
            h = h + lay.linear2(F.gelu(lay.linear1(lay.norm2(h))))
        return h

    def attend_options(self, o, bi, oj, omask):
        B, O = omask.shape
        d = o.shape[-1]
        H = self.cfg.opt_heads
        dh = d // H
        x = o.new_zeros(B, O, d).index_put((bi, oj), o)
        bias = torch.zeros(B, 1, 1, O, device=o.device, dtype=o.dtype).masked_fill(~omask[:, None, None, :], -1e9)
        for lay in self.opt_attn:
            at = lay.self_attn
            q, k, v = F.linear(lay.norm1(x), at.in_proj_weight, at.in_proj_bias).view(B, O, 3, H, dh).unbind(2)
            q, k, v = q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2)
            with ctx():
                w = F.scaled_dot_product_attention(q, k, v, attn_mask=bias)
            x = x + at.out_proj(w.transpose(1, 2).reshape(B, O, d))
            x = x + lay.linear2(F.gelu(lay.linear1(lay.norm2(x))))
        return x[bi, oj]
    Model.encode = encode
    Model.attend_options = attend_options


def patch_embed_select(padding=False):
    """F.embedding (and so nn.Embedding) as weight.index_select, where a gradient is wanted: the same values, but the
    gradient is one index_add instead of embedding_dense_backward, which on CUDA sorts the indices on every call (a fifth
    of the learner's GPU kernels in 206's profile, exp 300). The index_add sums in no fixed order on CUDA, so two runs
    differ by rounding. Calls with max_norm, scale_grad_by_freq or sparse keep PyTorch's own path, and so do calls with
    padding_idx unless `padding` (exp 332, --few-ops: rows read at padding_idx then pass no gradient, as in that path)."""
    orig = F.embedding
    if getattr(orig, "_index_select", False):
        return

    def embedding(input, weight, padding_idx=None, max_norm=None, norm_type=2.0, scale_grad_by_freq=False,
                  sparse=False):
        if ((padding or padding_idx is None) and max_norm is None and not scale_grad_by_freq and not sparse and weight.dim() == 2
                and weight.requires_grad and torch.is_grad_enabled()):
            out = weight.index_select(0, input.reshape(-1)).view(*input.shape, weight.shape[1])
            if padding_idx is None:
                return out
            pad = padding_idx if padding_idx >= 0 else weight.shape[0] + padding_idx
            return torch.where((input == pad).unsqueeze(-1), out.detach(), out)
        return orig(input, weight, padding_idx, max_norm, norm_type, scale_grad_by_freq, sparse)
    embedding._index_select = True
    F.embedding = embedding


def load_opt_state(opt, sd: dict):
    """opt.load_state_dict(sd), but each param group keeps opt's own `fused` value (see the module notes). With
    fused on, load_state_dict then also moves the step counters to the parameters' device, as fused Adam needs."""
    own = [g.get("fused") for g in opt.param_groups]
    groups = [dict(g, fused=f) for g, f in zip(sd["param_groups"], own)]
    opt.load_state_dict({**sd, "param_groups": groups})
