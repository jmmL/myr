"""Exp 307 (--pick-rows): off changes nothing, on keeps the expected gradient (made-up rows, CPU, no engine).

  python -m pytest organic/test_pick_307.py
"""
import sys
from pathlib import Path

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_a4  # noqa: E402
import verify_273 as v  # noqa: E402
from rollout import Batch  # noqa: E402


@pytest.fixture(scope="module")
def case():
    a, res = v.toy_rows(1024)
    a["rec"][:] = 2          # raw self-play rows only
    a["tgt"][:] = -1
    batch = Batch(a)
    adv, ret = train_a4.gae(a, res, 0.95)
    model = v.model_and_opt(None)[0]
    return model, batch, adv, ret


def one(case, seed=0, **kw):
    model, batch, adv, ret = case
    args = v.ns(**{"minibatch": 1024, "len_chunks": 4, "vf": 1.0, "chunk_backward": True, "data_device": True, **kw})
    return v.run(model, None, batch, adv, ret, args, "cpu", fused=True, seed=seed)


def flat(g):
    return torch.cat([x.flatten() for x in g if x is not None])


@pytest.mark.parametrize("frac,cap", [(0.5, 0), (0.33, 0), (0.33, 10), (0.2, 6)])
def test_odds(case, frac, cap):
    _, batch, adv, ret = case
    q = train_a4.pick_odds(batch.a, (adv - adv.mean()) / adv.std(), ret, frac, 0.5, cap)
    assert abs(q.mean() - frac) < 1e-3 and q.max() <= 1 and q.min() > 0
    if cap:
        assert (1 / q).max() <= cap * (1 + 1e-9)


def test_odds_refuse(case):
    _, batch, adv, ret = case
    with pytest.raises(ValueError):
        train_a4.pick_odds(batch.a, adv, ret, 0.1, 0.5, 5)
    with pytest.raises(ValueError):
        train_a4.pick_odds(batch.a, adv * np.nan, ret, 0.5, 0.5)


def test_off_is_the_same_bits(case):
    a, b = one(case, epochs=2), one(case, epochs=2, pick_rows=0.0, pick_cap=20.0)
    assert all(torch.equal(x, y) for x, y in zip(a[1], b[1])) and a[2] == b[2] and "pick" not in a[2]


def test_all_rows_kept_is_the_full_update(case):
    """A share that keeps every row (all chances 1) gives today's update: same shuffles, weights 1."""
    model, batch, adv, ret = case
    full = one(case, epochs=2, minibatch=512)
    orig = train_a4.pick_odds
    train_a4.pick_odds = lambda a, *r: np.ones(len(a["logp"]))
    try:
        got = one(case, epochs=2, minibatch=512, pick_rows=0.5)
    finally:
        train_a4.pick_odds = orig
    assert got[2].pop("pick") == {"kept": 1.0, "max_w": 1.0}
    assert all(torch.equal(x, y) for x, y in zip(full[1], got[1])) and full[2] == got[2]


def test_data_device_same(case):
    a, b = one(case, pick_rows=0.5), one(case, pick_rows=0.5, data_device=False)
    assert torch.allclose(flat(a[0]), flat(b[0]), atol=1e-7) and a[2]["pick"] == b[2]["pick"]


def test_tiny_last_minibatch(case):
    """A 32-row minibatch that keeps no row is skipped, not a crash."""
    for s in range(6):
        assert np.isfinite(one(case, seed=s, minibatch=32, len_chunks=1, pick_rows=0.05)[2]["entropy"])


@pytest.mark.parametrize("ent", [0.01, 2.0])   # 2.0: the entropy bonus dominates, so its weight is tested too
def test_unbiased(case, ent, monkeypatch):
    """The average picked gradient tends to the full one: its error falls as 1 / sqrt(draws); so do the logged stats."""
    kinds, orig = [], train_a4.update

    def update(*a, **k):
        st = orig(*a, **k)
        kinds.append(st["ent_kind_raw"])
        return st
    monkeypatch.setattr(train_a4, "update", update)
    full = one(case, grad_clip=1e9, ent=ent)
    g, stats = flat(full[0]), {k: [] for k in ("pi_loss", "v_loss", "entropy", "kl", "clip")}
    draws = []
    for s in range(48):
        r = one(case, seed=s, grad_clip=1e9, pick_rows=0.33, pick_cap=10.0, ent=ent)
        draws.append(flat(r[0]))
        for k in stats:
            stats[k].append(r[2][k])
        assert 0.25 < r[2]["pick"]["kept"] < 0.41
    d = torch.stack(draws) - g
    per_draw = float(d.pow(2).sum(1).mean())               # squared error of one draw
    of_mean = float(d.mean(0).pow(2).sum()) * len(draws)   # the same if unbiased
    assert 0.5 < of_mean / per_draw < 1.7, (of_mean, per_draw)
    for k, x in stats.items():
        se = np.std(x, ddof=1) / len(x) ** 0.5
        assert abs(np.mean(x) - full[2][k]) < 4 * se + 1e-9, (k, np.mean(x), full[2][k], se)
    k = np.array(kinds)
    z = (k[1:].mean(0) - k[0]) / (k[1:].std(0, ddof=1) / len(draws) ** 0.5)
    assert np.nanmax(np.abs(z)) < 4.5, z


def test_fixed_groups():
    rows = np.arange(100, 130)
    for n, size in ((30, 8), (30, 10), (3, 8), (1, 8), (8, 8)):
        parts, pad = train_a4.fixed_groups(rows[:n], size)
        assert all(len(p) == size for p in parts) and pad < size and len(parts) == -(-n // size)
        assert np.array_equal(np.concatenate(parts)[pad:], rows[:n])


@pytest.mark.parametrize("data_device", [True, False])
@pytest.mark.parametrize("group", [64, 100, 300])   # 300: more than a minibatch keeps
def test_fixed_groups_same_update(case, group, data_device, monkeypatch):
    """Exp 339 (--pick-group): every group has the same size, and the update is the one without it."""
    kw = dict(epochs=2, minibatch=400, pick_rows=0.33, pick_cap=20.0, ent=0.5, data_device=data_device)
    base, sizes, orig = one(case, **kw), [], train_a4._part_loss
    monkeypatch.setattr(train_a4, "_part_loss", lambda m, c, part, *r: (sizes.append(len(part)), orig(m, c, part, *r))[1])
    got = one(case, pick_group=group, **kw)
    assert set(sizes) == {group}
    assert torch.allclose(flat(base[0]), flat(got[0]), rtol=1e-4, atol=1e-6)
    assert all(torch.allclose(x, y, rtol=1e-4, atol=1e-6) for x, y in zip(base[1], got[1]))
    assert base[2]["pick"] == got[2]["pick"]
    for k in ("pi_loss", "v_loss", "entropy", "kl", "clip", "ent_played"):
        assert got[2][k] == pytest.approx(base[2][k], rel=1e-4, abs=1e-6), k


def test_refuses_searched_rows(case):
    a, res = v.toy_rows(256)
    adv, ret = train_a4.gae(a, res, 0.95)
    with pytest.raises(ValueError, match="pick-rows"):
        one((case[0], Batch(a), adv, ret), pick_rows=0.5, minibatch=256)
