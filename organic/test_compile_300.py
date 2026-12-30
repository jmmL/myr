"""Exp 300: --compile trains as the ordinary learner does, with and without --pick-rows (made-up rows, CPU, no engine;
on a CPU torch.compile records no CUDA graphs, so this checks the shapes, the padding and the maths, not the speed).

  python -m pytest organic/test_compile_300.py      # several minutes: it compiles
"""
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import learner_opts  # noqa: E402,F401
import train_a4  # noqa: E402
import verify_273 as v  # noqa: E402
from rollout import Batch  # noqa: E402


@pytest.fixture(scope="module")
def case():
    a, res = v.toy_rows(1300)   # 512-row minibatches: the last one is partial
    batch = Batch(a)
    adv, ret = train_a4.gae(a, res, 0.95)
    model = v.model_and_opt(None)[0]
    return model, batch, adv, ret, [p.detach().double() for p in model.parameters()]


def one(case, **kw):
    model, batch, adv, ret, _ = case
    args = v.ns(minibatch=512, len_chunks=4, vf=1.0, epochs=2, chunk_backward=True, data_device=True, **kw)
    g, w, st = v.run(model, None, batch, adv, ret, args, "cpu", fused=True)
    return (g, w, st)


def same(case, a, b):
    r = v.compare(case[0], a, b, case[4], 1e-4)
    assert r["ok"], r
    for k in ("pi_loss", "ce", "v_loss", "entropy", "kl", "clip", "ent_played"):
        assert a[2][k] == pytest.approx(b[2][k], rel=1e-4, abs=1e-6), k


@pytest.mark.parametrize("pick", [{}, {"search": False}, {"search": False, "pick_rows": 0.5, "pick_cap": 20.0}], ids=["search", "plain", "picked"])
def test_same_training(case, pick):
    pick = dict(pick)
    if not pick.pop("search", True):
        a = case[1].a
        rec = a["rec"].copy()
        a["rec"] = np.full_like(rec, 2)
    try:
        base = one(case, **pick)
        train_a4._COMPILED.clear()
        got = one(case, compile=1, **pick)
    finally:
        if "rec" in locals():
            case[1].a["rec"] = rec
    same(case, base, got)
    c = got[2]["compile"]
    # made-up rows in tiny chunks vary a lot, so a picked chunk can miss the shapes; it then runs the ordinary way
    assert c["graphs"] <= 8 and c["eager"] <= (0.1 * c["compiled"] if "pick_rows" in pick else 0), c
    if pick:
        assert base[2]["pick"] == got[2]["pick"]


def test_outside_the_shapes_runs_the_ordinary_way(case):
    train_a4._COMPILED.clear()
    one(case, compile=1)
    comp = next(iter(train_a4._COMPILED.values()))
    comp.shapes = {"T": [16], "W": 8, "N": {16: 256}}   # far too small for most chunks
    base = one(case)
    got = one(case, compile=1)
    same(case, base, got)
    c = got[2]["compile"]
    assert c["eager"] > 0 and comp.shapes is None, c   # and new shapes are chosen next time
    again = one(case, compile=1)
    assert again[2]["compile"]["eager"] == 0
    same(case, base, again)


def test_refusals(case):
    for bad in ({"data_device": False}, {"chunk_backward": False}, {"cpu_share": 0.5}, {"split_cost": 1.0}):
        args = v.ns(minibatch=512, len_chunks=4, compile=1, **{"data_device": True, "chunk_backward": True, **bad})
        with pytest.raises(ValueError):
            train_a4._compiled(args)


def test_trainer_start_up():
    """main()'s own --compile checks, which the tests above go round: every option they name must exist. --row-sample 2
    is refused just after them, so the run ends there, with no engine."""
    cmd = [sys.executable, str(Path(__file__).with_name("train_a4.py")), "--run", "x", "--init", "x", "--init-go", "x",
           "--deck-pool", "x", "--compile", "--data-device", "--chunk-backward", "--row-sample", "2"]
    said = subprocess.run(cmd, capture_output=True, text=True, timeout=120).stderr
    assert "--row-sample must be in" in said, said[-800:]
