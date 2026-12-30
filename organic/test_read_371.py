"""Exp 371: the reading adds positions up to points a game, keeps whole games only, undoes the uneven draws, and applies its rule."""
import json

import numpy as np
import read_371 as r
from after_371 import KINDS


def write(tmp_path, name, games):
    f, out = tmp_path / name, []
    for g, rows in enumerate(games):
        for m in rows:
            out.append({"seed": 1, "deal": g, "card": "Bear", "kind": "creature", "w": 1, "lam": 1, "ns": 0, **m})
        out.append({"end": True, "seed": 1, "deal": g, "sec": 60.0, "casts": [{"s": 0, "t": 3, "p": 3, "c": "Bear", "k": "creature", "r": True, "a": g == 0},
                                                                              {"s": 0, "t": 3, "p": 10, "c": "Bear", "k": "creature", "r": True, "a": g == 0}]})
        if g != 2:   # the third game was stopped by a crash
            out.append({"deal": g, "elig": [0, 0], "winner": 0})
    out.append({"seed": 1, "deal": 99, "card": "Bear", "kind": "creature", "w": 1, "lam": 1, "ns": 0})   # a game cut off
    f.write_text("\n".join(map(json.dumps, out)) + '\n{"cut')
    return str(f)


way = lambda *x: {"r": list(x), "use": [1] * len(x), "atk": [0] * len(x), "pre": 0}   # noqa: E731


def test_sums_and_weights(tmp_path):
    hit = {"f": {"now": way(0, 0, 0, 0), "after": way(1, 0, 0, 0)}, "s": {"now": way(0.0), "after": way(0.2)}, "ns": 1, "lam": 0.5, "w": 0.5}
    miss = {"f": {"now": way(0, 0), "after": way(0, 0)}}   # no searched deal drawn: counts as 0
    data = r.load([write(tmp_path, "fdn-1.jsonl", [[hit], [miss], [hit]])])
    games, rows = data["fdn"]
    assert len(games) == 2 and len(rows) == 2
    R = r.Ranges(games, 1)
    game, cast = R.get(rows, lambda x: r.gain(x, "f"))
    assert np.isclose(game[0], 100 * 0.25 / 0.5 / 4)        # two games of two players
    assert np.isclose(cast[0], 100 * 0.25 / 0.5 / 3)        # the drawn position stands for two
    assert np.isclose(R.get(rows, lambda x: r.gain(x, "s"))[0][0], 100 * 0.2 / 0.5 / 0.5 / 4)
    h = r.habit(games)["turns with an attack"]
    assert h["all"]["casts"] == 2 and h["all"]["before_combat_pct"] == 50.0 and set(h) <= {*KINDS.values(), "all"}


def test_the_range_finds_a_planted_gain(tmp_path):
    rng = np.random.default_rng(5)
    def row(p):
        return {"s": {"now": way(float(rng.random() < 0.4)), "after": way(float(rng.random() < 0.4 + p))}, "ns": 1}
    data = r.load([write(tmp_path, "mh3-1.jsonl", [[row(0.3) for _ in range(4)] if g % 3 else [] for g in range(400)])])
    games, rows = data["mh3"]
    lo, hi = r.show(r.Ranges(games, 1).get(rows, lambda x: r.gain(x, "s"))[1])["range"]
    assert 20 < lo < 30 < hi < 40


def test_verdict():
    k = lambda strict, est, top, games=99: {"games": games, "s_strict": strict, "s_game": {"est": est, "range": [0, top]}}   # noqa: E731
    v = lambda *a: r.verdict(k(*a), 0.5)   # noqa: E731
    assert v([0.1, 2], 0.9, 1.6).startswith("wait") and v([0.1, 2], 0.9, 1.6, 9) == "too few to say"
    assert v([0.1, 0.4], 0.2, 0.4).startswith("wait, but")
    assert v([-2, -0.1], -0.9, -0.2) == "cast before combat"
    assert v([-0.3, 0.6], 0.1, 0.4) == "no gain worth a match" and v([-0.3, 1.6], 0.7, 1.4) == "unclear"
