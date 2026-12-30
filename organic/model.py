"""The organic model: reads every visible card (with what its rules programs do), lets cards attend to each other,
scores every legal option (policy head) and estimates the chance of winning (value head).

Nothing here encodes a judgement about a card or a move: inputs are rules facts, outputs are learned from games.
Dials: width (d), attention layers, heads, feed-forward width, card-identity vectors on/off.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import os as _os
import sys as _sys

import numpy as np

_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
try:  # macOS: MPS memory cap, heavy scripts only via the queue (2026-12-15 panic)
    import heavy_guard as _heavy_guard  # noqa: E402
except ImportError:  # cloud bundles (Linux) may not pack it; on the Mac it must be there
    if _sys.platform == "darwin":
        raise
else:
    _heavy_guard.check()
import torch  # noqa: E402
import torch.nn as nn
import torch.nn.functional as F

import inputs3  # noqa: E402


@dataclass
class ModelConfig:
    d: int = 64
    layers: int = 2
    heads: int = 4
    ff: int = 128
    d_ins: int = 32
    card_ids: bool = True     # a learned vector per card, on top of what its programs say
    dropout: float = 0.0
    incoming_targets: bool = False
    own_deck: bool = False    # exp 099: read the deciding seat's own deck list (deck_i / deck_n)
    inputs: int = 1           # exp 193: the input layout trained on (organic Config.Inputs); every net before 193 is 1
    opt_layers: int = 0       # exp 208: attention layers over a decision's legal options before scoring (0: none)
    opt_heads: int = 2
    opt_ff: int = 128
    card_x: bool = False      # exp 227: read the extra card rows (full filters, own subtypes; Go cardsx.go)
    plctr: bool = False       # exp 227: player tokens carry energy/poison/experience (Env plctr; ORGANIC_PLCTR=1)
    inputs3: bool = False     # exp 271: read the V3 inputs (inputs3.py; ORGANIC_INPUTS3=1)
    c_legacy_rows: int = 0    # exp 271: card rows (with row 0) whose steps keep the old C number where it is a table index;
    #                           rows a bigger pool appends later read it as 0. 0: every row keeps it
    codes: bool = False       # exp 347: every extension effect, and every other code past its id list, has its own vector
    ext_amount: dict | None = None  # exp 347: {effect: number} of the extension effects whose number is also read as
    #                           an amount, as every net before 347 did (those in its pool when converted). None: no effect
    ext_names: dict | None = None   # exp 347: {effect: number} of every effect any engine this net met has named


def cfg_dict(cfg: ModelConfig) -> dict:
    """The cfg as saved: options a model does not use are left out, so older code can load it."""
    out = asdict(cfg)
    if not out.get("opt_layers"):  # exp 208
        for k in ("opt_layers", "opt_heads", "opt_ff"):
            out.pop(k, None)
    if not out.get("inputs3"):  # exp 271
        for k in ("inputs3", "c_legacy_rows"):
            out.pop(k, None)
    if not out.get("codes"):  # exp 347
        for k in ("codes", "ext_amount", "ext_names"):
            out.pop(k, None)
    return out


def zero_linear(i, o):
    """A linear layer without bias that starts at zero (exp 271)."""
    lin = nn.Linear(i, o, bias=False)
    nn.init.zeros_(lin.weight)
    return lin


def zero_embedding(n, d):
    """An embedding that starts at zero, row 0 (none) for good (exp 347)."""
    emb = nn.Embedding(n, d, padding_idx=0)
    nn.init.zeros_(emb.weight)
    return emb


def ext_amounts(ext, amount, keep):
    """exp 347: step amounts with an extension effect's number (engine: A.N / 5) left out unless keep names it."""
    return amount.masked_fill((ext > 0) & ~torch.isin(ext, torch.tensor(sorted(keep), dtype=ext.dtype)), 0.0)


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
        # exp 219: None, or a [C] float tensor of 1 (keep) / 0 (drop) set by the trainer (train_a4 --id-drop): the
        # per-card vector of a dropped card is left out, so the card is read from its rules programs alone. A plain
        # attribute, never saved: a loaded model always uses every per-card vector.
        self.id_keep = None
        self.card_x = bool(getattr(cfg, "card_x", False))
        if self.card_x:  # exp 227: every output layer starts at zero, so a converted net reads cards as before
            if "fx_f" not in tables:
                raise ValueError("card_x needs a library with org_cards_x (exp 227)")
            self.sub = nn.Embedding(v["sub"], d, padding_idx=0)
            nn.init.zeros_(self.sub.weight)
            self.fx_pred = nn.Embedding(v["pred"], di)
            self.fx_sub = nn.Embedding(v["sub"], di, padding_idx=0)
            self.fx_nsub = nn.Embedding(v["sub"], di, padding_idx=0)
            self.fx_owner = nn.Embedding(v["owner"], di)
            self.fx_word = nn.Embedding(v["word"], di, padding_idx=0)
            self.fx_lin = nn.Linear(dm["fx_nf"], di)
            self.fx_mlp = mlp(di, di, di)
            self.fx_ins = nn.Linear(di, di)
            self.fx_ab = nn.Linear(3 * di, d)
            for m in (self.fx_ins, self.fx_ab):
                nn.init.zeros_(m.weight)
                nn.init.zeros_(m.bias)
        self.inputs3 = bool(getattr(cfg, "inputs3", False))
        if self.inputs3:  # exp 271: what a step's C names (Go cardsx271.go), one row per step that has one
            if "x2_f" not in tables:
                raise ValueError("inputs3 needs a library with org_cards_x2 and ORGANIC_INPUTS3=1 (exp 271)")
            C, A, S = self.ins_i.shape[:3]
            kind = self.x2_i[:, 1]
            step = torch.where(kind > 0, self.x2_i[:, 0] + A * S, 0)  # + A * S: row 0 is "no card"
            self.register_buffer("x2_step", step, persistent=False)
            if 0 < cfg.c_legacy_rows < C:
                f = self.ins_f.clone().reshape(C * A * S, -1)
                f[step[(kind > 0) & (step >= cfg.c_legacy_rows * A * S)], 2] = 0
                self.ins_f = f.reshape(self.ins_f.shape)
            self.x2_kind = nn.Embedding(v["x2"], di)
            self.x2_sub = nn.Embedding(v["sub"], di, padding_idx=0)
            self.x2_cond = nn.Embedding(v["pred"], di, padding_idx=0)
            self.x2_cmp = nn.Embedding(v["x2"], di, padding_idx=0)
            self.x2_lin = nn.Linear(dm["x2_nf"], di)
            self.x2_mlp = nn.Linear(di, di)
            self.x2_out = zero_linear(di, di)

        self.codes = bool(getattr(cfg, "codes", False))
        if self.codes:  # exp 347 (Go cardcodes.go): all start at zero, so a converted net reads cards as before
            if "ins_code" not in tables:
                raise ValueError("codes needs a library with org_card_codes (exp 347)")
            known, keep = spec["exts"], cfg.ext_amount or {}
            seen = cfg.ext_names or {}
            wrong = {k: (n, known.get(k)) for k, n in {**seen, **keep}.items() if known.get(k, n if k not in keep else None) != n}
            names = {n: k for k, n in known.items()}
            wrong.update({k: (n, f"now {names[n]}") for k, n in seen.items() if names.get(n, k) != k})
            if wrong:
                raise ValueError(f"extension effects were renumbered or renamed since this net met them (net, library): {wrong}")
            cfg.ext_names = {**seen, **known}
            f = self.ins_f.clone()
            f[..., 0] = ext_amounts(self.ins_code[..., 0], f[..., 0], keep.values())
            self.ins_f = f
            self.c_ext = zero_embedding(v["ext"], di)
            self.c_ref = zero_embedding(v["code"], di)
            self.c_whose = zero_embedding(v["code"], d)
            self.c_tgt = zero_embedding(v["code"], d)
            if self.card_x:
                self.c_pred = zero_embedding(v["code"], di)
                self.register_buffer("pred_code", torch.cat([self.tgt_code.unflatten(-1, (3, 2)), self.ins_code[..., 2:4]], 2),
                                     persistent=False)                    # [C, A, S, 2], the slots of fx_i

    def _x2(self, x):  # exp 271: x [C, A, I, di] plus each step reference's vector at its step
        xi = self.x2_i
        g = (self.x2_kind(xi[:, 1]) + self.x2_sub(xi[:, 2]) + self.x2_sub(xi[:, 3]) + self.x2_cond(xi[:, 4])
             + self.x2_cmp(xi[:, 5]) + self.x2_lin(self.x2_f))
        g = self.x2_out(F.gelu(self.x2_mlp(F.gelu(g)))) * (xi[:, 1] > 0).unsqueeze(-1).to(g.dtype)
        return x + g.new_zeros(x[..., 0].numel(), g.shape[-1]).index_add(0, self.x2_step, g).view_as(x)

    def _fx(self):  # exp 227: one vector per filter slot [C, A, S, di], empty slots zero
        xi, xf = self.fx_i, self.fx_f
        g = (self.fx_pred(xi[..., 0]) + self.fx_sub(xi[..., 1]) + self.fx_nsub(xi[..., 2]) + self.fx_owner(xi[..., 3])
             + self.fx_word(xi[..., 4]) + self.fx_word(xi[..., 5]) + self.fx_sub(xi[..., 6]) + self.fx_pred(xi[..., 7])
             + self.fx_lin(xf))
        if self.codes:
            g = g + self.c_pred(self.pred_code).sum(-2)
        return self.fx_mlp(F.gelu(g)) * (xf[..., 97] > 0).unsqueeze(-1).to(g.dtype)

    def forward(self):
        ii, fi = self.ins_i, self.ins_f                                   # [C, A, I, 4], [C, A, I, nf]
        x = self.op(ii[..., 0]) + self.ref(ii[..., 1]) + self.vkind(ii[..., 2]) + self.ictrl(ii[..., 3]) + self.ins_lin(fi)
        if self.codes:
            x = x + self.c_ext(self.ins_code[..., 0]) + self.c_ref(self.ins_code[..., 1])
        fx = self._fx() if self.card_x else None
        if fx is not None:
            x = x + self.fx_ins(fx[:, :, 3:])
        if self.inputs3:
            x = self._x2(x)
        x = self.ins_mlp(x) * (ii[..., 0] > 0).unsqueeze(-1)              # steps of a program, padding zeroed
        prog = x.sum(2)                                                   # [C, A, di]
        ai = self.ab_i
        a = (self.ab_kind(ai[..., 0]) + self.trig(ai[..., 1]) + self.static(ai[..., 2]) + self.repl(ai[..., 3])
             + self.tgt(ai[..., 4]) + self.actrl(ai[..., 5]) + self.tgt(ai[..., 6]) + self.whose(ai[..., 7])
             + self.ab_lin(torch.cat([self.ab_f, prog], -1)))
        if self.codes:
            ac = self.ab_code
            a = a + self.c_whose(ac[..., 0]) + self.c_tgt(ac[..., 1:]).sum(-2)
        if fx is not None:
            a = a + self.fx_ab(fx[:, :, :3].flatten(-2))
        ab = self.ab_mlp(F.gelu(a)) * (ai[..., 0] > 0).unsqueeze(-1)      # [C, A, d]
        c = self.card_lin(self.card_f) + ab.sum(1)
        if self.card_x:
            c = c + self.sub(self.card_xi).sum(1)
        if self.ids is not None:
            w = self.ids.weight
            if self.id_keep is not None:
                w = w * self.id_keep.to(w.dtype).unsqueeze(-1)
            c = c + w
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
        self.incoming_target = nn.Linear(d, d, bias=False) if cfg.incoming_targets else None
        if self.incoming_target is not None:
            nn.init.zeros_(self.incoming_target.weight)
        self.tok_norm = nn.LayerNorm(d)
        self.glo_nf0 = dm.get("glo_nf0", dm["glo_nf"])  # exp 271: longer rows start with what every network reads
        self.glo_lin = nn.Linear(self.glo_nf0, d)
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
        # exp 099: the summary token gets mlp(count-weighted mean of the own list's card vectors) when a list is given.
        # The last layer starts at zero, so a model grown from a checkpoint plays exactly as before until it learns.
        self.deck = mlp(d, d, d) if cfg.own_deck else None
        if self.deck is not None:
            nn.init.zeros_(self.deck[2].weight)
            nn.init.zeros_(self.deck[2].bias)
        # exp 208: pre-norm encoder layers over each decision's real options, between building the option vectors and
        # scoring them, so the moves on a menu can compare with each other. Their attention output and second
        # feed-forward linear start at zero, so a model grown from a checkpoint plays exactly as before until it learns.
        self.opt_attn = None
        if cfg.opt_layers > 0:
            if d % cfg.opt_heads:
                raise ValueError("opt_heads must divide d")
            self.opt_attn = nn.ModuleList(
                nn.TransformerEncoderLayer(d, cfg.opt_heads, cfg.opt_ff, cfg.dropout, activation="gelu",
                                           batch_first=True, norm_first=True) for _ in range(cfg.opt_layers))
            for lay in self.opt_attn:
                for lin in (lay.self_attn.out_proj, lay.linear2):
                    nn.init.zeros_(lin.weight)
                    nn.init.zeros_(lin.bias)
        self.inputs3 = bool(getattr(cfg, "inputs3", False))
        if self.inputs3:  # exp 271 (inputs3.py). Every layer starts at zero: a converted net plays as before until it learns
            inputs3.check_dims(dm)
            self.x3_glo = zero_linear(dm["x3_nf"], d)                          # this turn's events
            self.x3_lib1, self.x3_lib2, self.x3_hand = (zero_linear(d, d) for _ in range(3))  # cards I am sure of
            self.x3_lin, self.x3_blin = (zero_linear(inputs3.ENT_NF, d) for _ in range(2))    # modes and flags
            self.x3_t2, self.x3_t3 = (zero_linear(d, d) for _ in range(2))     # a stack entry's further targets
            self.x3_b1, self.x3_b2, self.x3_b3, self.x3_bp = (zero_linear(d, d) for _ in range(4))  # the spell being built
            self.x3_val = zero_linear(inputs3.POOLS * d, d)                    # value: means by place
            self.register_buffer("x3_pool_of", torch.from_numpy(inputs3.POOL_OF.copy()), persistent=False)
        self._cards = None

    def _x3_lists(self, ob, base):
        """exp 271: the flat lists (inputs3.host), from the batch when the host made them, else built here."""
        if "x3_sf" in ob:
            return {k: ob[k] for k in inputs3.KEYS}
        h = inputs3.host(ob["glo_i"].cpu().numpy(), ob["ntok"].cpu().numpy(), base)
        return {k: torch.from_numpy(v).to(ob["glo_i"].device) for k, v in h.items()}

    def _x3_tokens(self, l, pad0, x):
        """exp 271: x [M, d] plus the stack entries' terms; pad0 [M + 1, d]: the embeddings before pointers, row 0 zeros."""
        p = l["x3_sp"]
        u = (self.x3_lin(l["x3_sf"].to(x.dtype)) + self.x3_t2(F.embedding(p[:, 1], pad0))
             + self.x3_t3(F.embedding(p[:, 2:5], pad0).sum(1)))
        return x + x.new_zeros(pad0.shape).index_add(0, p[:, 0], u.to(x.dtype))[1:]

    def _x3_summary(self, l, ob, pad0, card, g):
        """exp 271: the summary token's input [B, d] plus this turn's events, known cards and the spell being built."""
        B, d = g.shape
        g = g + self.x3_glo(ob["glo_f"][:, self.glo_nf0:])
        p = l["x3_bp"]
        u = (self.x3_blin(l["x3_bf"].to(g.dtype)) + self.x3_b1(F.embedding(p[:, 1], pad0))
             + self.x3_b2(F.embedding(p[:, 2], pad0)) + self.x3_b3(F.embedding(p[:, 3:6], pad0).sum(1))
             + self.x3_bp(F.embedding(p[:, 6:8], pad0).sum(1)))
        kc = F.embedding(l["x3_kc"], card)                                     # [nk, 8, d]; card row 0 is zeros
        k = self.x3_lib1(kc[:, 0]) + self.x3_lib2(kc[:, 1]) + self.x3_hand(kc[:, 2:].sum(1))
        add = g.new_zeros(B + 1, d).index_add(0, p[:, 0], u.to(g.dtype)).index_add(0, l["x3_kb"], k.to(g.dtype))
        return g + add[:B]

    def _x3_value(self, ti, ht, row, B, real=None):
        """exp 271: x3_val of the trunk's token rows ht [M, d] averaged by place (zone and controller). real: which rows
        are tokens (None: all)."""
        P = inputs3.POOLS
        q = self.x3_pool_of[(ti[:, 1].clamp(0, 7) * 2 + (ti[:, 2] > 0).long())]
        at = torch.where(q < P, row * P + q, B * P)
        if real is not None:
            at = torch.where(real, at, B * P)
        s = ht.new_zeros(B * P + 1, ht.shape[-1]).index_add(0, at, ht)
        n = ht.new_zeros(B * P + 1).index_add(0, at, ht.new_ones(at.shape[0]))
        return self.x3_val((s / n.clamp(min=1)[:, None])[:B * P].reshape(B, -1))

    def _value(self, hg, hpool, extra=None):
        h = self.value[0](torch.cat([hg, hpool], -1))
        if extra is not None:
            h = h + extra
        return torch.tanh(self.value[2](self.value[1](h)).squeeze(-1))

    def attend_options(self, o, bi, oj, omask):
        """exp 208: o [N, d] real options (batch row bi, slot oj) -> the same after self.opt_attn, each option attending
        to the real options of its own decision only (the Go forward sees only those). Written out as matrix attention
        like encode(); padding keys get -1e9, not -inf, so a row with no options gives no NaN (its slots are never read)."""
        B, O = omask.shape
        d = o.shape[-1]
        H = self.cfg.opt_heads
        dh = d // H
        x = o.new_zeros(B, O, d).index_put((bi, oj), o)
        bias = torch.zeros(B, 1, 1, O, device=o.device, dtype=o.dtype).masked_fill(~omask[:, None, None, :], -1e9)
        for lay in self.opt_attn:
            at = lay.self_attn
            q, k, v = F.linear(lay.norm1(x), at.in_proj_weight, at.in_proj_bias).view(B, O, 3, H, dh).unbind(2)
            q, k, v = q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2)            # [B, H, O, dh]
            w = torch.softmax(q @ k.transpose(-1, -2) * dh ** -0.5 + bias, -1)
            x = x + at.out_proj((w @ v).transpose(1, 2).reshape(B, O, d))
            x = x + lay.linear2(F.gelu(lay.linear1(lay.norm2(x))))
        return x[bi, oj]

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

    def _globals(self, ob, card, ab):
        """The summary token's input [B, d] (decision, choice, step, the card and ability it concerns, own deck)."""
        A = ab.shape[1]
        gi = ob["glo_i"].long()
        g = (self.glo_lin(ob["glo_f"][:, :self.glo_nf0]) + self.decision(gi[:, 0]) + self.choice(gi[:, 1]) + self.step(gi[:, 2])
             + card[gi[:, 3]] + ab[gi[:, 3], (gi[:, 4] - 1).clamp(0, A - 1)] * (gi[:, 4] > 0).unsqueeze(-1)
             + self.tgt_slot(gi[:, 5].clamp(0, 15)))
        if self.deck is not None:
            if "deck_i" not in ob:
                raise KeyError("an own-deck model needs deck_i / deck_n in its input (exp 099)")
            di, dn = ob["deck_i"].long(), ob["deck_n"].float()          # [B, K]: pool card + 1 (0 empty), copies
            tot = dn.sum(1, keepdim=True)
            mean = (F.embedding(di, card) * dn.unsqueeze(-1)).sum(1) / tot.clamp(min=1)
            g = g + self.deck(mean) * (tot > 0).to(g.dtype)
        return g

    def _encode_packed(self, h, ob):
        """encode() on the packed layout: h [L, d] holds every row's summary token, then every real token, then
        filler rows (L is rounded up so the device sees few shapes). Layer norms, projections and feed-forwards run
        once over all of it; attention runs per length bucket: one gather lays the bucket's rows out padded
        [n_k, T_k] (summary first, as in encode()), padded keys get -inf, and one gather puts every output back.
        Same function as encode() on the padded batch up to float rounding (no position encoding, so only the set
        of keys matters)."""
        L, d = h.shape
        H = self.cfg.heads
        dh = d // H
        gidx, bias, back, shapes = ob["att_idx"], ob["att_bias"], ob["att_back"], ob["att_shapes"]
        for lay in self.trunk.layers:
            at = lay.self_attn
            qkv = F.linear(lay.norm1(h), at.in_proj_weight, at.in_proj_bias)                 # [L, 3d]
            qp = F.embedding(gidx, torch.cat([qkv, qkv.new_zeros(1, 3 * d)], 0))           # [P, 3d] (L: zeros)
            outs, off = [], 0
            for nk, tk in shapes:
                m = nk * tk
                q, k, v = qp[off:off + m].view(nk, tk, 3, H, dh).unbind(2)
                q, k, v = q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2)        # [nk, H, tk, dh]
                w = torch.softmax(q @ k.transpose(-1, -2) * dh ** -0.5 + bias[off:off + m].view(nk, 1, 1, tk), -1)
                outs.append((w @ v).transpose(1, 2).reshape(m, d))
                off += m
            outs.append(h.new_zeros(1, d))                                                   # row P: filler rows
            h = h + at.out_proj(F.embedding(back, torch.cat(outs, 0)))
            h = h + lay.linear2(F.gelu(lay.linear1(lay.norm2(h))))
        return h

    def forward_packed(self, ob: dict, cards=None):
        """forward() on rollout.Batch.packed() input (exp 273): no padded [B, T] tensors. Every per-token step (card
        and ability lookups, pointers, layer norms, projections, feed-forwards) runs once over the real tokens of
        the whole minibatch; only attention is bucketed by length. Host-side index arithmetic replaces the padded
        gathers (pointers, option sources and targets, the source card). Same outputs as forward() up to float
        rounding for pointers inside their row (the encoder only writes those). Training only."""
        if self.incoming_target is not None:
            raise NotImplementedError("packed batches do not support incoming_targets (exp 273)")
        if cards is not None:
            card, ab = cards
        else:
            card, ab = self._cards if (self._cards is not None and not self.training) else self.cards()
        tf, ti = ob["tok_f"], ob["tok_i"].long()                                     # [N, nf], [N, ni]
        B, N, L = ob["glo_f"].shape[0], tf.shape[0], ob["att_back"].shape[0]
        d = card.shape[-1]
        A = ab.shape[1]
        cid = ti[:, 0]
        abil = (ti[:, 3] - 1).clamp(0, A - 1)
        abf = ab.reshape(-1, d)
        x = (F.embedding(cid, card) + self.zone(ti[:, 1]) + self.ctrl(ti[:, 2].clamp(0, 1))
             + self.stack_kind(ti[:, 6]) + self.tok_lin(tf)
             + F.embedding(cid * A + abil, abf) * (ti[:, 3] > 0).unsqueeze(-1))
        pad = torch.cat([self.none[None], x], 0)                                     # global token + 1, 0 none
        gp = ob["tok_ptr"]                                                           # [N, 3]
        x = x + self.ptr_att(F.embedding(gp[:, 0], pad)) * (ti[:, 4] > 0).unsqueeze(-1)
        x = x + self.ptr_blk(F.embedding(gp[:, 1], pad)) * (ti[:, 5] > 0).unsqueeze(-1)
        x = x + self.ptr_tgt(F.embedding(gp[:, 2], pad)) * (ti[:, 7] > 0).unsqueeze(-1)
        if self.inputs3:
            x3 = {k: ob[k] for k in inputs3.KEYS}
            pad0 = torch.cat([pad.new_zeros(1, d), pad[1:]], 0)
            x = self._x3_tokens(x3, pad0, x)
        x = self.tok_norm(x)
        g = self._globals(ob, card, ab)
        if self.inputs3:
            g = self._x3_summary(x3, ob, pad0, card, g)
        h = torch.cat([g, x, x.new_zeros(L - B - N, d)], 0)
        h = self.out_norm(self._encode_packed(h, ob))
        hg, ht = h[:B], h[B:B + N]
        hpool = h.new_zeros(B, d).index_add(0, ob["tok_row"], ht) / ob["ntok"].clamp(min=1).to(h.dtype)[:, None]
        r = ob["opt_i"].long()                                                       # [No, ni], row-major
        bi, oj = ob["opt_bi"], ob["opt_oj"]
        O = ob["opt_o"]
        hp = torch.cat([self.none[None], ht], 0)
        src = F.embedding(ob["opt_ptr"][:, 0], hp)
        tgt = F.embedding(ob["opt_ptr"][:, 1], hp)
        abv = ab[ob["opt_card"], (r[:, 3] - 1).clamp(0, A - 1)] * (r[:, 3] > 0).unsqueeze(-1)
        o = (self.act(r[:, 0]) + self.mode(r[:, 4]) + self.opt_lin(ob["opt_f"]) + self.opt_src(src)
             + self.opt_tgt(tgt) + self.opt_ab(abv))
        if self.opt_attn is not None:
            omask = torch.arange(O, device=r.device)[None] < ob["nopt"][:, None]
            o = self.attend_options(o, bi, oj, omask)
        s = self.score(torch.cat([o, hg[bi]], -1)).squeeze(-1)
        logits = torch.full((B, O), float("-inf"), device=s.device, dtype=s.dtype).index_put((bi, oj), s)
        value = self._value(hg, hpool, self._x3_value(ti, ht, ob["tok_row"], B) if self.inputs3 else None)
        return logits, value

    def forward(self, ob: dict, cards=None):
        """ob: tensors tok_f [B,T,nf], tok_i [B,T,ni], ntok [B], glo_f, glo_i, opt_i [B,O,ni], opt_f, nopt [B].
        cards: precomputed self.cards() output (training: one card-encoder pass shared by several calls).
        Returns option logits [B,O] (-inf past nopt) and value [B] in (-1, 1).
        A packed batch (rollout.Batch.packed, exp 273) goes to forward_packed()."""
        if "att_back" in ob:
            return self.forward_packed(ob, cards)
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
        if self.incoming_target is not None:
            # The encoder has already resolved dirac's object ID to a visible row.
            # Use the reference only as an address for the incoming message.
            target = ti[..., 7]
            valid = tmask & (target > 0) & (target <= ob["ntok"][:, None])
            destination = torch.where(valid, target, 0).unsqueeze(-1).expand(-1, -1, x.shape[-1])
            messages = self.incoming_target(pad[:, 1:])
            incoming = x.new_zeros(pad.shape).scatter_add(1, destination, messages)
            x = x + incoming[:, 1:]
        if self.inputs3:
            x3 = self._x3_lists(ob, np.arange(B) * T)
            pad0 = torch.cat([x.new_zeros(1, x.shape[-1]), pad[:, 1:].reshape(B * T, -1)], 0)
            x = self._x3_tokens(x3, pad0, x.reshape(B * T, -1)).view_as(x)
        x = self.tok_norm(x)
        g = self._globals(ob, card, ab)
        if self.inputs3:
            g = self._x3_summary(x3, ob, pad0, card, g)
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
        if self.opt_attn is not None:
            o = self.attend_options(o, bi, oj, omask)
        s = self.score(torch.cat([o, hg[bi]], -1)).squeeze(-1)
        logits = torch.full((B, O), float("-inf"), device=s.device, dtype=s.dtype).index_put((bi, oj), s)
        extra = None
        if self.inputs3:
            row = torch.arange(B, device=ti.device).repeat_interleave(T)
            extra = self._x3_value(ti.reshape(B * T, -1), h[:, 1:].reshape(B * T, -1), row, B, tmask.reshape(-1))
        value = self._value(hg, hpool, extra)
        return logits, value


