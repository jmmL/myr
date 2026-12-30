"""python organic/test_match_311.py   # exp 311's reading rules on made-up pairs; plays nothing"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_311 as M  # noqa: E402

SIDE = 0.1385   # share of pairs won twice (and lost twice) by equal bots: a spread of 0.263 a pair, as 305's 840 pairs


def rows(n, p_win, seed=0, **k):
    rng = np.random.default_rng(seed)
    out = {}
    for i in range(n):
        s = float(rng.choice([0, 0.5, 1], p=[SIDE - p_win, 1 - 2 * SIDE, SIDE + p_win]))
        out[i] = {"score": s, "worst": s, "games": 2, "panics": 0, "stopped": [], "cut": 0,
                  "PoSeatNanos": [1e9, 1e9], "PoSeatDecisions": [10, 10], **k}
    return out


def verdicts():
    assert M.judge(rows(600, 0.12), 600)["verdict"] == "win"
    assert M.judge(rows(600, -0.12), 600)["verdict"] == "loss"
    assert M.judge(rows(1200, 0.0, 3), 1200)["verdict"] in ("inconclusive", "stop: no gain")
    a = rows(1200, 0.12)
    assert len(M.judge(a, 1200)["looks"]) == 1          # over at the first look: the second isn't read
    for i in range(4):
        a[i]["panics"] = 1
    assert M.judge(a, 600)["verdict"] == "no verdict"   # 4 crashes in 1,200 games
    b = rows(600, 0.12)
    for i in range(20):
        b[i].update(stopped=["x"], worst=0.0)
    r = M.judge(b, 600)["looks"][0]
    assert r["verdict"] == "no verdict" and r["pairs"] == 580 and r["stop_reasons"] == {"x": 20}
    c = rows(600, 0.12)
    for i in range(10):
        c[i].update(score=None, worst=None, games=0)
    r = M.judge(c, 600)["looks"][0]
    assert r["verdict"] == "win" and r["refused"] == 10 and r["pairs"] == 590
    try:
        M.judge({k: v for k, v in rows(600, 0.1).items() if k < 570}, 600)
        raise AssertionError("a short look was read")
    except SystemExit:
        pass


def false_wins(n=4000):
    """Two equal bots: how often is there a win? The rule allows about 2.5%."""
    rng, w = np.random.default_rng(1), 0
    for _ in range(n):
        x = rng.choice([0, 0.5, 1], p=[SIDE, 1 - 2 * SIDE, SIDE], size=1200)
        for k, (z, fut) in M.LOOKS.items():
            m, se = x[:k].mean() - 0.5, x[:k].std(ddof=1) / k ** 0.5
            if m > z * se:
                w += 1
                break
            if m < -z * se or fut and m < 0:
                break
    return w / n


def power(gain, n=4000):
    rng, w, first = np.random.default_rng(2), 0, 0
    for _ in range(n):
        x = rng.choice([0, 0.5, 1], p=[SIDE - gain, 1 - 2 * SIDE, SIDE + gain], size=1200)
        for k, (z, fut) in M.LOOKS.items():
            m, se = x[:k].mean() - 0.5, x[:k].std(ddof=1) / k ** 0.5
            if m > z * se:
                w += 1
                first += k == 600
                break
            if m < -z * se or fut and m < 0:
                break
    return round(w / n, 3), round(first / n, 3)


if __name__ == "__main__":
    verdicts()
    f = false_wins()
    assert f < 0.032, f
    print("ok; false wins", f, "| true gain: chance of a win, at the first look:", {g: power(g) for g in (0.015, 0.02, 0.03, 0.04)})
