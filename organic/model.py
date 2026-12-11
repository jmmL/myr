"""The organic model: reads every visible card (with what its rules programs do), lets cards attend to each other,
scores every legal option (policy head) and estimates the chance of winning (value head).

Nothing here encodes a judgement about a card or a move: inputs are rules facts, outputs are learned from games.
Dials: width (d), attention layers, heads, feed-forward width, card-identity vectors on/off.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


@dataclass
class ModelConfig:
    d: int = 64
    layers: int = 2
    heads: int = 4
    ff: int = 128
    d_ins: int = 32
    card_ids: bool = True     # a learned vector per card, on top of what its programs say
    dropout: float = 0.0


def mlp(i, h, o):
    return nn.Sequential(nn.Linear(i, h), nn.GELU(), nn.Linear(h, o))


class CardEncoder(nn.Module):
    """A vector per pool card (row 0 = unknown/none) and per ability, from the compiled rules programs."""

    def __init__(self, spec, cfg: ModelConfig, tables: dict):
        super().__init__()
        d, di, v, dm = cfg.d, cfg.d_ins, spec["vocab"], spec["dims"]
        for k, a in tables.items():  # prepend an all-zero row 0 for "no card"
            t = torch.from_numpy(np.concatenate([np.zeros_like(a[:1]), a]))
            self.register_buffer(k, t.float() if a.dtype == np.float32 else t.long(), persistent=False)
        self.op = nn.Embedding(v["op"], di)
        self.ref = nn.Embedding(v["ref"], di)
        self.vkind = nn.Embedding(v["vkind"], di)
        self.ictrl = nn.Embedding(v["ctrl"], di)
        self.ins_lin = nn.Linear(dm["ins_nf"], di)
        self.ins_mlp = mlp(di, di, di)
        self.ab_kind = nn.Embedding(v["ab_kind"], d)
        self.trig = nn.Embedding(v["trig"], d)
        self.static = nn.Embedding(v["static"], d)
        self.repl = nn.Embedding(v["repl"], d)
        self.tgt = nn.Embedding(v["tgt_kind"], d)
        self.actrl = nn.Embedding(v["ctrl"], d)
        self.whose = nn.Embedding(v["whose"], d)
        self.ab_lin = nn.Linear(dm["ab_nf"] + di, d)
        self.ab_mlp = mlp(d, d, d)
        self.card_lin = nn.Linear(dm["card_nf"], d)
        self.card_mlp = mlp(d, d, d)
        self.ids = nn.Embedding(self.card_f.shape[0], d) if cfg.card_ids else None
        if self.ids is not None:
            nn.init.normal_(self.ids.weight, std=0.02)

    def forward(self):
        ii, fi = self.ins_i, self.ins_f                                   # [C, A, I, 4], [C, A, I, nf]
        x = self.op(ii[..., 0]) + self.ref(ii[..., 1]) + self.vkind(ii[..., 2]) + self.ictrl(ii[..., 3]) + self.ins_lin(fi)
        x = self.ins_mlp(x) * (ii[..., 0] > 0).unsqueeze(-1)              # steps of a program, padding zeroed
        prog = x.sum(2)                                                   # [C, A, di]
        ai = self.ab_i
        a = (self.ab_kind(ai[..., 0]) + self.trig(ai[..., 1]) + self.static(ai[..., 2]) + self.repl(ai[..., 3])
             + self.tgt(ai[..., 4]) + self.actrl(ai[..., 5]) + self.tgt(ai[..., 6]) + self.whose(ai[..., 7])
             + self.ab_lin(torch.cat([self.ab_f, prog], -1)))
        ab = self.ab_mlp(F.gelu(a)) * (ai[..., 0] > 0).unsqueeze(-1)      # [C, A, d]
        c = self.card_lin(self.card_f) + ab.sum(1)
        if self.ids is not None:
            c = c + self.ids.weight
        card = self.card_mlp(F.gelu(c))
        card = card * (torch.arange(card.shape[0], device=card.device) > 0).unsqueeze(-1).float()
        return card, ab


class Model(nn.Module):
    def __init__(self, spec, tables: dict, cfg: ModelConfig | None = None):
        super().__init__()
        cfg = cfg or ModelConfig()
        self.cfg, self.spec = cfg, spec
        d, v, dm = cfg.d, spec["vocab"], spec["dims"]
        self.cards = CardEncoder(spec, cfg, tables)
        self.zone = nn.Embedding(v["zone"], d)
        self.ctrl = nn.Embedding(2, d)
        self.stack_kind = nn.Embedding(v["stack_kind"], d)
        self.tok_lin = nn.Linear(dm["tok_nf"], d)
        self.ptr_att = nn.Linear(d, d, bias=False)
        self.ptr_blk = nn.Linear(d, d, bias=False)
        self.ptr_tgt = nn.Linear(d, d, bias=False)
        self.tok_norm = nn.LayerNorm(d)
        self.glo_lin = nn.Linear(dm["glo_nf"], d)
        self.decision = nn.Embedding(v["decision"], d)
        self.choice = nn.Embedding(v["choice"], d)
        self.step = nn.Embedding(v["step"], d)
        self.tgt_slot = nn.Embedding(16, d)
        layer = nn.TransformerEncoderLayer(d, cfg.heads, cfg.ff, cfg.dropout, activation="gelu", batch_first=True,
                                           norm_first=True)
        self.trunk = nn.TransformerEncoder(layer, cfg.layers, enable_nested_tensor=False)
        self.out_norm = nn.LayerNorm(d)
        self.act = nn.Embedding(v["action"], d)
        self.mode = nn.Embedding(v["mode"], d)
        self.opt_lin = nn.Linear(dm["opt_nf"], d)
        self.opt_src = nn.Linear(d, d, bias=False)
        self.opt_tgt = nn.Linear(d, d, bias=False)
        self.opt_ab = nn.Linear(d, d, bias=False)
        self.none = nn.Parameter(torch.zeros(d))
        self.score = mlp(2 * d, d, 1)
        self.value = mlp(2 * d, d, 1)
        self._cards = None

    @torch.no_grad()
    def set_cache(self):
        """Compute the card vectors once for acting (they depend only on the weights)."""
        self._cards = self.cards()

    def clear_cache(self):
        self._cards = None

    def encode(self, h, keep):
        """self.trunk's layers (pre-norm, GELU, no dropout) written out with plain matrix attention and a
        broadcast additive padding mask: same weights and same function as self.trunk(h, src_key_padding_mask=~keep)
        up to float rounding, ~2x faster with backward on MPS. Used in training; acting keeps self.trunk."""
        B, T, d = h.shape
        H = self.cfg.heads
        dh = d // H
        bias = torch.zeros(B, 1, 1, T, device=h.device, dtype=h.dtype).masked_fill(~keep[:, None, None, :],
                                                                                  float("-inf"))
        for lay in self.trunk.layers:
            at = lay.self_attn
            q, k, v = F.linear(lay.norm1(h), at.in_proj_weight, at.in_proj_bias).view(B, T, 3, H, dh).unbind(2)
            q, k, v = q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2)            # [B, H, T, dh]
            w = torch.softmax(q @ k.transpose(-1, -2) * dh ** -0.5 + bias, -1)
            h = h + at.out_proj((w @ v).transpose(1, 2).reshape(B, T, d))
            h = h + lay.linear2(F.gelu(lay.linear1(lay.norm2(h))))
        return h

    @staticmethod
    def gather(h, idx):
        """h [B, N, d], idx [B, K] -> [B, K, d] (rows of h per batch item; negative idx reads row 0).
        A flat row lookup: same values as torch.gather on an index expanded to d, ~6x faster with backward on MPS."""
        B, N, d = h.shape
        flat = idx.clamp(min=0) + torch.arange(B, device=idx.device)[:, None] * N
        return F.embedding(flat, h.reshape(B * N, d))

    def forward(self, ob: dict, cards=None):
        """ob: tensors tok_f [B,T,nf], tok_i [B,T,ni], ntok [B], glo_f, glo_i, opt_i [B,O,ni], opt_f, nopt [B].
        cards: precomputed self.cards() output (training: one card-encoder pass shared by several calls).
        Returns option logits [B,O] (-inf past nopt) and value [B] in (-1, 1)."""
        if cards is not None:
            card, ab = cards
        else:
            card, ab = self._cards if (self._cards is not None and not self.training) else self.cards()
        tf, ti = ob["tok_f"], ob["tok_i"].long()
        B, T = ti.shape[:2]
        tmask = torch.arange(T, device=ti.device)[None] < ob["ntok"][:, None]
        cid = ti[..., 0]
        A = ab.shape[1]
        abil = (ti[..., 3] - 1).clamp(0, A - 1)
        abf = ab.reshape(-1, ab.shape[-1])                                          # [C*A, d]
        # F.embedding instead of table[idx]: same values, ~3x faster backward on MPS
        x = (F.embedding(cid, card) + self.zone(ti[..., 1]) + self.ctrl(ti[..., 2].clamp(0, 1))
             + self.stack_kind(ti[..., 6]) + self.tok_lin(tf)
             + F.embedding(cid * A + abil, abf) * (ti[..., 3] > 0).unsqueeze(-1))
        # pointers (token+1, 0 none): attached-to, blocked attacker, first target
        pad = torch.cat([self.none.expand(B, 1, -1), x], 1)
        x = x + self.ptr_att(self.gather(pad, ti[..., 4])) * (ti[..., 4] > 0).unsqueeze(-1)
        x = x + self.ptr_blk(self.gather(pad, ti[..., 5])) * (ti[..., 5] > 0).unsqueeze(-1)
        x = x + self.ptr_tgt(self.gather(pad, ti[..., 7])) * (ti[..., 7] > 0).unsqueeze(-1)
        x = self.tok_norm(x)
        gi = ob["glo_i"].long()
        g = (self.glo_lin(ob["glo_f"]) + self.decision(gi[:, 0]) + self.choice(gi[:, 1]) + self.step(gi[:, 2])
             + card[gi[:, 3]] + ab[gi[:, 3], (gi[:, 4] - 1).clamp(0, A - 1)] * (gi[:, 4] > 0).unsqueeze(-1)
             + self.tgt_slot(gi[:, 5].clamp(0, 15)))
        h = torch.cat([g.unsqueeze(1), x], 1)                                       # summary token first
        keep = torch.cat([torch.ones(B, 1, dtype=torch.bool, device=h.device), tmask], 1)
        if self.training:
            h = self.out_norm(self.encode(h, keep))
        else:
            h = self.out_norm(self.trunk(h, src_key_padding_mask=~keep))
        hg = h[:, 0]
        hpool = (h[:, 1:] * tmask.unsqueeze(-1)).sum(1) / tmask.sum(1, keepdim=True).clamp(min=1)
        # options: kind, mode, flags, the card it uses, what it points at, the ability it activates.
        # Only real options are scored (rows average ~3 options but pad to the longest list in the batch);
        # padded slots get -inf as before, so the outputs are the same as scoring every slot and masking.
        oi = ob["opt_i"].long()
        O = oi.shape[1]
        omask = torch.arange(O, device=oi.device)[None] < ob["nopt"][:, None]
        if "opt_bi" in ob:  # real-option positions computed on the host (training): no device sync
            bi, oj = ob["opt_bi"], ob["opt_oj"]
        else:
            bi, oj = omask.nonzero(as_tuple=True)
        r = oi[bi, oj]                                                              # [N, ni]
        hp = torch.cat([self.none.expand(B, 1, -1), h[:, 1:]], 1)                   # token+1 indexing
        src = hp[bi, r[:, 1].clamp(min=0)]
        tgt = hp[bi, r[:, 2].clamp(min=0)]
        src_card = cid[bi, (r[:, 1] - 1).clamp(min=0)] * (r[:, 1] > 0)
        abv = ab[src_card, (r[:, 3] - 1).clamp(0, A - 1)] * (r[:, 3] > 0).unsqueeze(-1)
        o = (self.act(r[:, 0]) + self.mode(r[:, 4]) + self.opt_lin(ob["opt_f"][bi, oj]) + self.opt_src(src)
             + self.opt_tgt(tgt) + self.opt_ab(abv))
        s = self.score(torch.cat([o, hg[bi]], -1)).squeeze(-1)
        logits = torch.full((B, O), float("-inf"), device=s.device, dtype=s.dtype).index_put((bi, oj), s)
        value = torch.tanh(self.value(torch.cat([hg, hpool], -1)).squeeze(-1))
        return logits, value


def to_tensors(obs: dict, idx, device, tmax=None, omax=None) -> dict:
    """Slice numpy observations to rows idx, trimmed to the longest token and option lists, as tensors."""
    ntok, nopt = obs["ntok"][idx], obs["nopt"][idx]
    T = int(tmax or max(1, ntok.max()))
    O = int(omax or max(1, nopt.max()))
    out = {"tok_f": obs["tok_f"][idx, :T], "tok_i": obs["tok_i"][idx, :T], "ntok": ntok, "glo_f": obs["glo_f"][idx],
           "glo_i": obs["glo_i"][idx], "opt_i": obs["opt_i"][idx, :O], "opt_f": obs["opt_f"][idx, :O], "nopt": nopt}
    return {k: torch.from_numpy(np.ascontiguousarray(v)).to(device) for k, v in out.items()}


def save(model: Model, path, extra=None):
    torch.save({"cfg": asdict(model.cfg), "state": model.state_dict(), "extra": extra or {}}, path)


def load(path, spec, tables, device="cpu") -> Model:
    ck = torch.load(path, map_location=device, weights_only=False)
    m = Model(spec, tables, ModelConfig(**ck["cfg"])).to(device)
    m.load_state_dict(ck["state"])
    return m
