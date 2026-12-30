"""Exps 368 and 369's trainer switches (made-up rows, CPU, no engine): --pad-step, --amp, --idle-wait and the batches of --card-answers.
On a CPU no graph is recorded and nothing sleeps, so this checks the shapes and the maths, not the speed. Most cases trace the network
and its gradients but build no machine code for them (aot_eager); the two called "built" do.

  python -m pytest organic/test_speed_368.py      # about 3 minutes, most of it the two built ones
"""
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gpu_answers  # noqa: E402
import train_a4  # noqa: E402
import verify_273 as v  # noqa: E402
from compiled_learner import choose_shapes  # noqa: E402
from test_compile_300 import case, one, same  # noqa: E402,F401


def comp():
    return next(iter(train_a4._COMPILED.values()))


@pytest.fixture
def raw_rows(case):   # noqa: F811
    a = case[1].a
    rec, a["rec"] = a["rec"], np.full_like(a["rec"], 2)
    train_a4._COMPILED.clear()
    yield
    a["rec"] = rec
    train_a4._COMPILED.clear()


@pytest.fixture(autouse=True)
def traced_only(request, monkeypatch):
    if "built" not in request.node.name:
        full = torch.compile
        monkeypatch.setattr(torch, "compile", lambda f, mode=None: full(f, backend="aot_eager"))


# --- padding lengths ---

def test_lengths():
    ntok, nopt = np.array([3, 9, 30, 31, 70, 71]), np.array([1, 2, 2, 5, 3, 9])
    parts = [np.array([0, 1]), np.array([2, 3]), np.array([4, 5])]
    s = choose_shapes(ntok, nopt, parts, 4, 8)
    assert s["T"] == [16, 32, 72, 80] and s["W"] == 24
    assert all(n >= 2 * 5 for n in s["N"].values()) and set(s["N"]) == set(s["T"])
    assert choose_shapes(ntok, nopt, parts, 4) == choose_shapes(ntok, nopt, parts, 4, 0)
    assert choose_shapes(ntok, nopt, parts, 4)["T"] == [32, 80, 96]


@pytest.mark.parametrize("kw", [{}, {"few_ops": True}, {"few_ops": True, "pick_rows": 0.5, "pick_cap": 20.0},
                                {"few_ops": True, "sync_depth": 1, "idle_wait": True}, {"few_ops": True, "sync_depth": 2}],
                         ids=["plain", "few-ops", "picked", "idle", "built"])
def test_pad_step_same_training(case, raw_rows, kw):   # noqa: F811
    base = one(case, **{k: x for k, x in kw.items() if k.startswith("pick")})
    got = one(case, compile=1, pad_step=8, **kw)
    same(case, base, got)
    c = got[2]["compile"]
    assert len(c["lengths"]) > 4 and all(t % 8 == 0 for t in c["lengths"]), c
    assert c["eager"] <= 0.1 * c["compiled"], c


def test_no_room_at_one_length_takes_the_next(case, raw_rows):   # noqa: F811
    a = case[1].a
    one(case, compile=1, pad_step=8)
    k = comp()
    part = np.argsort(a["ntok"], kind="stable")[:k.rows]
    T, N = k.fit(a, part)
    k.shapes["N"][T] = 1
    T2, _ = k.fit(a, part)
    assert T2 > T
    k.step = 0
    assert k.fit(a, part) is None   # without the switch: as it was


def test_idle_wait_without_compile(case, raw_rows):   # noqa: F811
    same(case, one(case), one(case, idle_wait=True))


# --- 16-bit ---

def flat(g):
    return torch.cat([x.flatten().double() for x in g if x is not None])


@pytest.mark.parametrize("amp,few", [("bfloat16", False), ("float16", False), ("bfloat16", True), ("float16", True), ("float16", True)],
                         ids=["bf16", "f16", "bf16-few-ops", "f16-few-ops", "built"])
