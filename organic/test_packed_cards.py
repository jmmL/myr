"""packed_cards.pack gives the same card vectors and gradients as computing every empty place, and drops the big tables."""
import copy
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model as M  # noqa: E402
import packed_cards as P  # noqa: E402

V = {k: 9 for k in ("op", "ref", "vkind", "ctrl", "ab_kind", "trig", "static", "repl", "tgt_kind", "whose", "sub", "pred", "owner", "word",
                    "x2", "ext", "code")}
DIMS = {"ins_nf": 5, "ab_nf": 6, "card_nf": 7, "fx_nf": 99, "x2_nf": 4}
C, A, S = 23, 4, 6


def packed(enc):
    P.pack(SimpleNamespace(cards=enc))
    return enc


def tables(seed, gaps):
    r = np.random.default_rng(seed)

    def ints(*shape):
        return r.integers(0, 9, shape).astype(np.int32)

    def floats(*shape):
        return r.normal(size=shape).astype(np.float32)

    t = {"card_f": floats(C, 7), "ab_i": ints(C, A, 8), "ab_f": floats(C, A, 6), "ins_i": ints(C, A, S, 4), "ins_f": floats(C, A, S, 5),
         "card_xi": ints(C, 3), "fx_i": ints(C, A, 3 + S, 8), "fx_f": floats(C, A, 3 + S, 99), "ab_code": ints(C, A, 3),
         "ins_code": ints(C, A, S, 4), "tgt_code": ints(C, A, 6)}
    t["fx_f"][..., 97] = r.random((C, A, 3 + S)) < 0.3
    if gaps:                                       # filled slots anywhere, also steps of an ability that isn't there
        t["ab_i"][..., 0] *= r.random((C, A)) < 0.5
        t["ins_i"][..., 0] *= r.random((C, A, S)) < 0.4
    else:                                          # as the engine writes them: the first few
        t["ab_i"][..., 0] = np.arange(A) < r.integers(0, A, (C, 1))
        t["ins_i"][..., 0] = np.arange(S) < r.integers(0, S - 1, (C, A, 1))
    at = np.sort(r.choice(C * A * S, 40, replace=False)).astype(np.int32)
    t["x2_i"] = np.concatenate([at[:, None], ints(40, 5)], 1)
    t["x2_f"] = floats(40, 4)
    return t


@pytest.mark.parametrize("gaps", [False, True])
@pytest.mark.parametrize("parts", [{}, {"card_x": True}, {"codes": True}, {"card_x": True, "codes": True},
                                   {"card_x": True, "codes": True, "inputs3": True, "c_legacy_rows": 5}])
def test_same_vectors_and_gradients(parts, gaps):
    spec = {"vocab": V, "dims": DIMS, "exts": {"a": 1, "b": 2}}
    torch.manual_seed(1)
    nets = [M.CardEncoder(spec, M.ModelConfig(**parts), tables(3, gaps)).double() for _ in range(2)]
    with torch.no_grad():                          # the newer parts start at zero and would hide a fault
        for p in nets[0].parameters():
            p.normal_(std=0.3)
    nets[1].load_state_dict(nets[0].state_dict())
    packed(nets[1])
    assert list(nets[0].state_dict()) == list(nets[1].state_dict())
    assert [k for k, _ in nets[0].named_parameters()] == [k for k, _ in nets[1].named_parameters()]
    nets[1].load_state_dict(nets[0].state_dict())   # also after packing
    nets[1] = copy.deepcopy(nets[1])
    out = [n() for n in nets]
    for a, b in zip(*out):
        assert a.abs().max() > 0 and torch.allclose(a, b, rtol=1e-9, atol=1e-9)
        assert ((a == 0) == (b == 0)).all()        # an empty ability's vector stays exactly zero
    w = [torch.randn_like(x) for x in out[0]]
    for o in out:
        sum((x * y).sum() for x, y in zip(o, w)).backward()
    for (k, p), q in zip(nets[0].named_parameters(), nets[1].parameters()):
        assert (p.grad is None) == (q.grad is None), k
        assert p.grad is None or torch.allclose(p.grad, q.grad, rtol=1e-9, atol=1e-9), k


def test_the_padded_tables_are_dropped():
    spec = {"vocab": V, "dims": DIMS, "exts": {}}
    m = packed(M.CardEncoder(spec, M.ModelConfig(card_x=True, codes=True), tables(3, False)))
    assert not set(P.PADDED) & set(dict(m.named_buffers()))
    assert not [k for k in m.state_dict() if k.startswith("p_")]


def test_cards_without_abilities():
    t = tables(3, False)
    t["ab_i"][..., 0] = 0
    card, ab = packed(M.CardEncoder({"vocab": V, "dims": DIMS, "exts": {}}, M.ModelConfig(card_x=True, codes=True), t))()
    assert (ab == 0).all() and torch.isfinite(card).all()
