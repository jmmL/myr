"""Exp 271: the training side of the V3 inputs (ORGANIC_INPUTS3=1; the row layout is in gorge-organic/organic/inputs3.go).

A row's summary ints carry up to 6 stack entries (modes, flags, targets) and up to 8 cards the player is sure of, and
most rows have none. host() turns them into short flat lists before the batch goes to the device, so the model does no
work for the empty ones and never waits on the device to count them.
"""
from __future__ import annotations

import numpy as np

NF0, NI0 = 24, 8              # what every network reads: glo_f[:24], glo_i[:8]
HEAD, ENTRIES, ENT_NI, ENT_NF = 9, 6, 11, 19
POOLS = 5
KEYS = ("x3_sf", "x3_sp", "x3_bf", "x3_bp", "x3_kc", "x3_kb")
# value pools by zone code * 2 + controller: my battlefield 0, the opponent's 1, hand 2, stack 3, graveyard and exile 4
POOL_OF = np.array([5, 5, 2, 2, 0, 1, 4, 4, 4, 4, 3, 3, 5, 5, 5, 5], np.int64)


def check_dims(d: dict):
    """The library's V3 layout is this file's (spec dims)."""
    want = {"glo_nf0": NF0, "glo_ni0": NI0, "x3_entries": ENTRIES, "x3_ent_ni": ENT_NI, "x3_ent_nf": ENT_NF,
            "x3_pools": POOLS, "x3_hand": HEAD - 3}
    bad = {k: (d.get(k), v) for k, v in want.items() if d.get(k) != v}
    if bad:
        raise ValueError(f"the library's V3 inputs differ from organic/inputs3.py (library, here): {bad}")


def _pad(n: int, quant: int) -> int:
    return -(-max(n, 1) // quant) * quant


def host(glo_i, ntok, base, quant=64) -> dict:
    """glo_i [B, ni], ntok [B], base [B]: the flat position of each row's first token. Returns, padded with entries that
    do nothing to a multiple of quant (few shapes for the device):
      x3_sf [ns, 19], x3_sp [ns, 5]   stack entries: features; token, second target, three further targets
      x3_bf [nb, 19], x3_bp [nb, 8]   spells being built: features; row, first and second target, three further, two picks
      x3_kc [nk, 8], x3_kb [nk]       rows with known cards: my library's top two then the opponent's hand; the row
    Token pointers are flat position + 1, 0 none; x3_kb and x3_bp[:, 0] are the row, B for padding."""
    x = np.asarray(glo_i)[:, NI0:].astype(np.int64)
    ntok, base, B = np.asarray(ntok, np.int64), np.asarray(base, np.int64), len(x)
    b, e = np.nonzero(np.arange(ENTRIES)[None] < x[:, :1])
    r = x[:, HEAD:].reshape(B, ENTRIES, ENT_NI)[b, e]
    bits = np.concatenate([(r[:, 1:2] >> np.arange(8)) & 1, (r[:, 2:3] >> np.arange(8)) & 1,
                           (r[:, 3:4] >> np.arange(3)) & 1], 1).astype(np.float32)
    ptr = r[:, [0, 4, 5, 6, 7, 8, 9, 10]]
    ptr = np.where((ptr > 0) & (ptr <= ntok[b][:, None]), base[b][:, None] + ptr, 0)
    st, bu = r[:, 0] > 0, r[:, 0] == 0

    def pad(a, fill=0):
        out = np.full((_pad(len(a), quant),) + a.shape[1:], fill, a.dtype)
        out[:len(a)] = a
        return out
    bp = pad(np.concatenate([b[bu][:, None], ptr[bu][:, 1:]], 1))
    bp[int(bu.sum()):, 0] = B
    known = x[:, 1:HEAD]
    kb = np.nonzero(known.any(1))[0]
    return {"x3_sf": pad(bits[st]), "x3_sp": pad(ptr[st][:, [0, 2, 3, 4, 5]]), "x3_bf": pad(bits[bu]), "x3_bp": bp,
            "x3_kc": pad(known[kb]), "x3_kb": pad(kb, B)}