def to_tensors(obs: dict, idx, device, tmax=None, omax=None) -> dict:
    """Slice numpy observations to rows idx, trimmed to the longest token and option lists, as tensors."""
    ntok, nopt = obs["ntok"][idx], obs["nopt"][idx]
    T = int(tmax or max(1, ntok.max()))
    O = int(omax or max(1, nopt.max()))
    out = {"tok_f": obs["tok_f"][idx, :T], "tok_i": obs["tok_i"][idx, :T], "ntok": ntok, "glo_f": obs["glo_f"][idx],
           "glo_i": obs["glo_i"][idx], "opt_i": obs["opt_i"][idx, :O], "opt_f": obs["opt_f"][idx, :O], "nopt": nopt}
    if "deck_i" in obs:  # exp 099
        out["deck_i"], out["deck_n"] = obs["deck_i"][idx], obs["deck_n"][idx]
    return {k: torch.from_numpy(np.ascontiguousarray(v)).to(device) for k, v in out.items()}


def save(model: Model, path, extra=None):
    torch.save({"cfg": cfg_dict(model.cfg), "state": model.state_dict(), "extra": extra or {}}, path)


def load(path, spec, tables, device="cpu") -> Model:
    ck = torch.load(path, map_location=device, weights_only=False)
    want = spec.get("dims", {}).get("inputs", 1)  # libraries before 193 encode layout 1
    got = ck["cfg"].get("inputs", 1)
    if got != want:
        raise ValueError(f"{path} was trained on input layout {got}, the Env encodes layout {want} "
                         "(Env extra inputs=...; exp 193)")
    env_pl = bool(spec.get("config", {}).get("plctr", False))  # exp 227
    if bool(ck["cfg"].get("plctr", False)) != env_pl:
        raise ValueError(f"{path} plctr={ck['cfg'].get('plctr', False)} but the Env encodes plctr={env_pl} "
                         "(set ORGANIC_PLCTR=1 for nets converted by convert_227.py; exp 227)")
    if ck["cfg"].get("inputs3") and not spec.get("dims", {}).get("inputs3"):  # exp 271
        raise ValueError(f"{path} reads the V3 inputs: set ORGANIC_INPUTS3=1 and use a library with exp 271")
    m = Model(spec, tables, ModelConfig(**ck["cfg"])).to(device)
    m.load_state_dict(ck["state"])
    return m