def test_amp_is_close(case, raw_rows, amp, few):   # noqa: F811
    base = one(case)
    got = one(case, compile=1, amp=amp, few_ops=few)
    g0, g1 = flat(base[0]), flat(got[0])
    assert torch.isfinite(g1).all() and len(g0) == len(g1)
    cos = float(g0 @ g1 / g0.norm() / g1.norm())
    assert cos > 0.999 and abs(float(g1.norm() / g0.norm()) - 1) < 0.02, (cos, g0.norm(), g1.norm())   # the loss scale is out again
    assert got[2]["compile"]["amp"] == amp and got[2]["compile"]["eager"] == 0
    for k in ("v_loss", "entropy"):
        assert got[2][k] == pytest.approx(base[2][k], rel=0.01), k
    assert ("loss_scale" in got[2]["compile"]) == (amp == "float16")


def test_amp_also_where_a_chunk_does_not_fit(case, raw_rows):   # noqa: F811
    one(case, compile=1, amp="float16", few_ops=True)
    comp().shapes = {"T": [16], "W": 8, "N": {16: 256}}
    base, got = one(case), one(case, compile=1, amp="float16", few_ops=True)
    assert got[2]["compile"]["eager"] > 0
    g0, g1 = flat(base[0]), flat(got[0])
    assert float(g0 @ g1 / g0.norm() / g1.norm()) > 0.999 and abs(float(g1.norm() / g0.norm()) - 1) < 0.02


def test_a_step_that_overflows_is_left_out(case, raw_rows):   # noqa: F811
    one(case, compile=1, amp="float16")
    k = comp()
    k.scaler = torch.amp.GradScaler("cpu", init_scale=2.0 ** 120, backoff_factor=2.0 ** -112)   # the first step can't but overflow
    got = one(case, compile=1, amp="float16")
    assert got[2]["compile"]["loss_scale"] == 2.0 ** 8
    assert all(torch.isfinite(w).all() for w in got[1])
    assert any((w != w0).any() for w, w0 in zip(got[1], case[4]))   # the later steps count


def test_16_bit_that_never_fits_stops_the_run(case, raw_rows):   # noqa: F811
    one(case, compile=1, amp="float16")
    comp().scaler = torch.amp.GradScaler("cpu", init_scale=2.0 ** 120, backoff_factor=2.0 ** -125)
    with pytest.raises(FloatingPointError, match="loss scale"):
        one(case, compile=1, amp="float16")


def test_refusals():
    for bad in ({"amp": "float16", "board": 0.1}, {"amp": "bfloat16", "compile": 0, "few_ops": True}, {"amp": "float16", "ref_beta": 0.1}):
        args = v.ns(**{"minibatch": 512, "len_chunks": 4, "compile": 1, "data_device": True, "chunk_backward": True, **bad})
        with pytest.raises(ValueError):
            train_a4._compiled(args)


@pytest.mark.parametrize("flags,said", [(["--pad-step", "8"], "--pad-step"), (["--amp", "float16"], "--amp"),
                                        (["--answer-device", "auto"], "--answer-device"),
                                        (["--card-answers", "--row-sample", "0.5"], "--card-answers")])
def test_trainer_refuses(flags, said):
    cmd = [sys.executable, str(Path(__file__).with_name("train_a4.py")), "--run", "x", "--init", "x", "--init-go", "x", "--deck-pool", "x", *flags]
    err = subprocess.run(cmd, capture_output=True, text=True, timeout=120).stderr
    assert f"error: {said}" in err, err[-600:]


# --- joined batches of --card-answers ---

def asks(batch, rows):
    """Rows as Env.step_ask() hands them over: padded to their own longest."""
    ob = batch.tensors_host(rows)
    n, T, O = len(rows), int(batch.a["ntok"][rows].max()), int(batch.a["nopt"][rows].max())
    out = {k: np.asarray(ob[k][:, :T] if k in ("tok_f", "tok_i") else ob[k][:, :O] if k in ("opt_i", "opt_f") else ob[k])
           for k in ("tok_f", "tok_i", "opt_i", "opt_f", "glo_f", "glo_i")}
    out = {k: x.astype(np.float32 if k.endswith("_f") else np.int32) for k, x in out.items()}
    return {**out, "ntok": batch.a["ntok"][rows].astype(np.int32), "nopt": batch.a["nopt"][rows].astype(np.int32), "model": np.zeros(n, np.int32)}


