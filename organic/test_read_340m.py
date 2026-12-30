"""Exp 340's cheaper test: the reading adds up moves to points a game, keeps whole games only, and undoes the uneven deals."""
import json

import read_340m as r


def write(tmp_path, side, games):
    f = tmp_path / f"{side}-1.jsonl"
    out = []
    for g, moves in enumerate(games):
        for m in moves:
            out.append({"seed": 1, "deal": g, "m": [56, 896], "q": [0.5, 0.5], "ns": 0, **m})
        out.append({"end": True, "seed": 1, "deal": g, "m": [0, 0], "moves": [50, 50], "lim": [4, 4], "chg": [len(moves), 0], "sec": [20.0, 40.0]})
        out.append({"end": True, "deal": g, "elig": [0, 0], "winner": 0})
    out.append({"seed": 1, "deal": 99, "m": [56, 896], "q": [0.0, 1.0], "ns": 0, "f": {"old": [0.0], "new": [1.0]}})   # a game cut off
    f.write_text("\n".join(map(json.dumps, out)) + '\n{"cut')
    return str(f)


def test_sum_whole_games_and_weights(tmp_path):
    mv = {"f": {"old": [0, 0, 0, 0], "new": [1, 0, 0, 0]}, "s": {"old": [0.0], "new": [0.2]}, "ns": 1, "lam": 0.5}
    none = {"f": {"old": [0, 0], "new": [0, 0]}, "ns": 0, "lam": 0.5}   # no searched deal drawn: counts as 0
    data = r.load([write(tmp_path, "fdn", [[mv], [none]])])
    games, rows, _ = data["fdn"]
    assert len(games) == 2 and len(rows) == 2
    assert list(r.per_game(games, rows, "f")) == [12.5, 0]    # a quarter of the games, for one of two players
    assert list(r.per_game(games, rows, "s")) == [20.0, 0]    # 0.2 / 0.5 / 2 players
    assert not r.per_game(games, [{**mv, "same": True, "g": next(iter(games))}], "f").any()


def test_verdict():
    t = lambda s, sl, sh, fl, fh: {"s": {"points_a_game": s, "95": [sl, sh]}, "f": {"points_a_game": 0, "95": [fl, fh]}}
    assert r.verdict(t(0.1, -0.5, 0.7, -0.2, 0.4)).startswith("drop")
    assert r.verdict(t(0.1, -0.5, 1.2, -0.2, 0.4)) == "unclear"
    assert r.verdict(t(0.9, 0.2, 1.6, 0.3, 0.9)).startswith("worth a match")
    assert r.verdict(t(0.9, 0.2, 1.6, -0.1, 0.9)) == "unclear"
