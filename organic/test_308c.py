"""Exp 308's compile test (organic/cloud/run_308c.py): the verdict from made-up runs, and one failure at a time. No engine, no torch."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "cloud"))
import run_308c as t  # noqa: E402

CHECK = {"name": "check", "arm": None, "ok": True}


def run(k, arm, s, **kw):
    r = {"name": f"{k}_{arm}", "arm": arm, "update_s": s, "train_s": s - 8, "wait_s": 5, "rows": 3e5, "entropy": 0.25, "v_loss": 0.3,
         "kl": 0.002, "clip": 0.01, "first_train_s": 90}
    if arm == "C":
        r.update(compiled=900, outside=0.01)
    return {**r, **kw}


def four(a=46.0, c=39.0, **kw):
    return [CHECK, run(1, "A", a), run(2, "C", c, **kw), run(3, "C", c + 0.2), run(4, "A", a + 0.3)]


def test_pass_with_two_and_three_runs():
    v = t.verdict(four())
    assert v["pass"] and v["judged_runs_each"] == 2 and 1.17 < v["update_x"] < 1.19
    v = t.verdict(four() + [run(6, "A", 46.1), run(7, "C", 39.1)])
    assert v["pass"] and v["judged_runs_each"] == 3
    assert t.verdict(four() + [run(6, "A", 90.0)])["judged_runs_each"] == 2   # no partner: reported only


@pytest.mark.parametrize("parts", [
    four(c=43.0),                                             # 1.07x
    four(entropy=0.30), four(v_loss=0.36), four(kl=0.003), four(clip=0.014), four(outside=0.06), four(compiled=0),
    [run(1, "A", 46), run(2, "C", 39), run(3, "C", 39), run(4, "A", 46)],   # no check
    [{**CHECK, "ok": False, "error": "x"}] + four()[1:], four()[:4],
    four() + [{"name": "7_C", "arm": "C", "error": "x"}]])
def test_missed(parts):
    assert not t.verdict(parts)["pass"]


def test_noisy_runs_do_not_pass():
    v = t.verdict([CHECK, run(1, "A", 50), run(2, "C", 41), run(3, "C", 38), run(4, "A", 41)])
    assert v["update_x"] >= 1.10 and not v["pass"]


def test_the_embed_check_does_not_count():
    assert t.verdict(four() + [{"name": "embed", "arm": None, "ok": False, "error": "x"}])["pass"]


def test_read_run_leaves_two_updates_out(tmp_path):
    rows = [{"update": k, "wall_h": h / 3600, **{x: 1.0 for x in t.KEYS}, "train_s": s, "build": {"avx512": "1", "lib_sha": "z"},
             "compile": {"compiled": 10, "eager": e, "graphs": g, "lengths": [16], "columns": 8}}
            for k, (h, s, e, g) in enumerate([(100, 90, 5, 3), (150, 40, 0, 0), (190, 30, 0, 0), (230, 30, 0, 0), (270, 30, 0, 0), (310, 30, 10, 0)])]
    (tmp_path / "log.jsonl").write_text("\n".join(map(json.dumps, rows)) + '\n{"eval_update": 0}\n')
    r = t.read_run(tmp_path)
    assert r["update_s"] == 40 and r["train_s"] == 30 and r["first_train_s"] == 90 and r["outside"] == round(10 / 60, 5) and r["updates"] == 4
    (tmp_path / "log.jsonl").write_text("\n".join(map(json.dumps, rows[:4])))
    with pytest.raises(RuntimeError):
        t.read_run(tmp_path)
