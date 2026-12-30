"""engine_cost.py's reading of its own files, on made-up runs with a known answer."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_cost as ec  # noqa: E402


def test_ratio_is_of_totals_with_its_range():
    r, lo, hi = ec.boot([11, 22, 33], [10, 20, 30])
    assert r == lo == hi == 1.1
    r, lo, hi = ec.boot([10, 30], [10, 20])
    assert r == round(40 / 30, 4) and lo == 1.0 and hi == 1.5


def steps(t, arm, games):
    """games: one list of (hash, step ns, apply ns) a game"""
    x = np.array([(g, *d) for g, ds in enumerate(games) for d in ds], ec.REC)
    f = t / f"steps-mh3-00-{arm}.bin"
    x.tofile(f)
    f.with_suffix(".ok").touch()
    Path(f"{f}.json").write_text(json.dumps(dict.fromkeys(("allocs_per_decision", "alloc_bytes_per_decision", "copy_bytes", "state_bytes"), 1)))


def test_steps_are_compared_up_to_the_first_difference(tmp_path):
    a = [[(1, 100, 10), (2, 100, 10), (3, 100, 10)], [(7, 100, 10), (8, 100, 10)]]
    b = [[(1, 110, 10), (9, 9999, 99), (10, 9999, 99), (11, 9999, 99)], [(7, 110, 10), (8, 110, 10)]]   # game 0 parts at its second decision
    for arm, x in (("before", a), ("again", a), ("after", b)):
        steps(tmp_path, arm, x)
    r = ec.read_steps(tmp_path, "mh3")
    assert (r["same_states"], r["differ_again"], r["differ_after"]) == (3, 0, 1)
    assert r["step"]["after"][0] == 1.1 and r["step"]["noise"][0] == 1.0 and r["apply"]["after"][0] == 1.0
    assert (r["decisions"], r["decisions_after"]) == (5, 6)


def test_a_game_that_differs_from_its_first_decision_counts_nothing(tmp_path):
    a, b = [[(1, 100, 10)], [(7, 100, 10)]], [[(5, 900, 10)], [(7, 120, 10)]]
    for arm, x in (("before", a), ("again", a), ("after", b)):
        steps(tmp_path, arm, x)
    r = ec.read_steps(tmp_path, "mh3")
    assert r["same_states"] == 1 and r["step"]["after"][0] == 1.2


def test_changed_games_stay_in_the_totals(tmp_path):
    for arm, cpu, moves in (("before", 1.0, [1, 2, 3, 4]), ("again", 1.0, [1, 2, 3, 4]), ("after", 1.0, [1, 2, 9, 4, 5])):
        run = {"wall": cpu, "cpu": cpu, "rss_mb": 1, "stats": {}}
        (tmp_path / f"raw-fdn-00-{arm}.json").write_text(json.dumps(run))
        (tmp_path / f"raw-fdn-00-{arm}.jsonl").write_text(json.dumps({"deal": 0, "moves": moves, "winner": 0, "turns": 3}) + "\n")
    r = ec.read_games(tmp_path, "raw", "fdn")
    assert (r["differ_again"], r["differ_after"], r["first_after"]) == (0, 1, [[0, 0, 2]])
    assert r["cpu"]["after"][0] == 0.8   # a decision: 1 s over 5 against 1 s over 4
