"""4.1 of the 27 Dec review: the pull toward a frozen copy (--ref-beta), the per-kind entropy weights (--ent-floor), games against frozen
opponents (--pool-share) and the second reading (--id-consist) train the same with the speed switches as without (made-up rows, CPU, no engine).

  python -m pytest organic/test_fast_variety.py      # several minutes: it compiles
"""
import copy
import sys
from pathlib import Path

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_327  # noqa: E402
import learner_opts  # noqa: E402
import train_a4  # noqa: E402
import verify_273 as v  # noqa: E402
from model import Model  # noqa: E402
from rollout import Batch  # noqa: E402
from verify_244 import Recorder  # noqa: E402

ALPHA = np.linspace(0.01, 0.3, train_a4.NK).astype(np.float32)   # as --ent-floor leaves them: another weight for each kind


def shaken(model, seed):
    """Another network of the same kind, so that a pull toward it has something to do."""
    m = copy.deepcopy(model)
    r = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for p in m.parameters():
            p.add_(torch.randn(p.shape, generator=r) * 0.05)
    return m.eval()


@pytest.fixture(scope="module")
def case():
    a, res = v.toy_rows(1300)
    a["rec"][:] = 2
    a["tgt"][:] = -1
    a["glo_f"][:, 0] = (np.arange(1300) % 40 // 3) / 20   # turn numbers that rise within a game, for --board
    a["tok_i"][:, 2] %= 2   # a controller is one of two
    model = v.model_and_opt(None)[0]
    with torch.no_grad():   # as large as trained ones, so that leaving some out shows
        model.cards.ids.weight.mul_(30)
    adv, ret = train_a4.gae(a, res, 0.95)
    return model, Batch(a), adv, ret, [p.detach().double() for p in model.parameters()], shaken(model, 1), res


def one(case, ref=False, anchor=False, board=False, one_seat=False, **kw):
    model0, batch, adv, ret, _, other, res = case
    if one_seat:   # against a frozen opponent only the learner's rows are kept
        keep = batch.a["seat"] == (batch.a["game"] % 2)
        batch, adv, ret = batch.select(keep), adv[keep], ret[keep]
    args = v.ns(**{"minibatch": 512, "len_chunks": 4, "vf": 1.0, "epochs": 2, "chunk_backward": True, "data_device": True, "board": float(board), **kw})
    model = copy.deepcopy(model0)
    opt = torch.optim.Adam(model.parameters(), lr=7.5e-5, eps=1e-5, fused=True)
    params = list(model.parameters())
    rec = Recorder(opt, params)
    heads = None
    if board:
        heads = board_327.BoardHeads(model, False, 1e-3).to("cpu")
        heads.take(batch.a, res)
    train_a4._ID_ANCHOR = copy.deepcopy(other) if anchor else None
    if anchor:
        train_a4._ID_ANCHOR.set_cache()
    np.random.seed(0)
    torch.manual_seed(0)
    try:
        st = train_a4.update(model, None, copy.deepcopy(other) if ref else None, opt, batch, adv, ret, None, args, "cpu", None, ALPHA,
                             **({"board": heads} if board else {}))
    finally:
        train_a4._ID_ANCHOR = None
    ent = st.pop("ent_kind_raw")
    return rec.first, [p.detach().double() for p in params], st, ent


def same(case, a, b):
    r = v.compare(case[0], a[:3], b[:3], case[4], 1e-4)
    assert r["ok"], r
    for k in ("pi_loss", "v_loss", "entropy", "kl", "ref_kl", "id_kl", "id_v", "clip"):
        assert a[2][k] == pytest.approx(b[2][k], rel=1e-4, abs=1e-6), k
    np.testing.assert_allclose(a[3], b[3], rtol=1e-3, atol=1e-6)
    if "board" in a[2]:
        assert a[2]["board"] == pytest.approx(b[2]["board"], rel=1e-3)
    assert a[2].get("pick") == b[2].get("pick")


PICK = {"pick_rows": 0.5, "pick_cap": 20.0}
WANT = {"ref": dict(ref=True, ref_beta=0.5), "ref-picked": dict(ref=True, ref_beta=0.5, **PICK),
        "ref-board-one-seat": dict(ref=True, ref_beta=0.5, board=True, one_seat=True),
        "anchor": dict(anchor=True, id_consist=1.0, id_drop=0.4), "own-target-picked": dict(id_consist=1.0, **PICK),
        "all": dict(ref=True, ref_beta=0.5, anchor=True, id_consist=1.0, **PICK)}


@pytest.mark.parametrize("fast", ["compile", "few_ops", "both"])
@pytest.mark.parametrize("name", WANT)
def test_same_training(case, name, fast):
    kw = dict(WANT[name])
    on = {"compile": {"compile": 1}, "few_ops": {"few_ops": True}, "both": {"compile": 1, "few_ops": True, "sync_depth": 2}}[fast]
    base = one(case, **kw)
    assert (base[2]["ref_kl"] > 1e-4) == bool(kw.get("ref")) and (base[2]["id_kl"] > 1e-6) == bool(kw.get("id_consist")), base[2]
    train_a4._COMPILED.clear()
    keep = Model.encode, Model.attend_options, torch.nn.functional.embedding
    try:
        if fast == "both":   # the L4's settings
            learner_opts.patch_sdpa()
            learner_opts.patch_embed_select(padding=True)
        got = one(case, **kw, **on)
    finally:
        Model.encode, Model.attend_options, torch.nn.functional.embedding = keep
    same(case, base, got)
    if on.get("compile"):
        c = got[2]["compile"]
        assert c["compiled"] and c["eager"] <= (0.1 * c["compiled"] if "pick_rows" in kw else 0), c


def test_a_chunk_outside_the_shapes(case):
    kw = dict(WANT["all"], compile=1, few_ops=True)
    base = one(case, **WANT["all"])
    train_a4._COMPILED.clear()
    one(case, **kw)
    next(iter(train_a4._COMPILED.values())).shapes = {"T": [16], "W": 8, "N": {16: 256}}
    got = one(case, **kw)
    assert got[2]["compile"]["eager"]
    same(case, base, got)


def test_picked_pull_is_unbiased(case):
    """The average picked gradient of the two pulls tends to the one of all rows."""
    kw = dict(ref=True, ref_beta=5.0, anchor=True, id_consist=5.0, id_drop=0.4, minibatch=2048, epochs=1, grad_clip=1e9)
    flat = lambda g: torch.cat([x.flatten() for x in g if x is not None])   # noqa: E731
    full, d, orig = flat(one(case, **kw)[0]), [], np.random.seed
    for s in range(24):
        np.random.seed = lambda _, s=s: orig(s)
        try:
            d.append(flat(one(case, **kw, pick_rows=0.33, pick_cap=10.0)[0]) - full)
        finally:
            np.random.seed = orig
    d = torch.stack(d)
    ratio = float(d.mean(0).pow(2).sum()) * len(d) / float(d.pow(2).sum(1).mean())
    assert 0.4 < ratio < 1.9, ratio
