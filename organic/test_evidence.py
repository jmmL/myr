"""Exp 196: one path from a seed's match files to the result (organic/expq/gates.py seed_evidence)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from organic.expq.gates import aggregate_playout_jsonl, evaluate_gate, seed_evidence  # noqa: E402


def row(start, sl, seed=1, **args):
    return json.dumps({"pairs_from": start, "pairs": sum(sl), "sweep_split_loss": sl,
                       "score": (sl[0] + 0.5 * sl[1]) / sum(sl), "args": {"seed": seed, "playout": 144, **args}}) + "\n"


def test_overlap_and_missing_range(tmp_path: Path):
    # pairs 0-9, 5-14 (overlaps 5-9), then 20-29: 15-19 missing
    (tmp_path / "a_s1.jsonl").write_text(row(0, [3, 5, 2]) + row(5, [2, 6, 2]))
    (tmp_path / "b_s1.jsonl").write_text(row(20, [4, 4, 2]))
    ev = seed_evidence(sorted(map(str, tmp_path.glob("*_s1.jsonl"))))
    assert ev["pairs"] == 30  # the counts as stored: the overlap is counted twice, and said so
    assert len(ev["overlapping_ranges"]) == 1 and ev["overlapping_ranges"][0]["a"] == [0, 10]
    assert ev["missing_pairs"] == 5 and ev["missing_spans"] == [[15, 20]]
    assert not ev["ok"] and any("overlapping" in p for p in ev["problems"])
    with pytest.raises(ValueError):
        seed_evidence(sorted(map(str, tmp_path.glob("*_s1.jsonl"))), strict=True)
    gate = {"source": "jsonl_agg", "path": str(tmp_path / "*_s1.jsonl"), "op": ">=", "threshold": 0.0,
            "min_pairs": 20}
    r = evaluate_gate(gate, None, root=tmp_path)
    assert not r["passed"] and "overlapping" in r["reason"]


def test_duplicates_counted_once_gaps_by_expected_range(tmp_path: Path):
    (tmp_path / "a_s1.jsonl").write_text(row(0, [3, 5, 2]) + row(10, [2, 6, 2]))
    (tmp_path / "retry_s1.jsonl").write_text(row(10, [2, 6, 2]))  # a resumed chunk written twice
    ev = aggregate_playout_jsonl(str(tmp_path / "*_s1.jsonl"), root=tmp_path, first_pair=0, pair_count=30)
    assert ev["pairs"] == 20 and len(ev["duplicate_ranges"]) == 1 and ev["missing_spans"] == [[20, 30]]
    assert ev["score"] == pytest.approx((5 + 0.5 * 11) / 20)
    gate = {"source": "jsonl_agg", "path": str(tmp_path / "*_s1.jsonl"), "op": ">=", "threshold": 0.0}
    r = evaluate_gate(dict(gate, min_pairs=20), None, root=tmp_path)
    assert r["passed"]  # min_pairs alone: the internal span is complete
    r = evaluate_gate(dict(gate, pair_count=30), None, root=tmp_path)
    assert not r["passed"] and "insufficient pairs (20 < 30)" in r["reason"]
    r = evaluate_gate(dict(gate, pair_count=20, first_pair=5), None, root=tmp_path)
    assert not r["passed"] and "outside the expected range" in r["reason"]


def test_conflict_and_mixed_seed(tmp_path: Path):
    (tmp_path / "a_s1.jsonl").write_text(row(0, [3, 5, 2]))
    (tmp_path / "b_s1.jsonl").write_text(row(0, [9, 1, 0]) + row(10, [1, 8, 1], seed=2))
    ev = seed_evidence(sorted(map(str, tmp_path.glob("*_s1.jsonl"))))
    assert len(ev["conflicting_ranges"]) == 1 and ev["pairs"] == 20 and ev["sweep"] == 10  # last kept
    assert any("seeds" in p for p in ev["problems"])


def test_gate_fails_closed_without_files_or_amount(tmp_path: Path):
    gate = {"source": "jsonl_agg", "path": str(tmp_path / "none_*.jsonl"), "op": ">=", "threshold": 0.5,
            "min_pairs": 10}
    r = evaluate_gate(gate, None, root=tmp_path)
    assert not r["passed"] and r["reason"].startswith("no match files")
    (tmp_path / "a_s1.jsonl").write_text(row(0, [9, 1, 0]))
    r = evaluate_gate(dict(gate, path=str(tmp_path / "a_s1.jsonl"), min_pairs=None), None, root=tmp_path)
    assert not r["passed"] and "min_pairs" in r["reason"]
    r = evaluate_gate(dict(gate, path=str(tmp_path / "a_s1.jsonl"), min_pairs=11), None, root=tmp_path)
    assert not r["passed"] and "insufficient" in r["reason"]


# Acceptance: the function reproduces three recorded results from their files (on the Mac, where the runs live).
RECORDED = [
    ("organic/runs/158-search-anchor/kaggle/*/eval_search/L_*_s21580.jsonl", 955, 0.5351, 0.0133),
    ("organic/runs/134-bundle-candidate/main/main_*_s21340.jsonl", 2000, 0.5155, 0.0078),
    ("organic/runs/128-rollout-net/match-a/Ap*_s21280.jsonl", 990, 0.4828, 0.0111),
]


@pytest.mark.parametrize("pattern,pairs,score,ci", RECORDED)
def test_reproduces_recorded_results(pattern, pairs, score, ci):
    files = sorted(map(str, ROOT.glob(pattern)))
    if not files:
        pytest.skip(f"{pattern} not on this machine")
    ev = seed_evidence(files)
    assert ev["pairs"] == pairs
    assert round(ev["score"], 4) == score and round(ev["ci95"], 4) == ci


def test_exact_pair_scores_245(tmp_path):
    """Exp 245: rows with per-pair scores pool them exactly (draw pairs 0.25 / 0.75 were scored 0.5 from the
    breakdown); rows without them keep the breakdown rule."""
    import json as _json
    from organic.expq import gates as _gates
    rows = [{"pairs_from": 0, "pairs": 4, "sweep_split_loss": [1, 2, 1], "score": 0.5625,
             "pair_scores": [1, 0.75, 0.5, 0]},
            {"pairs_from": 4, "pairs": 2, "sweep_split_loss": [1, 1, 0], "score": 0.75, "pair_scores": [1, 0.5]}]
    p = tmp_path / "m.jsonl"
    p.write_text("".join(_json.dumps(r) + "\n" for r in rows))
    r = _gates.aggregate_playout_jsonl(str(p), strict=True)
    assert r["exact_pair_scores"] and abs(r["score"] - 3.75 / 6) < 1e-9 and r["ok"]
    rows[1].pop("pair_scores")
    p.write_text("".join(_json.dumps(r) + "\n" for r in rows))
    r = _gates.aggregate_playout_jsonl(str(p))
    assert not r["exact_pair_scores"] and abs(r["score"] - 3.5 / 6) < 1e-9
