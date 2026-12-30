"""Exp 347: a converted network has the same card vectors and file; each effect then has its own vector; later effects don't
disturb it. Needs ORGANIC_LIB (with org_card_codes), GORGE_CARDS, ORGANIC_SET=fdnblbmh3 and, for a real deck, DECK."""
import copy
import os
import sys
from pathlib import Path

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_go  # noqa: E402
from convert_347 import DECKS, convert, effects_in  # noqa: E402
from env import Env  # noqa: E402
from model import Model, ModelConfig, load, save  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    deck = os.environ.get("DECK") or next(DECKS.glob("*.json"), None)
    if deck is None or os.environ.get("ORGANIC_SET") != "fdnblbmh3":
        pytest.skip("no deck, or ORGANIC_SET is not fdnblbmh3")
    e = Env([deck, deck], batch=1)
    if "ins_code_ni" not in e.spec["dims"]:
        pytest.skip("this library has no org_card_codes")
    return e.spec, e.cards()


@pytest.fixture(scope="module")
def nets(engine, tmp_path_factory):
    d = tmp_path_factory.mktemp("c347")
    torch.manual_seed(1)
    m = Model(*engine, ModelConfig(card_x=True, plctr=bool(engine[0]["config"].get("plctr"))))
    opt = torch.optim.Adam(m.parameters(), lr=1e-3)
    step(m, opt)
    save(m, d / "old.pt", {"opt": opt.state_dict()})
    convert(d / "old.pt", d / "new.pt", *engine)
    return d, load(d / "old.pt", *engine), load(d / "new.pt", *engine)


def step(m, opt):
    g = torch.Generator().manual_seed(3)
    card, ab = m.cards()
    ((card * torch.randn(card.shape, generator=g)).sum() + (ab * torch.randn(ab.shape, generator=g)).sum()).backward()
    opt.step()
    opt.zero_grad()


def test_same_file(nets, engine):
    d, old, new = nets
    for m, f in ((old, "old.orgw"), (new, "new.orgw")):
        export_go.write(d / f, m, m.cards.ab_i.shape[1])
    assert (d / "old.orgw").read_bytes() == (d / "new.orgw").read_bytes()


def test_codes_match_the_rows(engine):
    """Every merged id has an exact code, and nothing else does."""
    spec, t = engine
    v = spec["vocab"]
    ext = t["ins_code"][..., 0]
    assert ((ext > 0) == (t["ins_i"][..., 0] == spec["all_ops"]["Ext"])).all() and (ext > 0).any()
    assert np.allclose(t["ins_f"][..., 0][ext > 0] * 5, ext[ext > 0])
    for code, ids, top in ((t["ins_code"][..., 1], t["ins_i"][..., 1], v["ref"]), (t["ab_code"][..., 0], t["ab_i"][..., 7], v["whose"]),
                           (t["ab_code"][..., 1], t["ab_i"][..., 4], v["tgt_kind"]), (t["ab_code"][..., 2], t["ab_i"][..., 6], v["tgt_kind"]),
                           (t["ins_code"][..., 2], t["fx_i"][:, :, 3:, 0], v["pred"]), (t["ins_code"][..., 3], t["fx_i"][:, :, 3:, 7], v["pred"]),
                           (t["tgt_code"][..., 0::2], t["fx_i"][:, :, :3, 0], v["pred"]), (t["tgt_code"][..., 1::2], t["fx_i"][:, :, :3, 7], v["pred"])):
        assert ((code > 0) == (ids == top - 1)).all()
        assert (code[code > 0] >= top - 1).all()


def test_each_effect_learns_alone(nets, engine):
    """A changed vector changes exactly the cards with that effect: two effects never share one."""
    _, _, new = nets
    ext = new.cards.ins_code[..., 0]
    m = copy.deepcopy(new)
    with torch.no_grad():
        base = m.cards()[0]
        for e in effects_in(*engine).values():
            m.cards.c_ext.weight[e] = 1.0
            moved = (m.cards()[0] != base).any(-1)
            m.cards.c_ext.weight[e] = 0.0
            assert moved.any() and torch.equal(moved, (ext == e).flatten(1).any(1))


def test_training_moves_only_used_rows(nets, engine):
    d, _, _ = nets
    m = load(d / "new.pt", *engine)
    opt = torch.optim.Adam(m.parameters(), lr=1e-3)
    opt.load_state_dict(torch.load(d / "new.pt", weights_only=False)["extra"]["opt"])
    was = {k: v.clone() for k, v in m.state_dict().items()}
    names = [k for k, _ in m.named_parameters()]
    held = {names[i] for i in opt.state_dict()["state"]}
    assert not any(k.startswith("cards.c_") for k in held) and "cards.ids.weight" in held
    step(m, opt)
    for name, codes in (("c_ext", m.cards.ins_code[..., 0]), ("c_ref", m.cards.ins_code[..., 1]),
                        ("c_whose", m.cards.ab_code[..., 0]), ("c_tgt", m.cards.ab_code[..., 1:]), ("c_pred", m.cards.pred_code)):
        w = m.state_dict()[f"cards.{name}.weight"]
        moved = set((w != was[f"cards.{name}.weight"]).any(-1).nonzero().flatten().tolist())
        assert moved == set(codes.unique().tolist()) - {0} and moved, name


