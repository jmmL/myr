"""python3 organic/test_read_342.py: which rows count after a start, broken files, the rule."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import read_342 as r

row = lambda g, s, p, l, **k: {"g": g, "s": s, "k": 1, "a": 0, "v": .5, "p": p, "l": l, "t": 1, **k}
flat, far, sure = ([.5, .5], [.5, .5]), ([.5, .5], [.1, .9]), ([.95, .05], [.1, .9])
kinds = [far, flat, far, sure, far, flat] + [flat] * 94                  # rows 0, 2 and 4 matter; row 3 has a spread but the network is sure
game = [row("1-0", i % 2 if i else 0, *k) for i, k in enumerate(kinds)]
game[1]["s"], game[2]["s"], game[4]["s"] = 1, 1, 0
t = r.table([(game, {"end": "1-0", "w": 0})]); hit, w = r.starts(t)
assert list(np.flatnonzero(hit)) == [0, 2, 4]
s = t[:, 1]
assert w[0] == 2 / 3 and w[1] == 0 and w[2] == 2 / 3                     # three starts, two a game; the other player's rows don't count
assert w[4] == 4 / 3 and w[5] == 2 / 3 and all(w[6:] == np.where(s[6:] == 0, 4 / 3, 2 / 3))
# played out: move 0 always wins, move 1 always loses -> (q^2) @ d^2 = 2 * .25 * .25
f = r.table([([row("1-0", 0, *far, w=4., f={"0": "1111", "1": "0000"})], {"end": "1-0", "w": 0})])
assert abs(f[0, 6] - .125) < 1e-12 and f[0, 5] == 4
with tempfile.TemporaryDirectory() as d:
    L = [row("1-0", 0, *far), row("1-1", 0, *far), row("1-1", 1, *flat), {"end": "1-1", "w": 1}, row("1-2", 0, *far), {"end": "1-2", "w": -1}, row("1-3", 0, *far)]
    open(d + "/mh3-1.jsonl", "w").write("\n".join(map(json.dumps, L)) + '\n{"g": "1-3", "s"')        # game 0 crashed, game 2 had no winner, game 3 was cut off
    G = r.load([d])
    assert len(G["mh3"]) == 1 and len(G["mh3"][0][0]) == 2 and not G["fdn"]
res = lambda w, big: ({"worth": [w, 0, 0], "largest_game_holds": big}, np.full(100, w))
assert [r.rule({"fdn": res(a, x), "mh3": res(b, y)})["verdict"] for a, b, x, y in ((1.5, 1.4, .1, .2), (1.5, .9, .1, .1), (1.5, 1.4, .1, .3))] == ["go on", "stop", "unsettled"]
wide = (res(1.6, .1)[0], np.linspace(.5, 2.7, 100))
assert r.rule({"fdn": wide, "mh3": wide})["verdict"] == "stop"
nan = (res(1.6, .1)[0], np.full(100, np.nan))
assert r.rule({"fdn": nan, "mh3": nan})["verdict"] == "stop"
with tempfile.TemporaryDirectory() as d:
    assert os.system(f"{sys.executable} {r.__file__} {d} > /dev/null 2>&1") != 0         # no games is a failure, not a result
print("read_342: all pass")
