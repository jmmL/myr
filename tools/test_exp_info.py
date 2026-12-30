"""tools/exp_info.py against a small INDEX and report (token-saving trial, 21 Dec)."""
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("exp_info", Path(__file__).with_name("exp_info.py"))
ei = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ei)

HDR = "exp_id\tdate\tstatus\thypothesis\treport_file\tobserved\n"
REPORT = """# 237 title
## 1. Hypothesis
text
```
## not a heading (code)
```
## 4. Evaluation results
score 0.51
### detail
more
## 6. Verdict
**Verdict:** keep
"""


def setup(tmp_path, monkeypatch):
    (tmp_path / "experiments").mkdir()
    rows = [("2026-12-20_237_time-curve", "planned", "more time helps", "experiments/r237.md", "-"),
            ("2026-12-21_284_combat-plans", "planned", "value-guided attacks", "-", "-"),
            ("2026-12-21_284_dirac-suite", "keep", "rules suite on dirac", "-", "21 diverge"),
            ("2026-12-03_001_bench", "diagnostic", "dirac bench mulligan", "-", "0.55")]
    (tmp_path / "experiments" / "INDEX.tsv").write_text(
        HDR + "".join(f"{a}\t2026-12-20\t{b}\t{c}\t{d}\t{e}\n" for a, b, c, d, e in rows))
    (tmp_path / "experiments" / "r237.md").write_text(REPORT)
    (tmp_path / "experiments" / "QUEUE.json").write_text(json.dumps({"jobs": [
        {"id": "237-a8", "exp_id": "2026-12-20_237_time-curve", "status": "pending", "resource": "mac-cpu"}]}))
    monkeypatch.setattr(ei, "ROOT", tmp_path)
    return ["--index", str(tmp_path / "experiments" / "INDEX.tsv")]


def test_lookup_by_number(tmp_path, monkeypatch, capsys):
    idx = setup(tmp_path, monkeypatch)
    assert ei.main(["237", *idx]) == 0
    out = capsys.readouterr().out
    assert "status: planned" in out and "observed" not in out          # '-' fields are left out
    assert "## 4. Evaluation results" in out and "not a heading" not in out
    assert "verdict@" in out and "237-a8" in out


def test_number_with_two_rows_shows_both(tmp_path, monkeypatch, capsys):
    idx = setup(tmp_path, monkeypatch)
    assert ei.main(["284", *idx]) == 0
    out = capsys.readouterr().out
    assert "combat-plans" in out and "dirac-suite" in out


def test_slug_and_fields(tmp_path, monkeypatch, capsys):
    idx = setup(tmp_path, monkeypatch)
    assert ei.main(["dirac-suite", "--fields", "status,observed", *idx]) == 0
    assert capsys.readouterr().out.split() == ["status:", "keep", "observed:", "21", "diverge"]
    assert ei.main(["284_", *idx]) == 1                                  # ambiguous slug: lists, asks for the id
    assert "2 rows match" in capsys.readouterr().out


def test_section(tmp_path, monkeypatch, capsys):
    idx = setup(tmp_path, monkeypatch)
    assert ei.main(["237", "--section", "evaluation", *idx]) == 0
    out = capsys.readouterr().out
    assert out.startswith("## 4. Evaluation results") and "### detail" in out and "Verdict" not in out
    assert ei.main(["237", "--section", "nope", *idx]) == 1


def test_find_and_recent(tmp_path, monkeypatch, capsys):
    idx = setup(tmp_path, monkeypatch)
    assert ei.main(["--find", "dirac", "MULLIGAN", *idx]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and out[0].startswith("2026-12-03_001_bench")
    assert ei.main(["--recent", "2", *idx]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 2
