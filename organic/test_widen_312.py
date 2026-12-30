"""Exp 312: a widened network plays like its source, its new units are no copies, and they get gradients of their own."""
import sys
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from widen_312 import units, verdict, widen, widen_opt  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    from widen_312 import env as make
    try:
        return make()
    except (OSError, AttributeError) as x:
        pytest.skip(f"no engine or decks here: {x}")


@pytest.fixture(scope="module")
def tables(engine):
    return engine.spec, engine.cards()


@pytest.fixture(scope="module")
def nets(engine):
    from grow import sample_obs
    from model import Model, ModelConfig
    e = engine
    torch.manual_seed(5)
    small = Model(e.spec, e.cards(), ModelConfig(d=64, layers=2, heads=4, ff=128))
    wide = widen(small, ModelConfig(d=128, layers=2, heads=8, ff=256), e.spec, e.cards(), 1)
    return small, wide, sample_obs(e, 256)


def rows(o):
    from model import to_tensors
    return to_tensors(o, np.arange(len(o["ntok"])), "cpu", tmax=o["tok_i"].shape[1], omax=o["opt_i"].shape[1])


def test_plays_like_its_source(nets):
    from widen_312 import same_play
    r = same_play(*nets)
    assert r["kl"] < 1e-4 and r["max_value_diff"] < 0.05, r


def train_a_little(m, o):
    """20 steps toward random targets; returns what the added units hold that the old ones do not."""
    t = rows(o)
    want = torch.randn(len(o["ntok"]), generator=torch.Generator().manual_seed(1))
    opt = torch.optim.Adam(m.parameters(), lr=1e-3)
    for _ in range(20):
        m.train()
        m.clear_cache()
        ((m(t)[1] - want) ** 2).mean().backward()
        opt.step()
        opt.zero_grad()
    return units(m, t)["stream after the trunk"]["new_information"]


def test_new_units_learn_something_else(nets, tables):
    """The same training on a network grown by copying (grow.py, the fault this tool avoids) is the yardstick."""
    import copy
    from grow import grow
    small, wide, o = nets
    copied, _ = grow(small, wide.cfg, *tables)
    new, old = train_a_little(copy.deepcopy(wide), o), train_a_little(copied, o)
    assert old < 0.005 and new > 0.01 and new > 5 * old, (new, old)


def test_adam_state_fits(nets):
    small, wide, _ = nets
    opt = torch.optim.Adam(small.parameters(), lr=1e-4)
    sum(p.sum() for p in small.parameters()).backward()
    opt.step()
    new = torch.optim.Adam(wide.parameters(), lr=1e-4)
    new.load_state_dict(widen_opt(opt.state_dict(), small, wide))
    sum(p.sum() for p in wide.parameters()).backward()
    new.step()
    assert all(torch.isfinite(p).all() for p in wide.parameters())


@pytest.mark.parametrize("score, reading", [(0.520, "climbs faster"), (0.509, "no clear lead"), (0.500, "no clear lead"),
                                            (0.495, "clearly behind"), (0.485, "broken")])
def test_verdict(score, reading):
    assert verdict({"mh3": (score + 0.004, 0.0034), "fdn": (score - 0.004, 0.0034)})["reading"] == reading


def test_half_as_wide_again_and_weights_never_trained(tables):
    """96 wide; and Adam without a state for a weight, as exp 347's converter leaves its new vectors: that weight starts afresh."""
    from model import Model, ModelConfig
    small = Model(*tables, ModelConfig(d=64, layers=2, heads=4, ff=128))
    wide = widen(small, ModelConfig(d=96, layers=2, heads=6, ff=192), *tables, 1)
    params = list(small.parameters())
    first = torch.optim.Adam(params, lr=1e-3)
    sum((p ** 2).sum() for p in params).backward()
    first.step()
    sd = first.state_dict()
    del sd["state"][1]
    out = widen_opt(sd, small, wide)
    assert 1 not in out["state"] and len(out["state"]) == len(params) - 1
    opt = torch.optim.Adam(wide.parameters(), lr=1e-3)
    opt.load_state_dict(out)
    sum((p ** 2).sum() for p in wide.parameters()).backward()
    opt.step()   # every weight, with and without a state
    assert len(opt.state) == len(params)
