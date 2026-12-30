"""bench_295's game comparison and its summary of a run that was cut short."""
import argparse
import json

import bench_295 as b

CARDS = [16, 25, 174, 174, 30]  # object -> card; objects 2 and 3 are copies of one card


def act(kind, source=0, target=0, mode=0):
    return kind << 26 | source << 17 | target << 8 | mode


def test_by_card():
    same = lambda x, y: b.by_card(x, CARDS) == b.by_card(y, CARDS)
    # which of two identical triggers goes first: the target is a place in the queue (0 or 1), not object 0 or 1
    assert same(act(b.AK_ORDER, 2, 0), act(b.AK_ORDER, 3, 1))
    assert not same(act(b.AK_ORDER, 2, 0), act(b.AK_ORDER, 4, 1))
    assert not same(act(b.AK_ORDER, 2, 0, 0), act(b.AK_ORDER, 2, 0, 1))
    # everywhere else a target is an object
    assert same(act(7, 0, 2), act(7, 0, 3))
    assert not same(act(7, 0, 0), act(7, 0, 1))
    assert not same(act(1, 2), act(2, 2))


def test_partial_summary(tmp_path):
    (tmp_path / "search").mkdir()
    blocks = []
    for pair, vec in ((100, act(1, 3)), (101, act(1, 4))):  # another copy, then another card
        blk = {"pair": pair, "order": ["go", "vec"]}
        for arm, move, ms in (("go", act(1, 2), 200.0), ("vec", vec, 100.0)):
            rec = {"deal": 0, "moves": [move], "cards": CARDS, "code": 1, "winner": 0, "turns": 5}
            (tmp_path / "search" / f"p{pair}_{arm}.trace.jsonl").write_text(json.dumps(rec) + "\n")
            blk[arm] = {"ms_per_move": ms, "cpu_s": ms, "wall_s": ms, "scores": [0.5], "look_dec": 10}
        blocks.append(blk)
    (tmp_path / "search.json").write_text(json.dumps({"blocks": blocks}))
    a = argparse.Namespace(out=str(tmp_path), lib="", cores=4, cpu="x", blocks=3)
    b.summary(a, ["go", "vec"], quiet=True)
    r = json.loads((tmp_path / "result.json").read_text())
    assert (r["pairs_used"], r["pairs_planned"], len(r["missing"])) == (2, 3, 3)
    v = r["search"]["vec"]
    assert v["same_game_pairs"] == 1 and v["pairs_that_differ"] == [101] and v["median_speedup"] == 2.0
    assert not r["verdict"]["vec"]["gate"]  # no parity run, and a game that differs
