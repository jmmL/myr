"""Exp 246: the ladder's deals are exactly 162/199's (h2h.py: rollout.paired_deals), and the summary's ladder checks."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ladder_246 as L  # noqa: E402


def test_paired_deals_match_rollout():
    rollout = pytest.importorskip("rollout")  # needs torch (the Mac venv has it)
    for pairs in (None, [[i, j] for i in range(5) for j in range(5)]):
        assert L.paired_deals(300, 40, 21625, pairs) == rollout.paired_deals(300, 40, 21625, pairs)


def _row(name, score, ci=0.011, gain=0.006):
    return {"anchor": name, "pairs": 2000, "score": score, "ci95": ci, "sweep": 1, "split": 1, "loss": 1,
            "rule_gain": gain, "rule_gain_ci95": 0.004, "a7_same_deals": score - gain, "a7_same_deals_ci95": ci,
            "ref_199": L.REF_199.get(name), "pred_moderated": L.PRED_MOD.get(name), "unchanged_mismatch": 0}


def _summary(tmp_path, scores):
    for k, v in scores.items():
        (tmp_path / f"a8-vs-{k}.json").write_text(json.dumps(_row(k, v)))

    class A:
        out = str(tmp_path)
    L.summary(A)
    return json.loads((tmp_path / "result.json").read_text())


def test_summary_monotonic_and_a7_from_200(tmp_path):
    r = _summary(tmp_path, {"a3": 0.63, "a4": 0.61, "a5": 0.56, "a6": 0.53})
    assert r["order"] == ["a3", "a4", "a5", "a6", "a7"] and r["rows"]["a7"]["from_200"]
    assert r["monotonic"] and r["beats_all"] and len(r["anchor_ladder_tsv"]) == 4
    assert abs(r["mean_rule_gain"] - 0.006) < 1e-9


def test_summary_flags_clear_reversal_only(tmp_path):
    r = _summary(tmp_path, {"a3": 0.60, "a4": 0.61, "a5": 0.56, "a6": 0.53})  # overlapping: not a reversal
    assert r["monotonic"]
    r = _summary(tmp_path, {"a3": 0.56, "a4": 0.61, "a5": 0.56, "a6": 0.53})  # a3 clearly below a4
    assert not r["monotonic"] and r["reversals"] == [["a3", "a4"]]
