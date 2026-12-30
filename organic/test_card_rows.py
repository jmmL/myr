"""card_rows.py: old cards read as before, new ones from the engine, and the wider network. No engine needed but for the last test."""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_rows as C  # noqa: E402

POOL = "fdnblbmh3"


def kept():
    z = np.load(C.KEPT[POOL])
    return [str(x) for x in z["names"]], z["keep"], {k: z[k].copy() for k in C.KEYS}


def wider(tables, add):
    return {k: np.concatenate([v, np.full((add, *v.shape[1:]), 7, v.dtype)]) for k, v in tables.items()}


def test_the_kept_rows_are_the_ones_of_334s_engine():
    names, keep, tables = kept()
    assert len(names) == 941 and C.sha(tables) == C.SAME[POOL]
    closed = {n for n, k in zip(names, keep) if not k}
    assert {"Ajani, Nacatl Pariah", "Ajani, Nacatl Avenger", "Grist, the Plague Swarm", "Ral, Leyline Prodigy", "Six"} <= closed
    assert not closed & {"Forest", "Guide of Souls", "Tamiyo, Seasoned Scholar", "Phlage, Titan of Fire's Fury"}


def test_old_cards_read_as_before_and_new_ones_from_the_engine():
    names, keep, tables = kept()
    now = wider(tables, 2)
    old, shut = names.index("Guide of Souls"), names.index("Six")
    now["ins_f"][[old, shut]] += 0.2
    changed = now["ins_f"][shut].copy()
    assert C.restore(POOL, [*names, "New A", "New B"], now) == ["Guide of Souls"]
    assert (now["ins_f"][old] == tables["ins_f"][old]).all() and (now["ins_f"][shut] == changed).all()
    assert all((now[k][-2:] == 7).all() and (now[k][:-2][keep] == tables[k][keep]).all() for k in C.KEYS)


def test_a_changed_rule_is_not_hidden():
    names, _, tables = kept()
    now = wider(tables, 1)
    i = names.index("Guide of Souls")
    place = np.isin(now["ins_i"][:-1, ..., 0], C.PLACES[2])
    now["ins_f"][:-1, ..., 2][place] += 0.2
    assert place[i].any() and C.rules_changed(POOL, [*names, "New"], now) == []      # places in a shared list
    now["ins_f"][names.index("Boltwave"), ..., 0] += 0.2
    assert C.rules_changed(POOL, [*names, "New"], now) == ["Boltwave"]               # an amount
    now["ins_f"][names.index("Boltwave")] = tables["ins_f"][names.index("Boltwave")]
    codes = {k: np.load(C.KEPT[POOL])[k].copy() for k in C.CODES}
    codes["ins_code"][names.index("Dawn's Truce")] += 1
    assert C.rules_changed(POOL, [*names, "New"], {**now, **wider(codes, 1)}) == ["Dawn's Truce"]
    now["ab_i"][i] += 1
    now["ab_i"][names.index("Six")] += 1                               # 334 never played it: not kept, so nothing is hidden
    assert C.rules_changed(POOL, [*names, "New"], now) == ["Guide of Souls"]


def test_codes_are_kept_with_their_rows():
    """Exp 347: an old card's exact effect codes stay with its steps, whatever the engine says now."""
    names, keep, tables = kept()
    z = np.load(C.KEPT[POOL])
    codes = {k: z[k].copy() for k in C.CODES}
    ext = codes["ins_code"][..., 0]
    assert ((ext > 0) == (tables["ins_i"][..., 0] == 255))[keep].all() and (ext > 0).any()   # 255: the extension op
    now = wider({**tables, **codes}, 1)
    now["ins_code"][names.index("Unstable Amulet"), 0, 0, 0] = 5
    assert C.restore(POOL, [*names, "New"], now) == ["Unstable Amulet"]
    assert (now["ins_code"][:-1][keep] == codes["ins_code"][keep]).all() and (now["ins_code"][-1] == 7).all()


def test_nothing_to_do_and_what_must_stop(monkeypatch):
    names, _, tables = kept()
    assert C.restore(POOL, names, tables) == [] and C.restore("fdn", ["x"], {}) == []
    assert C.restore(POOL, names[:500], {k: v[:500] for k, v in tables.items()}) == []      # an older engine's smaller pool
    with pytest.raises(RuntimeError, match="row 3"):                                        # a card put between old ones
        C.restore(POOL, [*names[:3], "New", *names[3:]], wider(tables, 1))
    monkeypatch.setitem(C.KEPT, POOL, Path("/nowhere.npz"))
    assert C.restore(POOL, names, tables) == []                                             # 334's engine needs no file
    with pytest.raises(RuntimeError, match="missing"):
        C.restore(POOL, [*names, "New"], wider(tables, 1))


def test_wider_network():
    torch = pytest.importorskip("torch")

    def net():
        st = {"a": torch.ones(2), C.IDS: torch.ones(4, 3), "b": torch.ones(4, 3)}
        return {"state": st, "extra": {"opt": {"state": {i: {"step": 5, "exp_avg": v.clone(), "exp_avg_sq": v.clone()} for i, v in enumerate(st.values())}}}}
    ck = net()
    assert C.widen(ck, 6) == 2
    o = ck["extra"]["opt"]["state"]
    for t in (ck["state"][C.IDS], o[1]["exp_avg"], o[1]["exp_avg_sq"]):
        assert t[:, 0].tolist() == [1, 1, 1, 1, 0, 0]
    assert ck["state"]["b"].shape == o[2]["exp_avg"].shape == (4, 3) and o[1]["step"] == 5
    assert C.widen(ck, 6) == 0
    bare = {"state": net()["state"], "extra": None}
    assert C.widen(bare, 5) == 1 and bare["state"][C.IDS].shape == (5, 3)
    with pytest.raises(SystemExit):
        C.widen(net(), 3)


@pytest.mark.skipif("ORGANIC_LIB" not in os.environ or os.environ.get("ORGANIC_SET") != POOL, reason="needs an engine with the MH3 pool")
def test_the_engine_in_use():
    """Env.cards() gives every kept card 334's numbers, whatever this engine says itself."""
    old, keep, tables = kept()
    _, names, now = C.engine()
    _, _, raw = C.engine(raw=True)
    assert names[:len(old)] == old
    assert all((now[k][:len(old)][keep] == tables[k][keep]).all() for k in C.KEYS)
    assert all((now[k][len(old):] == raw[k][len(old):]).all() for k in C.KEYS)
    print(json.dumps({"rows": len(names)}))