def with_effect(tables, n):
    """The pool with one more card whose only step is extension effect n."""
    t = {k: np.concatenate([v, v[-1:] * 0]) for k, v in tables.items()}
    t["ab_i"][-1, 0, 0] = 1
    t["ins_i"][-1, 0, 0, 0] = tables["ins_i"][..., 0][tables["ins_code"][..., 0] > 0][0]
    t["ins_f"][-1, 0, 0, 0] = n / 5
    t["ins_code"][-1, 0, 0, 0] = n
    return t


def test_new_effect_later(nets, engine):
    """A network pads for a card with an effect it never saw: old cards keep their vectors, and the effect's number is not
    read as an amount."""
    _, _, new = nets
    spec, tables = engine
    unused = sorted(set(spec["exts"].values()) - set(effects_in(spec, tables).values()))[:2]
    st = {k: v.clone() for k, v in new.state_dict().items()}
    st["cards.ids.weight"] = torch.cat([st["cards.ids.weight"], torch.zeros(1, new.cfg.d)])
    out = []
    for n in unused:
        m = Model(spec, with_effect(tables, n), new.cfg)
        m.load_state_dict(st)
        with torch.no_grad():
            out.append(m.cards()[0])
            assert torch.equal(out[-1][:-1], new.cards()[0])
            m.cards.c_ext.weight[n] = 1.0
            assert not torch.equal(m.cards()[0][-1], out[-1][-1])
    assert torch.equal(out[0][-1], out[1][-1])  # until trained, both read as "some effect", whatever their number


def test_cards_it_never_saw_leave_no_noise(nets, engine):
    """Widened for a new card, or holding one it was never trained on: that card's codes start at zero, its effect is not
    read as an amount, and every trained card keeps its vector."""
    d, old, new = nets
    spec, tables = engine
    used = effects_in(spec, tables)
    fresh = next(n for n in sorted(spec["exts"].values()) if n not in used.values())
    grown = with_effect(tables, fresh)
    op = next(i for i in range(1, spec["vocab"]["op"]) if not (tables["ins_i"][..., 0] == i).any())
    grown["ins_i"][-1, 0, 1, 0] = op
    only = {n: set(np.nonzero((tables["ins_code"][..., 0] == n).any((1, 2)))[0].tolist()) for n in used.values()}
    gone, (card,) = next((n, c) for n, c in only.items() if len(c) == 1)  # an effect one old card has; it was never trained on
    ck = torch.load(d / "old.pt", weights_only=False)
    w = ck["state"]["cards.ids.weight"].clone()
    w[card + 1] = 0
    ck["state"]["cards.ids.weight"], ck["extra"] = torch.cat([w, torch.zeros(1, w.shape[1])]), {}
    torch.save(ck, d / "wide.pt")
    r = convert(d / "wide.pt", d / "wide_new.pt", spec, grown)
    assert r["trained_cards"] == len(tables["card_f"]) - 1
    assert not {fresh, gone} & set(r["ext_amount"].values()) and set(r["ext_amount"].values()) < set(used.values())
    a, b = load(d / "wide.pt", spec, grown), load(d / "wide_new.pt", spec, grown)
    assert (a.cards.op.weight[op] != 0).any() and (b.cards.op.weight[op] == 0).all()
    with torch.no_grad():
        same = (a.cards()[0] == b.cards()[0]).all(-1)
    assert set((~same).nonzero().flatten().tolist()) <= {card + 1, len(tables["card_f"]) + 1}


def test_moved_number_refused(nets, engine):
    """A renumbered or renamed effect is refused, whether or not the network's pool used it; a new one is not."""
    used = next(iter(nets[2].cfg.ext_amount))
    unused = next(k for k in engine[0]["exts"] if k not in nets[2].cfg.ext_amount)
    for name in (used, unused):
        for how in ("move", "rename"):
            spec = copy.deepcopy(engine[0])
            n = spec["exts"].pop(name)
            spec["exts"][name if how == "move" else "Other"] = 1000 if how == "move" else n
            with pytest.raises(ValueError, match="renumbered or renamed"):
                load(nets[0] / "new.pt", spec, engine[1])
    spec = copy.deepcopy(engine[0])
    spec["exts"]["Brand"] = 1000
    m = load(nets[0] / "new.pt", spec, engine[1])
    save(m, nets[0] / "later.pt")  # an effect met after the conversion is guarded from the next save on
    spec["exts"]["Brand"] = 1001
    with pytest.raises(ValueError, match="renumbered or renamed"):
        load(nets[0] / "later.pt", spec, engine[1])


def test_unused_rows_start_at_zero(nets, engine):
    _, old, new = nets
    used = set(np.unique(engine[1]["ins_i"][..., 0]).tolist()) | {0}
    free = [i for i in range(new.cards.op.weight.shape[0]) if i not in used]
    assert free and (new.cards.op.weight[free] == 0).all() and (old.cards.op.weight[free] != 0).any()


def test_old_library_refused(nets, engine):
    with pytest.raises(ValueError, match="org_card_codes"):
        load(nets[0] / "new.pt", engine[0], {k: v for k, v in engine[1].items() if not k.endswith("_code")})
