"""train_a4's --row-sample: the GAE of the sampled rows matches the full batch's (exp 272).

  python -m pytest organic/test_sampled_gae.py -q
"""
from __future__ import annotations

import numpy as np
import pytest

import train_a4 as T


def test_sampled_gae_matches_full_gae():
    rng = np.random.default_rng(3)
    games, seats, vals = [], [], []
    results = {}
    for g in range(50):
        L = int(rng.integers(5, 40))
        games += [g] * L
        seats += list(rng.integers(0, 2, L))
        vals += list(rng.uniform(-1, 1, L))
        results[g] = (int(rng.integers(-1, 2)), int(rng.choice([T.END_NATURAL, T.END_NATURAL, 9])), 10)
    n = len(games)
    full = {"game": np.array(games, np.int64), "seat": np.array(seats, np.int8),
            "value": np.array(vals, np.float32), "seq": np.arange(n, dtype=np.int64) + 1000}
    adv_f, ret_f = T.gae(full, results, 0.95)
    keep = rng.random(n) < 0.2
    # light records arrive in several pieces, out of seq order across pieces
    cut = [0, n // 3, 2 * n // 3, n]
    lights = [{k: v[cut[i]:cut[i + 1]] for k, v in full.items()} for i in (2, 0, 1)]
    a = {"seq": full["seq"][keep]}
    adv, ret, rows_all = T.sampled_gae(lights, a, results, 0.95)
    assert rows_all == n
    np.testing.assert_allclose(adv, adv_f[keep], rtol=1e-6)
    np.testing.assert_allclose(ret, ret_f[keep], rtol=1e-6)
    with pytest.raises(RuntimeError):
        T.sampled_gae(lights, {"seq": np.array([5], np.int64)}, results, 0.95)
