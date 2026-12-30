"""Exp 331: Env.search_rounds(k) through the trainer's own Collector gives the rows, game results and land-drop rate of k
search_step() calls. Needs an engine with org_step_rounds, a Go network and a deck pool:

  ORGANIC_LIB=... GORGE_CARDS=... NET=net.orgw POOL=.../pool.tsv [ORGANIC_SET=.. ORGANIC_PLCTR=1 ORGANIC_GONET=vec \
      ORGANIC_LEANROW=1] python3 organic/test_rounds_331.py

EXTRA='{"all_options": true, ...}' adds engine settings. Run it for every new engine build: the Go tests don't compare game ids, this does. With NET2 (another network of the same
layout) it also swaps networks in the middle of games. The land-drop checks need no engine and always run."""
import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("ORGANIC_LIB", "none")
import train_a4  # noqa: E402
from env import OPP_SELF, Env  # noqa: E402
from rollout import AK_PLAY_LAND, LandDrops  # noqa: E402


def test_see_packed_counts_as_see():
    """Random rows, seen as the engine's padded arrays and as packed ones: the same turns, each with the same answer."""
    rng = np.random.default_rng(331)
    old, new = LandDrops(), LandDrops()
    for _ in range(20):
        B, O = 32, 9
        nopt = rng.integers(2, O + 1, B)
        kinds = rng.choice([AK_PLAY_LAND, AK_PLAY_LAND + 1, 0], (B, O), p=[.2, .4, .4])   # past nopt: junk see() must not read
        obs = {"opt_i": kinds[:, :, None], "nopt": nopt, "game": rng.integers(0, 6, B), "seat": rng.integers(0, 2, B),
               "glo_f": (rng.integers(1, 5, B) / 20).astype(np.float32)[:, None]}
        idx = np.flatnonzero(rng.random(B) < .7)
        act = np.array([rng.integers(0, nopt[i]) for i in idx])
        old.see(obs, idx, act)
        real = np.arange(O)[None] < nopt[idx][:, None]
        new.see_packed({"opt_i": kinds[idx][real][:, None], "nopt": nopt[idx].astype(np.int16), "game": obs["game"][idx],
                        "seat": obs["seat"][idx].astype(np.int8), "glo_f": obs["glo_f"][idx]}, act.astype(np.int16))
    want = {k: list(v) for k, v in old.turns.items()}
    rate = new.rate(reset=False)
    assert 0 < rate < 1 and new.turns == want and rate == old.rate()


def test_a_rate_in_between_loses_nothing():
    """rate() on the main thread while see_packed is still building its arrays: that call's turns are counted later."""
    lands, n = LandDrops(), 100

    class Rows(dict):
        def __getitem__(self, k):
            lands.rate(reset=False)
            return dict.__getitem__(self, k)
    lands.see_packed(Rows(opt_i=np.full((2 * n, 1), AK_PLAY_LAND), nopt=np.full(n, 2), game=np.arange(n), seat=np.zeros(n, np.int8),
                          glo_f=np.full((n, 1), .05, np.float32)), np.zeros(n, np.int16))
    lands.rate(reset=False)
    assert len(lands.turns) == n


def collector(k):
    pool = Path(os.environ["POOL"])
    decks = [pool.parent / "decks" / f"{r.split(chr(9))[0]}.json" for r in pool.read_text().splitlines()[1:400]
             if r.split("\t")[1] == "train"]
    net = os.environ["NET"]
    e = Env(decks, batch=48, seed=331, opp=OPP_SELF, extra={"search": True, "record": True, "go_net": [net, net],
                                                                   **json.loads(os.environ.get("EXTRA", "{}"))})
    e.bind_search()
    e.bind_record()
    e.bind_record_act()
    c = train_a4.Collector("t", e, 5 << 36, 10**9, False, rounds=k)
    c._harvest(e.search_reset())
    return c


def play(c, steps, nets=()):
    for n in range(steps // 16):
        if nets and n % 7 == 3:   # in the middle of games, at a boundary both ways of stepping have
            c.env.set_go_net(0, nets[n % 2])
        advance(c, 16)


def advance(c, steps):
    for _ in range(steps // c.rounds):
        if c.rounds > 1:
            c._store_rounds(*c.env.search_rounds(c.rounds))
        else:
            c._harvest(c.env.search_step())


def test_collector_rows_and_results():
    if not os.environ.get("NET"):
        import pytest
        pytest.skip("needs an engine, NET and POOL")
    first = compare(())
    if os.environ.get("NET2"):
        assert compare((os.environ["NET"], os.environ["NET2"])) != first, "the second network changed nothing"
    else:
        print("NET2 is not set: swapping networks is not tested")


def compare(nets):
    one, many = collector(1), collector(16)
    play(one, 480, nets)
    play(many, 480, nets)
    a, b = train_a4._concat(one.chunks), train_a4._concat([{k: ch[k] for k in one.chunks[0]} for ch in many.chunks])
    assert len(a["game"]) > 10_000 and len(one.results) > 30
    for k in a:
        assert a[k].dtype == b[k].dtype and a[k].shape == b[k].shape, k
        if k != "game":   # ids are given out in the order the slots happen to start games
            assert a[k].tobytes() == b[k].tobytes(), k
    ids = {}   # the same games under other ids: one id here for each id there, and the same result
    for x, y in zip(a["game"].tolist(), b["game"].tolist()):
        assert ids.setdefault(x, y) == y
    assert len(set(ids.values())) == len(ids)
    assert len(one.results) == len(many.results) and all(many.results[ids[g]] == r for g, r in one.results.items())
    assert one.lands.rate() == many.lands.rate()
    print(f"{len(a['game'])} rows and {len(one.results)} games the same{', networks swapped' if nets else ''}")
    return a["logp"].tobytes()


if __name__ == "__main__":
    test_see_packed_counts_as_see()
    test_a_rate_in_between_loses_nothing()
    test_collector_rows_and_results()
    print("ok")
