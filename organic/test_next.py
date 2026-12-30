"""python organic/test_next.py: the next long runs on 355's package (exps 308, 312). No engine. What needs 355's code is skipped where it isn't there."""
import json
import math
import sys
from pathlib import Path

import pytest

ORG = Path(__file__).resolve().parent
sys.path[:0] = [str(ORG), str(ORG / "cloud")]
import score_next as s  # noqa: E402

GO_ON, WIDE = (json.loads((ORG / f"matches/{x}.json").read_text()) for x in ("308-go-on", "312-wide"))


def got(plan, **avg):
    return {m: {"score": avg.get(m.rsplit("-", 1)[0].replace("-", "_"), 0.5), "ci95": 0.0035} for m in plan["matches"]}


def test_the_marks_of_308():
    r = s.read(GO_ON, got(GO_ON, avg5_v_c1=0.508, final_v_prev=0.504))
    assert r["verdict"]["candidate"] and math.isclose(r["avg5-v-c1"]["ci95"], 0.0035 / math.sqrt(2), abs_tol=1e-5)
    assert not s.read(GO_ON, got(GO_ON, avg5_v_c1=0.507))["verdict"]["candidate"]   # low end 0.5045
    one_low = got(GO_ON, avg5_v_c1=0.53)
    one_low["avg5-v-c1-fdn"]["score"] = 0.49
    r = s.read(GO_ON, one_low)
    assert r["avg5-v-c1"]["average"] == 0.51 and not r["verdict"]["candidate"] and r["verdict"]["sets_too_low"] == ["fdn"]


def test_the_width_must_beat_more_games_at_the_old_one():
    plan = {**WIDE, "usual": {**WIDE["usual"], "games_before": 17_000_000, "narrow_games_in_the_same_hours": 10_000_000}}
    usual = s.usual_gain(17_000_000, 10_000_000)
    assert 13.5 < usual < 14.5 and math.isclose(s.usual_gain(1, 1), 20.8)
    need = usual + 4
    for gain, keep in ((need + 3, True), (need + 1, False), (usual, False)):
        score = 1 / (1 + 10 ** (-gain / 400))
        r = s.read(plan, got(plan, final_v_from=score, avg5_v_best=0.52))
        assert r["verdict"]["keep_the_width"] is keep and r["verdict"]["candidate"], (gain, r)


def test_a_plan_with_a_gap_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["score_next.py", "--plan", str(ORG / "matches/312-wide.json"), "--out", str(tmp_path), "--read"])
    with pytest.raises(SystemExit, match="SET-ME"):
        s.main()


def test_a_filled_plan_is_read(tmp_path, monkeypatch, capsys):
    plan = {**WIDE, "usual": {**WIDE["usual"], "games_before": 17_000_000, "narrow_games_in_the_same_hours": 10_000_000}}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    for m, x in got(plan, final_v_from=0.54, avg5_v_best=0.52).items():
        (tmp_path / f"{m}_s{plan['matches'][m][2]}.json").write_text(json.dumps(x))
    monkeypatch.setattr(sys, "argv", ["score_next.py", "--plan", str(tmp_path / "plan.json"), "--out", str(tmp_path), "--read"])
    for shrink in (1, 100):
        (tmp_path / "made_with.json").write_text(json.dumps({"shrink": shrink}))
        s.main()
        verdict = json.loads(capsys.readouterr().out)["verdict"]
        assert verdict["candidate"] and verdict["keep_the_width"] if shrink == 1 else verdict.startswith("none")


def test_every_plan_reads_matches_it_plays():
    for p in (GO_ON, WIDE):
        assert {f"{n}-{x}" for n in p["read"] for x in s.SETS} <= set(p["matches"]) and p["decides"] in p["read"]
        assert len({m[2] for m in p["matches"].values()}) == len(p["matches"])   # no two matches on the same deals


def test_packing_needs_the_right_names():
    pytest.importorskip("kaggle_355", reason="355's package is not in this checkout")
    import kaggle_next as n
    for x in (["--plan", "go-on"], ["--plan", "go-on", "--resume", "k"], ["--plan", "wide"], ["--plan", "wide", "--start", "x"], ["--plan", "go-on", "--resume", "k", "--need-games", "5", "--start", "x"]):
        with pytest.raises(SystemExit) as e:
            n.main(["pack", "/nonexistent", "--user", "u", *x])
        assert e.value.code == 2, x


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
