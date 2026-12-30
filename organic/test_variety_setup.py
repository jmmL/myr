"""The 27 Dec review's trainer switches that need no engine: shares of any number of sets, the step size's fall, the weight of a mulligan drawn
at random, rivals kept for judging, and the timing of the old loops (python -m pytest organic/test_variety_setup.py; seconds)."""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import env  # noqa: E402
import loops_325  # noqa: E402
import train_a4 as t  # noqa: E402
import verify_273 as v  # noqa: E402
from rollout import AK_PLAY_LAND, LandDrops  # noqa: E402


def pools(tmp_path, *sets):
    f = tmp_path / "pools.json"
    f.write_text(json.dumps({"pools": [dict(zip(("set", "share", "floor"), s), pool=f"{s[0]}/pool.tsv") for s in sets]}))
    return f


def test_shares(tmp_path):
    got = t.read_pools(pools(tmp_path, ("new", 6), ("fdn", 1, 0.2), ("mh3", 1, 0.2), ("blb", 2)))
    assert [x[0] for x in got] == ["new", "fdn", "mh3", "blb"] and got[1][1] == "fdn/pool.tsv"
    np.testing.assert_allclose([x[2] for x in got], [0.45, 0.2, 0.2, 0.15])
    # raising one set to its floor pushes another under its own
    np.testing.assert_allclose([x[2] for x in t.read_pools(pools(tmp_path, ("a", 70), ("b", 0, 0.3), ("c", 30, 0.25)))], [0.45, 0.3, 0.25])
    np.testing.assert_allclose([x[2] for x in t.read_pools(pools(tmp_path, ("a", 3), ("b", 1, 0.1)))], [0.75, 0.25])


@pytest.mark.parametrize("sets", [[("a", 1), ("a", 1)], [("a", 0), ("b", 1)], [("a", 1, 0.5), ("b", 1, 0.5)], [("a", -1), ("b", 2)], [("a", 0)]])
def test_shares_refused(tmp_path, sets):
    with pytest.raises(SystemExit):
        t.read_pools(pools(tmp_path, *sets))


def test_a_sets_own_pool(tmp_path):
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"pools": [{"set": "mh3", "share": 1}, {"set": "fdn", "share": 1}]}))
    import formats
    assert [x[1] for x in t.read_pools(f)] == [str(formats.pool(x)) for x in ("mh3", "fdn")]
    assert len(t.read_pools(Path(__file__).with_name("pools_example.json"))) == 2


def test_two_sets_split_as_before():
    for total in range(2, 400, 7):
        for share in (0.05, 0.3, 0.5, 0.7):
            second = max(1, int(round(total * share)))
            assert t.split_shares(total, [1 - share, share]) == [total - second, second]


def test_sets_by_game_id():
    ids = [0, 7 << 36, 1 << 39, (1 << 39) + (6 << 36) + 5, 1 << 40, 2 << t.SETN, (2 << t.SETN) + (1 << 41) + 9, (7 << t.SETN) + (6 << 36)]
    assert t.set_of(ids).tolist() == [0, 0, 1, 1, 1, 2, 2, 7]
    assert (np.array(ids) * 2 + 1 > 0).all()   # gae's key


def test_a_set_without_a_game_stops():
    assert t.pool_plan_fault(64, 500, 16, 375, [0.4, 0.3, 0.3]) == ""
    assert t.pool_plan_fault(64, 500, 2, 484, [0.4, 0.3, 0.3])
    assert t.pool_plan_fault(2, 500, 0, 500, [0.4, 0.3, 0.3])


def test_step_size():
    old = [1e-4 + (2e-5 - 1e-4) * u / 40 for u in range(40)]
    np.testing.assert_allclose([t.lr_at(u, 40, 1e-4, 2e-5) for u in range(40)], old, rtol=1e-12)
    for shape in ("line", "cosine"):
        x = [t.lr_at(u, 100, 1e-4, 0.0, 0.2, shape) for u in range(101)]
        assert set(x[:81]) == {1e-4} and x[100] == pytest.approx(0, abs=1e-18) and x[90] == pytest.approx(5e-5)
        assert all(a > b for a, b in zip(x[80:], x[81:]))


def test_mulligan_weight_gives_the_games_without_exploration():
    """Averaged over the engine's draws, weight x anything is the average under the network's own odds."""
    x, p = 0.1, np.array([0.9999, 1e-4])
    a = {"glo_i": np.array([[t.MULLIGAN]] * 2 + [[1], [t.MULLIGAN]]), "nopt": np.array([2, 2, 2, 1]), "rec": np.full(4, 2),
         "logp": np.log(np.array([*p, 0.3, 1.0])).astype(np.float32)}
    w = t.explore_weight(a, x)
    drawn = (1 - x) * p + x / 2
    np.testing.assert_allclose(drawn * w[:2], p, rtol=1e-4)
    assert w[2:].tolist() == [1, 1] and w.max() <= 1 / (1 - x) + 1e-6


def test_held_out_rivals_are_refused(tmp_path):
    a, b, listed = tmp_path / "a.orgw", tmp_path / "b.orgw", tmp_path / "held_out.json"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    listed.write_text(json.dumps({"rivals": [{"name": "odd", "sha256": hashlib.sha256(b"b").hexdigest()}]}))
    t.refuse_held_out([a], listed)
    with pytest.raises(SystemExit, match="odd"):
        t.refuse_held_out([a, b], listed)


def test_old_loops_give_the_same_numbers():
    assert loops_325.END_NATURAL == env.END_NATURAL
    a, res = v.toy_rows(900)
    for x, y in zip(loops_325.old_gae(a, res, 0.95), t.gae(a, res, 0.95)):
        assert np.array_equal(x, y)
    r = np.random.default_rng(1)
    one, other, third = LandDrops(), LandDrops(), LandDrops()
    for _ in range(30):   # the collector's two ways of counting land drops
        nopt = r.integers(1, 9, 40)
        obs = {"nopt": nopt, "opt_i": r.integers(0, AK_PLAY_LAND + 3, (40, 8, 5)), "glo_f": r.integers(1, 9, (40, 3)) / 20, "game": r.integers(0, 12, 40), "seat": r.integers(0, 2, 40)}
        idx = np.flatnonzero(r.random(40) < 0.8)
        act = r.integers(0, 99, len(idx)) % nopt[idx]
        one.see(obs, idx, act)
        real = np.arange(8)[None] < nopt[idx][:, None]
        packed = {"nopt": nopt[idx], "opt_i": obs["opt_i"][idx][real], "glo_f": obs["glo_f"][idx], "game": obs["game"][idx], "seat": obs["seat"][idx]}
        other.see_packed(packed, act)
        loops_325.old_see(third, packed, act)
    assert one.rate() == other.rate(reset=False) == third.rate() and loops_325.PLAY_LAND == AK_PLAY_LAND


def test_loop_reading():
    rows, before = [], False
    for u in range(100):
        old, k = loops_325.is_old(u), 1 + (u % 3) / 10
        slow = 0.5 * (0.7 * before + 0.3 * old)   # most of an update's games are played under the flag of the one before
        rows.append({"update": u, "rows": 1000 * k, "loops": {"old": old, "gae_s": 0.8 if old else 0.3, "update_s": (12 + slow) * k + 0.01 * u}})
        before = old
    got = loops_325.read(rows)   # 0.5 s at 1,000 rows is 0.55 at the mean of 1,100
    assert got["saved_s"][0] == pytest.approx(0.55, abs=0.03) and got["saved_s"][1] < 0.1 and got["rounds"] == 4 and got["old"]["gae_s"] == 0.8
