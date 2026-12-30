"""--pack-cards (train_a4.py): the learner's card encoder without its padding.

The card tables have a place for every ability, step and filter that any card could have, and over 98% of the places are empty. The network
computes a vector for each of them, in every minibatch, and then multiplies the empty ones by zero. pack(model) keeps only the filled places,
in the same tables with one row each. The parameters, their names and their order stay the same, so saves and the optimizer's state are
the same with and without it, and a run can switch either way between two legs. The numbers are the same but for rounding.
From the idea and the code of the private repo's PR 9."""
from __future__ import annotations

import torch
import torch.nn.functional as F

from model import CardEncoder

# Read by pack(), then dropped. ab_i stays for its shape; card_f and card_xi have no padding.
PADDED = ("ab_f", "ab_code", "tgt_code", "ins_i", "ins_f", "ins_code", "fx_i", "fx_f", "pred_code", "x2_i", "x2_f", "x2_step")


def pack(model):
    """Changes model.cards in place, on the device it is on. Call it once, on the learner's network."""
    enc = model.cards
    if type(enc) is not CardEncoder:
        raise TypeError(f"pack: {type(enc).__name__}, not a plain CardEncoder")
    dev = enc.ab_i.device
    t = {k: v.cpu() for k, v in enc.named_buffers()}      # packed on the processor: no graphics chip needs to know how

    def keep(name, x):
        enc.register_buffer(name, x.to(dev), persistent=False)

    def places(mask):  # each filled place's row in its packed table; empty places get the row after the last, which is zeros (_and_zero)
        n = int(mask.sum())
        at = torch.full(mask.shape, n)
        at[mask] = torch.arange(n)
        return at

    C, A, S = t["ins_i"].shape[:3]
    on = t["ab_i"][..., 0] > 0                                     # [C, A]
    step = (t["ins_i"][..., 0] > 0) & on.unsqueeze(-1)             # [C, A, S]
    at = places(step)
    last = int(step.flatten(0, 1).any(0).nonzero().max()) + 1 if step.any() else 1
    keep("p_at", on.flatten().nonzero().squeeze(1))                # the filled abilities, in [C * A]
    keep("p_steps", at[on][:, :last])                              # [abilities, last]: rows of the steps
    keep("p_ab_i", t["ab_i"][on])
    keep("p_ab_f", t["ab_f"][on])
    keep("p_ins_i", t["ins_i"][step])
    keep("p_ins_f", t["ins_f"][step])
    if enc.codes:
        keep("p_ab_code", t["ab_code"][on])
        keep("p_ins_code", t["ins_code"][step])
    if enc.card_x:
        fx = t["fx_f"][..., 97] > 0                                # [C, A, 3 + S]: the ability's filters, then its steps'
        fx = fx & torch.cat([on.unsqueeze(-1).expand(C, A, 3), step], -1)
        at_fx = places(fx)
        keep("p_fx_ab", at_fx[on][:, :3])
        keep("p_fx_ins", at_fx[:, :, 3:][step])
        keep("p_fx_i", t["fx_i"][fx])
        keep("p_fx_f", t["fx_f"][fx])
        if enc.codes:
            keep("p_pred_code", t["pred_code"][fx])
    if enc.inputs3:
        row = at.flatten()[t["x2_step"]]
        used = (t["x2_i"][:, 1] > 0) & (row < int(step.sum()))
        keep("p_x2_i", t["x2_i"][used])
        keep("p_x2_f", t["x2_f"][used])
        keep("p_x2_step", row[used])
    for k in PADDED:
        if k in enc._buffers:
            delattr(enc, k)
    enc.__class__ = PackedCards
    return model


def _and_zero(x):
    return F.pad(x, (0, 0, 0, 1))


def _rows(x, at):  # x[at], through index_select: its backward pass is one index_add
    return x.index_select(0, at.flatten()).view(*at.shape, x.shape[-1])


class PackedCards(CardEncoder):
    """What pack() makes of a CardEncoder. forward() is CardEncoder's, on the filled places only."""

    def _x2(self, x):  # x [steps, di]
        xi = self.p_x2_i
        g = (self.x2_kind(xi[:, 1]) + self.x2_sub(xi[:, 2]) + self.x2_sub(xi[:, 3]) + self.x2_cond(xi[:, 4])
             + self.x2_cmp(xi[:, 5]) + self.x2_lin(self.p_x2_f))
        g = self.x2_out(F.gelu(self.x2_mlp(F.gelu(g))))
        return x + torch.zeros_like(x).index_add(0, self.p_x2_step, g.to(x.dtype))

    def _fx(self):  # [filters, di]
        xi = self.p_fx_i
        g = (self.fx_pred(xi[..., 0]) + self.fx_sub(xi[..., 1]) + self.fx_nsub(xi[..., 2]) + self.fx_owner(xi[..., 3])
             + self.fx_word(xi[..., 4]) + self.fx_word(xi[..., 5]) + self.fx_sub(xi[..., 6]) + self.fx_pred(xi[..., 7])
             + self.fx_lin(self.p_fx_f))
        if self.codes:
            g = g + self.c_pred(self.p_pred_code).sum(-2)
        return self.fx_mlp(F.gelu(g))

    def forward(self):
        ii = self.p_ins_i                                          # [steps, 4]
        x = self.op(ii[..., 0]) + self.ref(ii[..., 1]) + self.vkind(ii[..., 2]) + self.ictrl(ii[..., 3]) + self.ins_lin(self.p_ins_f)
        if self.codes:
            x = x + self.c_ext(self.p_ins_code[..., 0]) + self.c_ref(self.p_ins_code[..., 1])
        fx = _and_zero(self._fx()) if self.card_x else None
        if fx is not None:
            x = x + self.fx_ins(_rows(fx, self.p_fx_ins))
        if self.inputs3:
            x = self._x2(x)
        prog = _rows(_and_zero(self.ins_mlp(x)), self.p_steps).sum(1)      # [abilities, di]: the steps of its program
        ai = self.p_ab_i
        a = (self.ab_kind(ai[..., 0]) + self.trig(ai[..., 1]) + self.static(ai[..., 2]) + self.repl(ai[..., 3])
             + self.tgt(ai[..., 4]) + self.actrl(ai[..., 5]) + self.tgt(ai[..., 6]) + self.whose(ai[..., 7])
             + self.ab_lin(torch.cat([self.p_ab_f, prog], -1)))
        if self.codes:
            ac = self.p_ab_code
            a = a + self.c_whose(ac[..., 0]) + self.c_tgt(ac[..., 1:]).sum(-2)
        if fx is not None:
            a = a + self.fx_ab(_rows(fx, self.p_fx_ab).flatten(-2))
        a = self.ab_mlp(F.gelu(a))
        C, A = self.ab_i.shape[:2]
        ab = a.new_zeros(C * A, a.shape[-1]).index_add(0, self.p_at, a).view(C, A, -1)      # [C, A, d]
        c = self.card_lin(self.card_f) + ab.sum(1)
        if self.card_x:
            c = c + self.sub(self.card_xi).sum(1)
        if self.ids is not None:
            w = self.ids.weight
            if self.id_keep is not None:
                w = w * self.id_keep.to(w.dtype).unsqueeze(-1)
            c = c + w
        card = self.card_mlp(F.gelu(c))
        return card * (torch.arange(C, device=card.device) > 0).unsqueeze(-1).float(), ab
