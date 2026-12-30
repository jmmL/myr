"""Exp 307's joint strength test: stop rules and verdict (no engine)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard_307 as g  # noqa: E402

REF = [[i, 300_000, 0.255, 0.10] for i in range(300)]


def run(n=60, **kw):
    r = {"rows": 300_000, "entropy": 0.255, "v_loss": 0.10, "kl": 0.002, "pi_loss": -0.001, "pick": {"kept": 0.5, "by_pool": [0.51, 0.49]}, **kw}
    return [{**r, "update": i} for i in range(n)]


def test_stop_rules():
    assert g.check(run(), REF) is None and g.check([], REF) is None
    assert g.check(run(49, entropy=1.0), REF) is None                  # too early to judge
    for k, bad in (("rows", 320_000), ("rows", 280_000), ("entropy", 0.28), ("entropy", 0.23), ("v_loss", 0.106)):
        assert k in g.check(run(**{k: bad}), REF)
    assert g.check(run(v_loss=0.05), REF) is None                      # a lower value error is fine
    assert "finite" in g.check(run(3, kl=float("nan")), REF)
    assert g.check(run(rows=320_000), REF, before=1000) is None        # past the record


def test_picking_must_be_on_and_even():
    x = run(5)
    del x[3]["pick"]
    assert "pick" in g.check(x, REF)
    assert "by_pool" not in (g.check(run(2, pick={"kept": 0.5}), REF) or "by_pool")   # one set only
    assert "kept shares" in g.check(run(1, pick={"kept": 0.5, "by_pool": [0.56, 0.44]}), REF)


def test_later_session_is_compared_at_its_own_updates():
    ref = [[i, 300_000 if i < 100 else 330_000, 0.255, 0.10] for i in range(300)]
    assert g.check(run(rows=330_000), ref, before=101) is None
    assert "rows" in g.check(run(rows=330_000), ref, before=0)


def test_updates_span_segments(tmp_path):   # 206's record, export_pairs_206.py
    for k, gs in enumerate(([2000, 4001], [2002])):
        (tmp_path / f"seg0{k}").mkdir()
        (tmp_path / f"seg0{k}" / "log.jsonl").write_text(
            "".join(json.dumps({"update": i, "games": x}) + "\n" for i, x in enumerate(gs)) + '{"update": 9, "ga')
    assert [r["at"] for r in g.updates(tmp_path)] == [2000, 4001, 6003]


def test_verdict():
    p = lambda m, f, n=20_000, c=0.0035: {"mh3": {"score": m, "pairs": n, "ci95": c}, "fdn": {"score": f, "pairs": n, "ci95": c}}   # noqa: E731
    v = lambda *a: g.verdict(list(a))["verdict"]   # noqa: E731
    assert v(p(0.500, 0.500)) == "pass"
    assert v(p(0.4945, 0.502)) == "pass"           # one set a little behind, the average level
    assert v(p(0.4925, 0.510)) == "undecided"      # one set too close to a point behind
    assert v(p(0.496, 0.497)) == "undecided"       # each set clear of 0.49, the average not clear of 0.495
    assert v(p(0.485, 0.515)) == "fail"            # one set clearly more than a point behind, whatever the other does
    assert v(p(0.4915, 0.4915)) == "fail"          # the average clearly below 0.495
    assert v(p(0.496, 0.497), p(0.499, 0.500, 40_000, 0.0025)) == "pass"
    assert v(p(0.496, 0.497), p(0.495, 0.496, 40_000, 0.0025)) == "fail"
    assert g.verdict([p(0.5, 0.5), p(0.5, 0.5, 40_000, 0.0025)])["mh3"]["pairs"] == 60_000
