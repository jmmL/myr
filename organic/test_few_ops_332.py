"""Exp 332: --few-ops trains as the ordinary learner does (made-up rows, CPU, no engine), and starts far fewer operations.

  python -m pytest organic/test_few_ops_332.py      # a few minutes: it compiles
"""
import sys
from pathlib import Path

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import learner_opts  # noqa: E402
import train_a4  # noqa: E402
import few_ops  # noqa: E402
from few_ops import Store, chunk_rows  # noqa: E402
from compiled_learner import pad_rows  # noqa: E402
from model import Model  # noqa: E402
from rollout import DeviceRows  # noqa: E402
from test_compile_300 import case, one, same  # noqa: E402,F401
import verify_273 as v  # noqa: E402
from rollout import Batch  # noqa: E402


def test_padding_is_the_same():
    a, _ = v.toy_rows(500)
    dd = DeviceRows(Batch(a), "cpu", act=a["act"].astype(np.int64))
    old = {k: x.clone() for k, x in dd.flat.items()}
    part = np.random.default_rng(3).permutation(500)[:64]
    T, W, N = 96, 40, int(a["nopt"][part].sum()) + 37
    want, _ = pad_rows(dd, part, T, W, N)
    st = Store()
    st.fill(dd)
    got = chunk_rows(st, torch.from_numpy(part), T, W, N)
    assert set(want) == set(got)
    for k in want:
        assert want[k].dtype == got[k].dtype and torch.equal(want[k], got[k]), k
    assert all(torch.equal(old[k], dd.flat[k]) for k in old)   # what the ordinary path reads is unchanged


def test_store_keeps_its_place_and_drops_what_is_gone():
    st, at = Store(), None
    for n, extra in ((500, True), (450, False), (1500, False)):
        a, _ = v.toy_rows(n, seed=n)
        more = {"rw": np.ones(n, np.float32)} if extra else {}
        dd = DeviceRows(Batch(a), "cpu", act=a["act"].astype(np.int64), **more)
        st.fill(dd)
        assert ("t_rw" in st._buffers) == extra
        assert np.array_equal(dd.flat["tok_f"].numpy(), a["tok_f"]) and np.array_equal(dd.t["act"].numpy(), a["act"])
        now = st._buffers["tok_f"].data_ptr()
        if n == 450:
            assert now == at and st.grown == 0
        at = now
    assert st.grown > 0


def test_embed_select_leaves_the_padding_row_alone():
    w = torch.randn(7, 3, dtype=torch.float64, requires_grad=True)
    i = torch.tensor([[0, 2, 2], [5, 0, 6]])
    plain, g = torch.nn.functional.embedding, []
    for patched in (False, True):
        for pad in (0, -1):
            if patched:
                learner_opts.patch_embed_select(padding=True)
            try:
                out = torch.nn.functional.embedding(i, w, pad)
            finally:
                torch.nn.functional.embedding = plain
            g.append((out.detach(), torch.autograd.grad((out ** 2).sum(), w)[0]))
    for (o1, g1), (o2, g2) in zip(g[:2], g[2:]):
        assert torch.equal(o1, o2) and torch.allclose(g1, g2) and g2.any()
    assert not g[2][1][0].any() and not g[3][1][6].any()


def test_embed_select_without_few_ops_is_as_it_was():
    """Its lookups with a padding row stay PyTorch's own; those without go through index_select."""
    w, i = torch.randn(7, 3, requires_grad=True), torch.tensor([[0, 2]])
    plain = torch.nn.functional.embedding
    learner_opts.patch_embed_select()
    try:
        names = [torch.nn.functional.embedding(i, w, pad).grad_fn.name() for pad in (0, None)]
    finally:
        torch.nn.functional.embedding = plain
    assert names[0] == plain(i, w, 0).grad_fn.name() and names[1] != names[0]


CASES = {"search": {}, "plain": {"plain": 1}, "picked": {"plain": 1, "pick_rows": 0.5, "pick_cap": 20.0},
         "sync-depth": {"plain": 1, "sync_depth": 2}, "grouped": {"compile": 0}, "grouped-picked": {"compile": 0, "plain": 1, "pick_rows": 0.5, "pick_cap": 20.0}, "joined": {"compile": 0, "join": True},
         "all-on": {"plain": 1, "sync_depth": 2, "patches": 1}}


@pytest.mark.parametrize("name", CASES)
def test_same_training(case, name, monkeypatch):   # noqa: F811
    kw = dict(CASES[name])
    if kw.pop("join", 0):   # the Mac's way of adding, on this CPU
        monkeypatch.setattr(few_ops.Grouped, "join", True)
    a, rec = case[1].a, case[1].a["rec"]
    if kw.pop("plain", 0):
        a["rec"] = np.full_like(rec, 2)
    patches, comp = kw.pop("patches", 0), kw.pop("compile", 1)
    keep = Model.encode, Model.attend_options, torch.nn.functional.embedding
    try:
        base = one(case, **{k: x for k, x in kw.items() if k != "sync_depth"})
        if patches:
            learner_opts.patch_sdpa()
            learner_opts.patch_embed_select(padding=True)
        train_a4._COMPILED.clear()
        got = one(case, compile=comp, few_ops=True, **kw)
        again = one(case, compile=comp, few_ops=True, **kw)   # the same buffers, filled a second time
    finally:
        a["rec"] = rec
        Model.encode, Model.attend_options, torch.nn.functional.embedding = keep
    same(case, base, got)
    same(case, got, again)
    c = got[2]["compile"]
    if not comp:
        assert c["few_ops"] and not c["compiled"] and c["eager"]
        return
    assert c["few_ops"] and c["eager"] <= (0.1 * c["compiled"] if "pick_rows" in kw else 0), c
    assert again[2]["compile"]["grown"] == 0, again[2]["compile"]


def test_outside_the_shapes_runs_the_ordinary_way(case):   # noqa: F811
    train_a4._COMPILED.clear()
    one(case, compile=1, few_ops=True)
    comp = next(iter(train_a4._COMPILED.values()))
    comp.shapes = {"T": [16], "W": 8, "N": {16: 256}}   # far too small for most chunks
    base, got = one(case), one(case, compile=1, few_ops=True)
    same(case, base, got)
    assert got[2]["compile"]["eager"] > 0, got[2]["compile"]
