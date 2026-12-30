"""Exp 300: the learner's switches give the same losses and gradients as today's code (made-up rows, CPU, no engine).

  python -m pytest organic/test_learner_300.py
"""
import sys
from pathlib import Path

import numpy as np
import pytest
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent))
import learner_opts  # noqa: E402
import train_a4  # noqa: E402
import verify_273 as v  # noqa: E402
from rollout import Batch  # noqa: E402


@pytest.fixture(scope="module")
def case():
    a, res = v.toy_rows(2048)
    batch = Batch(a)
    adv, ret = train_a4.gae(a, res, 0.95)
    model = v.model_and_opt(None)[0]
    return model, batch, adv, ret, [p.detach().double() for p in model.parameters()]


def one(case, chunks=8):
    model, batch, adv, ret, _ = case
    args = v.ns(minibatch=2048, len_chunks=chunks, vf=1.0, chunk_backward=True, data_device=True)
    return v.run(model, None, batch, adv, ret, args, "cpu", fused=True)


def check(case, a, b):
    r = v.compare(case[0], a, b, case[4], 1e-4)
    assert r["ok"], r


@pytest.mark.parametrize("chunks", [4, 2])
def test_fewer_length_groups(case, chunks):
    check(case, one(case), one(case, chunks))


def test_embed_select(case, monkeypatch):
    base = one(case)
    orig = F.embedding
    monkeypatch.setattr(F, "embedding", orig)   # restored after the test
    learner_opts.patch_embed_select()
    assert F.embedding is not orig
    check(case, base, one(case))
    check(case, base, one(case, 4))
    w = torch.randn(5, 3, requires_grad=True)
    i = torch.tensor([[0, 4], [4, 1]])
    assert torch.equal(F.embedding(i, w), orig(i, w))
    g, = torch.autograd.grad(F.embedding(i, w).sum(), w)
    assert torch.equal(g, torch.autograd.grad(orig(i, w).sum(), w)[0])
