"""--token-table (token_table.py) against the arrays without it: the same rows and the same tensors, bit for bit (made-up rows, no engine)."""
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rollout  # noqa: E402
import token_table  # noqa: E402
import train_a4  # noqa: E402

ROW = {"glo_f": (24, np.float32), "glo_i": (8, np.int16), "deck_i": (64, np.int16), "deck_n": (64, np.int8)}


def chunk(rng, n, games, kinds):
    nt, no = rng.integers(1, 40, n).astype(np.int16), rng.integers(1, 9, n).astype(np.int16)
    pick = rng.integers(0, len(kinds[0]), int(nt.sum()))
    a = {k: rng.integers(0, 9, (n, w)).astype(t) for k, (w, t) in ROW.items()}
    return {"tok_f": kinds[0][pick], "tok_i": kinds[1][pick], "opt_i": rng.integers(0, 9, (int(no.sum()), 6)).astype(np.int16),
            "opt_f": rng.random((int(no.sum()), 4)).astype(np.float16), **a, "game": rng.choice(games, n).astype(np.int64),
            "act": np.zeros(n, np.int16), "ntok": nt, "nopt": no}


def takes(seed, packed, rounds=2):
    """Two collectors' chunks over two updates; games 0-9 end in the first, the rest in the second."""
    rng = np.random.default_rng(seed)
    f = np.where(rng.random((300, 64)) < 0.04, rng.random((300, 64)), 0).astype(np.float16)
    f[7, 3], f[8, 3] = 0.0, -0.0   # equal as numbers, different as bits: both stay
    kinds = f, rng.integers(0, 900, (300, 8)).astype(np.int16)
    kinds[1][8], f[8, 4:], f[8, :3] = kinds[1][7], f[7, 4:], f[7, :3]
    cols = [SimpleNamespace(lock=threading.Lock(), chunks=[]) for _ in range(2)]
    for r in range(rounds):
        t = []
        for c in cols:
            c.chunks += [chunk(rng, 50, np.arange(20), kinds) for _ in range(3)]
            if packed:
                for ch in c.chunks:
                    if "tok_f" in ch:
                        token_table.pack(ch)
            t.append((c, c.chunks, {g: None for g in range(10 * (r + 1))}))
            c.chunks = []
        yield t


def same(a, b):
    assert set(a) == set(b)
    for k in a:
        assert a[k].dtype == b[k].dtype and a[k].tobytes() == b[k].tobytes(), k


@pytest.mark.parametrize("threads", [0, 1, 2])
def test_same_rows(threads):
    for old, new in zip(takes(1, False), takes(1, True)):
        a, b = train_a4.gather_update(old, threads), train_a4.gather_update(new, threads)
        assert "tok_f" not in b and len(b["tab_f"]) <= 300 and len(np.unique(b["tok_at"])) == len(b["tab_f"])
        same(a, token_table.full(b))
        assert all("tok_at" in ch and len(ch["tab_f"]) <= 300 for c, _, _ in new for ch in c.chunks)


def test_same_tensors():
    a, b = (train_a4.gather_update(next(takes(2, p))) for p in (False, True))
    da, db = (rollout.DeviceRows(rollout.Batch(x), "cpu") for x in (a, b))
    part = np.random.default_rng(0).permutation(len(a["game"]))[:64]
    x, y = da.ob(part, da.rows(part)), db.ob(part, db.rows(part))
    assert set(x) == set(y)
    for k in x:
        assert x[k].dtype == y[k].dtype and torch.equal(x[k], y[k]), k


def test_a_hash_collision_changes_nothing(monkeypatch):
    monkeypatch.setattr(token_table, "_hash", lambda w: np.zeros(len(w), np.uint64))
    ch = chunk(np.random.default_rng(3), 40, np.arange(4), (np.random.default_rng(4).random((50, 64)).astype(np.float16),
                                                             np.arange(400).reshape(50, 8).astype(np.int16)))
    old = {k: v.copy() for k, v in ch.items()}
    token_table.pack(ch)
    same(old, token_table.full(ch))


def test_other_token_layouts_are_refused():
    with pytest.raises(ValueError, match="64 float16"):
        token_table.distinct(np.zeros((3, 65), np.float16), np.zeros((3, 8), np.int16))
