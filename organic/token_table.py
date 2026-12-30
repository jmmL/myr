"""--token-table: a training row names its card descriptions ("tokens") instead of holding them.

A token is 64 half floats and 8 int16 (144 bytes), a row has about 29 of them, and the same ones come back in nearly every row: of 9.2
million tokens in exp 369's update 1.4% are different. So a chunk of rows keeps each different token once ("tab_f", "tab_i") and every
row's tokens as numbers of that table ("tok_at", int32). gather() joins the tables of an update's chunks, and rollout.DeviceData looks
the tokens up on the device. The arrays the network reads are the same, bit for bit.

Equal tokens are found by a 64-bit hash and then compared in full, so a collision can cost memory but never change a row."""
from __future__ import annotations

import numpy as np

TAB = ("tab_f", "tab_i")
_WORDS = 18   # 64 half floats and 8 int16, as 64-bit words
_MULT = np.random.default_rng(368).integers(1, 2 ** 63, _WORDS, dtype=np.uint64) | np.uint64(1)


def _words(tf, ti):
    if tf.dtype != np.float16 or ti.dtype != np.int16 or tf.shape[1:] != (64,) or ti.shape[1:] != (8,):
        raise ValueError(f"--token-table: tokens of 64 float16 and 8 int16, not {tf.dtype}{tf.shape[1:]} and {ti.dtype}{ti.shape[1:]}")
    w = np.empty((len(tf), _WORDS), np.uint64)
    w[:, :16] = np.ascontiguousarray(tf).view(np.uint64)
    w[:, 16:] = np.ascontiguousarray(ti).view(np.uint64)
    return w


def _hash(w):
    h = np.zeros(len(w), np.uint64)
    for j in range(_WORDS):
        h ^= w[:, j]
        h *= _MULT[j]
        h ^= h >> np.uint64(32)
    return h


def distinct(tf, ti):
    """(first, at): the places of the different tokens, and for every token its number among them."""
    w = _words(tf, ti)
    _, first, at = np.unique(_hash(w), return_index=True, return_inverse=True)
    at = at.reshape(-1)
    odd = np.flatnonzero((w[first[at]] != w).any(1))   # another token with the same hash: kept as it is
    if len(odd):
        at[odd] = len(first) + np.arange(len(odd))
        first = np.concatenate([first, odd])
    return first, at.astype(np.int32)


def pack(rows):
    """One harvest's rows, changed in place."""
    tf, ti = rows.pop("tok_f"), rows.pop("tok_i")
    first, rows["tok_at"] = distinct(tf, ti)
    rows["tab_f"], rows["tab_i"] = tf[first], ti[first]


def _only_used(rows, tab):
    """rows with a table of its own: the entries of tab that they name."""
    named = np.zeros(len(tab["tab_f"]), bool)
    named[rows["tok_at"]] = True
    used = np.flatnonzero(named)
    rows["tok_at"] = (np.cumsum(named, dtype=np.int32) - 1)[rows["tok_at"]]
    for k in TAB:
        rows[k] = tab[k][used]


def gather(takes, gather_takes):
    """gather_takes(takes) (train_a4._gather_takes with its copier) for packed chunks: the update's rows and one table."""
    chunks = [ch for _, chs, _ in takes for ch in chs]
    if not chunks:
        return gather_takes(takes, None)
    sizes = [len(ch["tab_f"]) for ch in chunks]
    tab = {k: np.concatenate([ch.pop(k) for ch in chunks]) for k in TAB}
    first, at = distinct(tab["tab_f"], tab["tab_i"])   # the same token in several chunks
    tab = {k: tab[k][first] for k in TAB}
    for ch, new in zip(chunks, np.split(at, np.cumsum(sizes)[:-1])):
        ch["tok_at"] = new[ch["tok_at"]]
    a = gather_takes(takes, lambda rest: _only_used(rest, tab))
    if a is not None:
        _only_used(a, tab)
    return a


def full(a):
    """The rows as they are without the switch (tests)."""
    out = {k: v for k, v in a.items() if k not in TAB and k != "tok_at"}
    return {**out, "tok_f": a["tab_f"][a["tok_at"]], "tok_i": a["tab_i"][a["tok_at"]]}