def by_itself(model, ob):
    net = model.eval()
    with torch.inference_mode():
        lg, val = net({k: torch.from_numpy(x) for k, x in ob.items() if k != "model"}, cards=net.cards())
    return torch.where(torch.isneginf(lg), -30.0, lg).numpy(), val.numpy()


def test_joined_batches_answer_each_caller(case):   # noqa: F811
    model, batch = case[0], case[1]
    who = gpu_answers.Answerer(model, "cpu")
    r = np.random.default_rng(4)
    questions = [asks(batch, r.permutation(batch.n)[:k]) for k in (1, 40, 7, 64, 3, 20)]
    got, want = [None] * len(questions), [by_itself(model, q) for q in questions]
    who.lock.acquire()   # the card is busy: every question but none answered yet
    ths = [threading.Thread(target=lambda i=i: got.__setitem__(i, who.answer(questions[i]))) for i in range(len(questions))]
    for t in ths:
        t.start()
    while len(who.waiting) < len(questions):
        time.sleep(0.01)
    who.lock.release()
    for t in ths:
        t.join(60)
    assert who.n_calls == 1 and who.n_asked == 6 and who.n_rows == 135
    for (lg, val), (lg0, val0) in zip(got, want):
        assert lg.shape == lg0.shape and np.allclose(lg, lg0, atol=2e-5) and np.allclose(val, val0, atol=2e-6)
    small = who.answer(questions[0])   # a smaller batch in the same buffers
    assert np.allclose(small[0], want[0][0], atol=2e-5)


def test_many_threads(case):   # noqa: F811
    model, batch = case[0], case[1]
    who = gpu_answers.Answerer(model, "cpu")
    bad = []

    def ask(seed):
        r = np.random.default_rng(seed)
        for _ in range(12):
            q = asks(batch, r.permutation(batch.n)[:int(r.integers(1, 30))])
            lg, val = who.answer(q)
            lg0, val0 = by_itself(who.net, q)
            if lg.shape != lg0.shape or not np.allclose(lg, lg0, atol=2e-5) or not np.allclose(val, val0, atol=2e-6):
                bad.append(seed)
    ths = [threading.Thread(target=ask, args=(s,)) for s in range(5)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(120)
    assert not bad and who.n_asked == 60 and who.n_calls <= 60 and not who.waiting


def test_new_weights_and_left_out_vectors(case):   # noqa: F811
    import copy
    model, q = copy.deepcopy(case[0]), asks(case[1], np.arange(20))
    who = gpu_answers.Answerer(model, "cpu")
    old = who.answer(q)[0]
    with torch.no_grad():
        for p in model.parameters():
            p.mul_(1.1)
        model.cards.ids.weight.normal_()   # they start at 0
    assert np.array_equal(who.answer(q)[0], old)   # a copy
    who.update(model)
    now = who.answer(q)[0]
    assert np.allclose(now, by_itself(model, q)[0], atol=2e-5) and not np.allclose(now, old, atol=1e-3)
    model.cards.id_keep = (torch.rand(model.cards.ids.weight.shape[0]) > 0.5).float()   # --id-drop
    who.update(model)
    assert np.allclose(who.answer(q)[0], by_itself(model, q)[0], atol=2e-5) and not np.allclose(who.answer(q)[0], now, atol=1e-3)


def test_a_failure_reaches_every_caller(case):   # noqa: F811
    who = gpu_answers.Answerer(case[0], "cpu")
    who.net = None
    q, said = asks(case[1], np.arange(3)), []

    def ask():
        try:
            who.answer(q)
        except RuntimeError as ex:
            said.append(str(ex))
    who.lock.acquire()
    ths = [threading.Thread(target=ask) for _ in range(3)]
    for t in ths:
        t.start()
    while len(who.waiting) < 3:
        time.sleep(0.01)
    who.lock.release()
    for t in ths:
        t.join(30)
    assert len(said) == 3 and all("--card-answers" in s for s in said)


def test_device():
    assert gpu_answers.device_for("", "cuda") == "cuda" and gpu_answers.device_for("cuda:1", "cuda") == "cuda:1"
    assert gpu_answers.device_for("auto", "cpu") == "cpu"
